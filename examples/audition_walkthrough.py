import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.support import LocalGuide


def prepare(guide, call_id):
    def post(path, action, expected_status=200, **fields):
        return guide.post(path, action, expected_status, call_id=call_id, **fields)

    post("/call", "open", request_id="open", menu_id="alpha-v1")
    post("/events", "prompt", request_id="open", event_id="p-a", tick=0)
    post("/events", "digit", event_id="d1", digit="1", tick=1)
    post("/events", "digit", event_id="d2", digit="2", tick=2)
    guide.receive(call_id, "p-a", "d1", "d2")
    post("/call", "switch", request_id="switch", menu_id="beta-v1")
    return post


BETA_PROMPT = {"request_id": "switch", "event_id": "p-b", "tick": 3}


def observe_v1(guide, prompt_first):
    call_id = "ordinary-prompt-first" if prompt_first else "ordinary-selection-first"
    post = prepare(guide, call_id)
    if prompt_first:
        post("/events", "prompt", **BETA_PROMPT)
    post("/selection", "play-one", 202, confirm=False)
    if not prompt_first:
        post("/events", "prompt", **BETA_PROMPT)
    prompt = guide.get("/events", "prompt", call_id=call_id, request_id="switch")
    selection = guide.get("/selection", "status", call_id=call_id)
    observed = {
        "prompt_position": prompt["round"]["start_position"],
        "verified_through": selection["verified_through"],
        "queued": selection["queued"],
        "plays": [[play["selection_id"], play["audio_id"], play["actual_order"]]
                  for play in selection["actual"]],
    }
    assert observed == {
        "prompt_position": 4, "verified_through": 3, "queued": 1,
        "plays": [["selection:d2", "audio:gears:ratio:r1", 1]],
    }, observed
    return observed


def observe_audition(guide, prompt_first):
    call_id = "trial-prompt-first" if prompt_first else "trial-intro-first"
    post = prepare(guide, call_id)
    opened = post("/selection", "audition-open", request_id="trial",
                  selection_id="selection:d2", intro_code="1")
    audition = {"audition_id": opened["audition_id"]}
    post("/selection", "audition-confirm", 202, request_id="too-early",
         intro_id="future", **audition)
    if prompt_first:
        post("/events", "prompt", **BETA_PROMPT)
    first = post("/selection", "audition-intro", request_id="intro-one", **audition)
    assert first["source"]["audio_id"] == "audio:gears:intro:r1", first
    post("/selection", "play-one", 202)
    post("/selection", "drain", 202)
    prompt_status, _ = guide.request("POST", "/events", "prompt", call_id=call_id, **BETA_PROMPT)
    assert prompt_status in (200, 202), prompt_status
    intro = first
    if prompt_first:
        assert prompt_status == 200, prompt_status
    elif prompt_status == 200:
        view = guide.get("/selection", "audition", call_id=call_id, **audition)
        assert view["eligible_intro_id"] is None, view
        post("/selection", "audition-confirm", 409, request_id="stale",
             intro_id=first["intro_id"], **audition)
        state = guide.get("/selection", "status", call_id=call_id)
        assert not state["actual"], state
        intro = post("/selection", "audition-intro", request_id="intro-two", **audition)
        assert intro["intro_id"] != first["intro_id"] and intro["source"] == first["source"], intro
    else:
        guide.get("/events", "prompt", 404, call_id=call_id, request_id="switch")

    confirmation = {"request_id": "confirm", "intro_id": intro["intro_id"], **audition}
    status, _ = guide.request("POST", "/selection", "audition-confirm", call_id=call_id,
                              **confirmation)
    assert status == 200, status
    guide.restart()
    original = post("/selection", "audition-confirm", **confirmation)
    assert original["selection_id"] == "selection:d2", original
    assert original["audio_id"] == "audio:gears:ratio:r1", original
    post("/selection", "audition-confirm", 409, **{**confirmation, "intro_id": "changed"})
    state = guide.get("/selection", "status", call_id=call_id)
    assert state["actual"] == [original], state
    if prompt_status == 202:
        post("/events", "prompt", **BETA_PROMPT)
    guide.receive(call_id, "p-b")
    post("/call", "hangup", request_id="end")
    sheet = post("/review", "seal")
    item = sheet["audition"]
    assert item["introduced_by"] == intro["intro_id"] and item["body_receipt"] == original, item
    assert item["intros"] == ([first] if intro == first else [first, intro]), item
    assert guide.get("/review", "original", review_id=sheet["review_id"]) == sheet
    return {"case": call_id, "prompt_attempt": prompt_status, "audition": item}


def main():
    parser = argparse.ArgumentParser(description="Replay the museum guide requests")
    parser.add_argument("--feature", action="store_true", help="run the audition contract")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="museum-audition-") as directory:
        guide = LocalGuide(Path(directory) / "gallery.sqlite")
        try:
            for prompt_first in (True, False):
                if args.feature:
                    observed = observe_audition(guide, prompt_first)
                else:
                    observed = {"prompt_first": prompt_first, **observe_v1(guide, prompt_first)}
                print(json.dumps(observed, ensure_ascii=False))
        finally:
            guide.close()


if __name__ == "__main__":
    main()
