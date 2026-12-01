from dataclasses import asdict, dataclass

from playback.history import PlayStart


@dataclass(frozen=True)
class FirstReceipt:
    session_id: int
    ticket: str
    operation_order: int
    edition_id: int
    segment_number: int
    play_number: int
    source: str
    text: str


def init_receipt_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS first_receipts (
            session_id INTEGER NOT NULL,
            ticket TEXT NOT NULL,
            play_number INTEGER NOT NULL,
            PRIMARY KEY (session_id, ticket),
            FOREIGN KEY (session_id, play_number)
                REFERENCES play_starts(session_id, play_number),
            FOREIGN KEY (session_id, ticket)
                REFERENCES play_starts(session_id, ticket) ON UPDATE CASCADE
        )
    ''')


def save_first_receipt(db, start: PlayStart):
    db.execute('INSERT INTO first_receipts VALUES (?, ?, ?)', (start.session_id, start.ticket, start.play_number))


def outcome_visible(hooks, session_id, ticket):
    return hooks is None or hooks.can_observe is None or hooks.can_observe(session_id, ticket)


def receipt(db, session_id, ticket, hooks=None):
    if not outcome_visible(hooks, session_id, ticket):
        return {'status': 'pending', 'ticket': ticket, 'reason': 'outcome_unavailable'}
    row = db.execute('''
        SELECT s.* FROM first_receipts AS r JOIN play_starts AS s
        ON s.session_id = r.session_id AND s.ticket = r.ticket AND s.play_number = r.play_number
        WHERE r.session_id = ? AND r.ticket = ?
    ''', (session_id, ticket)).fetchone()
    if row is not None:
        return {'status': 'played', 'ticket': ticket, 'receipt': asdict(FirstReceipt(**dict(row)))}
    job = db.execute('SELECT disposition FROM play_jobs WHERE session_id = ? AND ticket = ?',
                     (session_id, ticket)).fetchone()
    if job is not None and job['disposition'] == 'end':
        return {'status': 'end', 'ticket': ticket}
    return {'status': 'pending', 'ticket': ticket, 'reason': 'play_unconfirmed'}
