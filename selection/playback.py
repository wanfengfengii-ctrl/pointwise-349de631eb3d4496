from guide_store import GuideError, transaction
from selection.audition import get_active_audition
from selection.decisions import get_ready_decision
from selection.queue import acknowledge_playback, get_next_queued_selection
from selection.receipts import record_actual_play


AUDITION_HOLD = object()


def play_next_selection(db, call_id, confirm=True):
    if type(confirm) is not bool:
        raise GuideError('confirm must be a JSON boolean')
    with transaction(db, write=True):
        queued = get_next_queued_selection(db, call_id)
        if queued is None:
            return None
        if get_active_audition(db, call_id) is not None:
            return AUDITION_HOLD
        decision = get_ready_decision(db, call_id, queued.selection_id)
        receipt = record_actual_play(db, decision)
    if confirm:
        with transaction(db, write=True):
            acknowledge_playback(db, queued)
    return receipt


def drain_ready_playback(db, call_id):
    receipts = []
    while True:
        receipt = play_next_selection(db, call_id)
        if receipt is AUDITION_HOLD:
            return receipts, True
        if receipt is None:
            return receipts, False
        receipts.append(receipt)
