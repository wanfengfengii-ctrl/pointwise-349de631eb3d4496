from dataclasses import asdict

from calls.closing import get_close_boundary
from guide_store import Conflict, encode
from review.lookup import find_review_for_call
from review.timeline import build_review_timeline
from selection.audition import final_audition_sheet
from selection.decisions import get_call_selection_status


def seal_call_review(db, call_id):
    existing = find_review_for_call(db, call_id)
    if existing is not None:
        return existing
    boundary = get_close_boundary(db, call_id)
    if boundary is None:
        raise Conflict('call must end before sealing')
    state = get_call_selection_status(db, call_id)
    if state['verified_through'] < boundary['position'] or state['queued']:
        return {'call_id': call_id, 'status': 'pending', 'review_id': None,
                'first_missing': state['first_missing'], 'queued': state['queued']}
    timeline = [asdict(entry) for entry in build_review_timeline(db, call_id)]
    audition = final_audition_sheet(db, call_id)
    review_id = f'review:{call_id}'
    db.execute('INSERT INTO sealed_reviews VALUES (?, ?, ?, ?)',
               (review_id, call_id, encode(timeline),
                encode(audition) if audition is not None else None))
    review = {'review_id': review_id, 'call_id': call_id,
              'entries': timeline, 'status': 'sealed'}
    if audition is not None:
        review['audition'] = audition
    return review
