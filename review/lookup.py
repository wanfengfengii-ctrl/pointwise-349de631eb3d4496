import json

from guide_store import NotFound


def initialize_reviews(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS sealed_reviews (
            review_id TEXT PRIMARY KEY,
            call_id TEXT NOT NULL UNIQUE,
            entries_json TEXT NOT NULL,
            audition_json TEXT
        )
    ''')
    columns = {row['name'] for row in db.execute('PRAGMA table_info(sealed_reviews)')}
    if 'audition_json' not in columns:
        db.execute('ALTER TABLE sealed_reviews ADD COLUMN audition_json TEXT')


def _sealed(row):
    review = {'review_id': row['review_id'], 'call_id': row['call_id'],
              'entries': json.loads(row['entries_json']), 'status': 'sealed'}
    if row['audition_json'] is not None:
        review['audition'] = json.loads(row['audition_json'])
    return review


def get_sealed_review(db, review_id):
    row = db.execute('SELECT * FROM sealed_reviews WHERE review_id = ?', (review_id,)).fetchone()
    if row is None:
        raise NotFound(f'unknown review {review_id}')
    return _sealed(row)


def find_review_for_call(db, call_id):
    row = db.execute('SELECT * FROM sealed_reviews WHERE call_id = ?', (call_id,)).fetchone()
    return _sealed(row) if row is not None else None
