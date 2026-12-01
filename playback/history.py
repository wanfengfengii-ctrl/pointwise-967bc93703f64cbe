from dataclasses import dataclass


@dataclass(frozen=True)
class PlayStart:
    session_id: int
    ticket: str
    operation_order: int
    edition_id: int
    segment_number: int
    play_number: int
    source: str
    text: str


def init_history_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS play_starts (
            session_id INTEGER NOT NULL REFERENCES call_sessions(session_id),
            ticket TEXT NOT NULL,
            operation_order INTEGER NOT NULL,
            edition_id INTEGER NOT NULL,
            segment_number INTEGER NOT NULL,
            play_number INTEGER NOT NULL CHECK(play_number > 0),
            source TEXT NOT NULL,
            text TEXT NOT NULL,
            PRIMARY KEY (session_id, play_number),
            UNIQUE (session_id, ticket),
            UNIQUE (session_id, operation_order),
            FOREIGN KEY (edition_id, segment_number) REFERENCES edition_segments(edition_id, number)
        )
    ''')


def record_start(db, start):
    db.execute('''
        INSERT INTO play_starts(session_id, ticket, operation_order, edition_id, segment_number,
                                play_number, source, text) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ''', (start.session_id, start.ticket, start.operation_order, start.edition_id,
          start.segment_number, start.play_number, start.source, start.text))


def list_actual_starts(db, session_id):
    rows = db.execute('SELECT * FROM play_starts WHERE session_id = ? ORDER BY play_number', (session_id,))
    return tuple(PlayStart(**dict(row)) for row in rows)


def last_start(db, session_id):
    row = db.execute('''
        SELECT * FROM play_starts WHERE session_id = ? ORDER BY play_number DESC LIMIT 1
    ''', (session_id,)).fetchone()
    return None if row is None else PlayStart(**dict(row))
