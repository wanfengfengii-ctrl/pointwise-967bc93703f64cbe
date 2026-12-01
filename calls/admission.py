from dataclasses import dataclass

from calls.lines import claim_line, line_owner
from catalog.directory import resolve_edition


@dataclass(frozen=True)
class Session:
    session_id: int
    route_id: str
    edition_id: int
    initial_line: str
    first_sequence: int
    closed_by: str | None
    close_order: int | None

    @property
    def closed(self):
        return self.closed_by is not None


def init_session_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS call_sessions (
            session_id INTEGER PRIMARY KEY,
            route_id TEXT NOT NULL REFERENCES routes(route_id),
            edition_id INTEGER NOT NULL REFERENCES editions(edition_id),
            initial_line TEXT NOT NULL,
            first_sequence INTEGER NOT NULL,
            closed_by TEXT,
            close_order INTEGER,
            CHECK ((closed_by IS NULL) = (close_order IS NULL))
        )
    ''')


def read_session(db, session_id):
    row = db.execute('SELECT * FROM call_sessions WHERE session_id = ?', (session_id,)).fetchone()
    return None if row is None else Session(**dict(row))


def dial(db, route_id, line, first_sequence=1, hooks=None):
    from playback.dispatch import start_first_segment

    with db:
        db.execute('BEGIN IMMEDIATE')
        owner = line_owner(db, line)
        if owner is None:
            edition = resolve_edition(db, route_id)
            if edition is None:
                return {'status': 'rejected', 'reason': 'unavailable_edition'}
            cursor = db.execute('''
                INSERT INTO call_sessions(route_id, edition_id, initial_line, first_sequence)
                VALUES (?, ?, ?, ?)
            ''', (route_id, edition.edition_id, line, first_sequence))
            session_id, edition_id = cursor.lastrowid, edition.edition_id
            claim_line(db, session_id, line, first_sequence)
        else:
            session = read_session(db, owner)
            if (session.route_id, session.initial_line, session.first_sequence) != (route_id, line, first_sequence):
                return {'status': 'rejected', 'reason': 'line_in_use'}
            session_id, edition_id = session.session_id, session.edition_id
    result = start_first_segment(db, session_id, hooks)
    if result['status'] == 'played':
        result['status'] = 'dialed'
    return dict(result, session_id=session_id, edition_id=edition_id)
