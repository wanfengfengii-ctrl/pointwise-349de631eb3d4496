import json
from dataclasses import asdict

from calls.lookup import get_call
from catalog.publication import get_frozen_menu
from guide_store import Conflict, NotFound, encode, identifier, required_text
from selection.decisions import (get_ready_decision, get_selection,
                                 mark_selection_not_played)
from selection.queue import get_next_queued_selection, settle_queued_selection
from selection.receipts import get_playback_receipt, record_actual_play


def initialize_auditions(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS audition_sheets (
            call_id TEXT PRIMARY KEY,
            audition_id TEXT NOT NULL,
            selection_id TEXT NOT NULL,
            source_json TEXT NOT NULL,
            outcome TEXT,
            introduced_by TEXT
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS audition_intros (
            call_id TEXT NOT NULL,
            intro_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            sounded_through INTEGER NOT NULL,
            PRIMARY KEY (call_id, intro_id),
            UNIQUE (call_id, seq)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS audition_requests (
            request_order INTEGER PRIMARY KEY,
            call_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            arguments TEXT NOT NULL,
            result TEXT NOT NULL,
            UNIQUE (call_id, request_id)
        )
    ''')


def _replay_request(db, call_id, request_id, kind, arguments):
    identifier(call_id, 'call_id')
    identifier(request_id, 'request_id')
    row = db.execute('''
        SELECT kind, arguments, result FROM audition_requests
        WHERE call_id = ? AND request_id = ?
    ''', (call_id, request_id)).fetchone()
    if row is None:
        return None
    if row['kind'] != kind or json.loads(row['arguments']) != arguments:
        raise Conflict('request_id already has different arguments')
    return json.loads(row['result'])


def _store_request(db, call_id, request_id, kind, arguments, result):
    db.execute('''
        INSERT INTO audition_requests (call_id, request_id, kind, arguments, result)
        VALUES (?, ?, ?, ?, ?)
    ''', (call_id, request_id, kind, encode(arguments), encode(result)))
    return result


def _sheet_row(db, call_id):
    return db.execute('SELECT * FROM audition_sheets WHERE call_id = ?',
                      (call_id,)).fetchone()


def _require_sheet_row(db, call_id, audition_id):
    required_text(audition_id, 'audition_id')
    row = db.execute('''
        SELECT * FROM audition_sheets WHERE call_id = ? AND audition_id = ?
    ''', (call_id, audition_id)).fetchone()
    if row is None:
        raise NotFound(f'unknown audition {audition_id}')
    return row


def get_active_audition(db, call_id):
    row = _sheet_row(db, call_id)
    return row if row is not None and row['outcome'] is None else None


def _intro_rows(db, call_id):
    return db.execute('''
        SELECT * FROM audition_intros WHERE call_id = ? ORDER BY seq
    ''', (call_id,)).fetchall()


def _eligible_intro_id(db, call_id, sheet_row, intro_rows):
    if sheet_row['outcome'] is not None or not intro_rows:
        return None
    latest = intro_rows[-1]
    displaced = db.execute('''
        SELECT 1 FROM device.captured_events
        WHERE call_id = ? AND kind = 'prompt' AND position > ? LIMIT 1
    ''', (call_id, latest['sounded_through'])).fetchone()
    return None if displaced is not None else latest['intro_id']


def build_audition_sheet(db, call_id, sheet_row):
    source = json.loads(sheet_row['source_json'])
    intro_rows = _intro_rows(db, call_id)
    outcome = sheet_row['outcome']
    body_receipt = None
    if outcome == 'played':
        receipt = get_playback_receipt(db, call_id, sheet_row['selection_id'])
        if receipt is not None:
            body_receipt = asdict(receipt)
    return {
        'call_id': call_id,
        'audition_id': sheet_row['audition_id'],
        'selection_id': sheet_row['selection_id'],
        'source': source,
        'intros': [{'intro_id': row['intro_id'], 'audition_id': sheet_row['audition_id'],
                    'source': source} for row in intro_rows],
        'eligible_intro_id': _eligible_intro_id(db, call_id, sheet_row, intro_rows),
        'outcome': outcome,
        'body_receipt': body_receipt,
        'introduced_by': sheet_row['introduced_by'],
    }


def get_audition_sheet(db, call_id, audition_id):
    get_call(db, call_id)
    return build_audition_sheet(db, call_id, _require_sheet_row(db, call_id, audition_id))


def final_audition_sheet(db, call_id):
    row = _sheet_row(db, call_id)
    return build_audition_sheet(db, call_id, row) if row is not None else None


def open_audition(db, call_id, request_id, selection_id, intro_code):
    required_text(selection_id, 'selection_id')
    required_text(intro_code, 'intro_code')
    arguments = {'selection_id': selection_id, 'intro_code': intro_code}
    replay = _replay_request(db, call_id, request_id, 'audition-open', arguments)
    if replay is not None:
        return replay
    call = get_call(db, call_id)
    if _sheet_row(db, call_id) is not None:
        raise Conflict('call already has an audition')
    if call.status != 'active':
        raise Conflict('call has ended')
    get_selection(db, call_id, selection_id)
    head = get_next_queued_selection(db, call_id)
    if head is None or head.selection_id != selection_id:
        raise Conflict('selection is not the unplayed head')
    if get_playback_receipt(db, call_id, selection_id) is not None:
        raise Conflict('selection already played')
    decision = get_ready_decision(db, call_id, selection_id)
    menu = get_frozen_menu(db, decision.menu_id)
    entry = next((item for item in menu.entries if item.code == intro_code), None)
    if entry is None:
        raise NotFound(f'unknown intro code {intro_code}')
    if (entry.script.exhibit_id, entry.script.revision_id) == \
            (decision.exhibit_id, decision.revision_id):
        raise Conflict('intro code names the selected script')
    audition_id = f'audition:{call_id}'
    source = {'menu_id': decision.menu_id, 'code': intro_code,
              'exhibit_id': entry.script.exhibit_id, 'revision_id': entry.script.revision_id,
              'audio_id': entry.script.audio_id}
    db.execute('INSERT INTO audition_sheets VALUES (?, ?, ?, ?, NULL, NULL)',
               (call_id, audition_id, selection_id, encode(source)))
    sheet = build_audition_sheet(db, call_id, _sheet_row(db, call_id))
    return _store_request(db, call_id, request_id, 'audition-open', arguments, sheet)


def play_audition_intro(db, call_id, request_id, audition_id):
    arguments = {'audition_id': required_text(audition_id, 'audition_id')}
    replay = _replay_request(db, call_id, request_id, 'audition-intro', arguments)
    if replay is not None:
        return replay
    get_call(db, call_id)
    sheet_row = _require_sheet_row(db, call_id, audition_id)
    if sheet_row['outcome'] is not None:
        raise Conflict('audition has ended')
    sounded_through = db.execute('''
        SELECT tail FROM device.capture_heads WHERE call_id = ?
    ''', (call_id,)).fetchone()['tail']
    seq = db.execute('''
        SELECT COALESCE(MAX(seq), 0) + 1 FROM audition_intros WHERE call_id = ?
    ''', (call_id,)).fetchone()[0]
    intro_id = f'intro:{call_id}:{seq}'
    db.execute('INSERT INTO audition_intros VALUES (?, ?, ?, ?)',
               (call_id, intro_id, seq, sounded_through))
    receipt = {'intro_id': intro_id, 'audition_id': audition_id,
               'source': json.loads(sheet_row['source_json'])}
    return _store_request(db, call_id, request_id, 'audition-intro', arguments, receipt)


def _require_current_intro(db, call_id, sheet_row, intro_id):
    intro_rows = _intro_rows(db, call_id)
    if not intro_rows:
        return None
    if intro_id not in {row['intro_id'] for row in intro_rows}:
        raise NotFound(f'unknown intro {intro_id}')
    if intro_id != _eligible_intro_id(db, call_id, sheet_row, intro_rows):
        raise Conflict('intro is not the current basis')
    return intro_rows


def confirm_audition(db, call_id, request_id, audition_id, intro_id):
    arguments = {'audition_id': required_text(audition_id, 'audition_id'),
                 'intro_id': required_text(intro_id, 'intro_id')}
    replay = _replay_request(db, call_id, request_id, 'audition-confirm', arguments)
    if replay is not None:
        return 200, replay
    get_call(db, call_id)
    sheet_row = _require_sheet_row(db, call_id, audition_id)
    if sheet_row['outcome'] is not None:
        raise Conflict('audition has ended')
    if _require_current_intro(db, call_id, sheet_row, intro_id) is None:
        return 202, build_audition_sheet(db, call_id, sheet_row)
    decision = get_ready_decision(db, call_id, sheet_row['selection_id'])
    receipt = record_actual_play(db, decision)
    settle_queued_selection(db, call_id, sheet_row['selection_id'])
    db.execute('''
        UPDATE audition_sheets SET outcome = 'played', introduced_by = ? WHERE call_id = ?
    ''', (intro_id, call_id))
    return 200, _store_request(db, call_id, request_id, 'audition-confirm', arguments,
                               asdict(receipt))


def abandon_audition(db, call_id, request_id, audition_id, intro_id):
    arguments = {'audition_id': required_text(audition_id, 'audition_id'),
                 'intro_id': required_text(intro_id, 'intro_id')}
    replay = _replay_request(db, call_id, request_id, 'audition-abandon', arguments)
    if replay is not None:
        return 200, replay
    get_call(db, call_id)
    sheet_row = _require_sheet_row(db, call_id, audition_id)
    if sheet_row['outcome'] is not None:
        raise Conflict('audition has ended')
    if _require_current_intro(db, call_id, sheet_row, intro_id) is None:
        return 202, build_audition_sheet(db, call_id, sheet_row)
    db.execute("UPDATE audition_sheets SET outcome = 'abandoned' WHERE call_id = ?",
               (call_id,))
    _settle_selection(db, call_id, sheet_row['selection_id'])
    sheet = build_audition_sheet(db, call_id, _sheet_row(db, call_id))
    return 200, _store_request(db, call_id, request_id, 'audition-abandon', arguments, sheet)


def settle_audition_on_hangup(db, call_id):
    sheet_row = get_active_audition(db, call_id)
    if sheet_row is None:
        return
    db.execute("UPDATE audition_sheets SET outcome = 'hung_up' WHERE call_id = ?",
               (call_id,))
    _settle_selection(db, call_id, sheet_row['selection_id'])


def _settle_selection(db, call_id, selection_id):
    settle_queued_selection(db, call_id, selection_id)
    mark_selection_not_played(db, call_id, selection_id)
