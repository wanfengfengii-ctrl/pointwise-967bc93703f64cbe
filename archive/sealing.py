import json
from dataclasses import asdict

from archive.assembly import assemble_archive
from archive.eligibility import check_archive_readiness
from calls.admission import read_session


def init_archive_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS sealed_archives (
            session_id INTEGER PRIMARY KEY REFERENCES call_sessions(session_id),
            archive_number TEXT NOT NULL UNIQUE,
            document TEXT NOT NULL
        )
    ''')


def load_sealed_by_session(db, session_id):
    row = db.execute('SELECT document FROM sealed_archives WHERE session_id = ?', (session_id,)).fetchone()
    return None if row is None else json.loads(row['document'])


def load_sealed_by_number(db, archive_number):
    row = db.execute('SELECT document FROM sealed_archives WHERE archive_number = ?', (archive_number,)).fetchone()
    return None if row is None else json.loads(row['document'])


def seal_archive(db, session_id, hooks=None):
    with db:
        db.execute('BEGIN IMMEDIATE')
        original = load_sealed_by_session(db, session_id)
        if original is not None:
            return {'status': 'archived', 'archive': original}
        readiness = check_archive_readiness(db, session_id, hooks)
        if readiness.status != 'ready':
            return {'status': readiness.status, 'reason': readiness.reason}
        boundary = readiness.boundary
        session = read_session(db, session_id)
        entries = assemble_archive(db, session_id, boundary.through_order)
        number = f'rec-{session_id}'
        document = {
            'archive_number': number,
            'session_id': session_id,
            'edition_id': session.edition_id,
            'request_id': boundary.request_id,
            'through_order': boundary.through_order,
            'entries': [asdict(entry) for entry in entries],
        }
        db.execute('INSERT INTO sealed_archives VALUES (?, ?, ?)',
                   (session_id, number, json.dumps(document, ensure_ascii=False)))
    return {'status': 'archived', 'archive': document}
