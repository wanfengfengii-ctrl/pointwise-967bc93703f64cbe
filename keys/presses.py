from dataclasses import dataclass

from keys.ledger import EdgeRecord, annotate_edge


@dataclass(frozen=True)
class Press:
    session_id: int
    operation_order: int
    ticket: str
    key: str
    down_sequence: int
    up_sequence: int


def init_press_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS open_presses (
            session_id INTEGER PRIMARY KEY REFERENCES call_sessions(session_id),
            key TEXT NOT NULL,
            down_sequence INTEGER NOT NULL,
            FOREIGN KEY (session_id, down_sequence) REFERENCES phone_edges(session_id, sequence)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS complete_presses (
            session_id INTEGER NOT NULL REFERENCES call_sessions(session_id),
            operation_order INTEGER NOT NULL CHECK(operation_order > 0),
            ticket TEXT NOT NULL,
            key TEXT NOT NULL,
            down_sequence INTEGER NOT NULL,
            up_sequence INTEGER NOT NULL,
            PRIMARY KEY (session_id, operation_order),
            UNIQUE (session_id, ticket),
            FOREIGN KEY (session_id, down_sequence) REFERENCES phone_edges(session_id, sequence),
            FOREIGN KEY (session_id, up_sequence) REFERENCES phone_edges(session_id, sequence)
        )
    ''')


def press_ticket(up_sequence):
    return f'edge-{up_sequence}'


def apply_ordered_edge(db, edge: EdgeRecord):
    opened = db.execute('SELECT * FROM open_presses WHERE session_id = ?', (edge.session_id,)).fetchone()
    if edge.direction == 'down':
        if opened is None:
            db.execute('INSERT INTO open_presses VALUES (?, ?, ?)', (edge.session_id, edge.key, edge.sequence))
            interpretation = 'accepted'
        else:
            interpretation = 'already_pressed'
        annotate_edge(db, edge.session_id, edge.sequence, interpretation)
        return None
    if opened is None or opened['key'] != edge.key:
        annotate_edge(db, edge.session_id, edge.sequence, 'unmatched_up')
        return None
    order = db.execute('''
        SELECT COALESCE(MAX(operation_order), 0) + 1 FROM complete_presses WHERE session_id = ?
    ''', (edge.session_id,)).fetchone()[0]
    ticket = press_ticket(edge.sequence)
    press = Press(edge.session_id, order, ticket, edge.key, opened['down_sequence'], edge.sequence)
    db.execute('''
        INSERT INTO complete_presses(session_id, operation_order, ticket, key, down_sequence, up_sequence)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (press.session_id, press.operation_order, press.ticket, press.key, press.down_sequence, press.up_sequence))
    db.execute('DELETE FROM open_presses WHERE session_id = ?', (edge.session_id,))
    for sequence in (press.down_sequence, press.up_sequence):
        annotate_edge(db, edge.session_id, sequence, 'complete', ticket)
    return press


def read_completed_press(db, session_id, ticket):
    row = db.execute('SELECT * FROM complete_presses WHERE session_id = ? AND ticket = ?',
                     (session_id, ticket)).fetchone()
    return None if row is None else Press(**dict(row))
