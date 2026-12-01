from dataclasses import dataclass

from calls.admission import read_session
from calls.lines import current_binding
from keys.presses import Press, read_completed_press
from playback.simulator import PlayCommand


@dataclass(frozen=True)
class Delivery:
    session_id: int
    operation_order: int
    ticket: str
    issued: int
    settled: int


def init_delivery_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS play_deliveries (
            session_id INTEGER NOT NULL,
            operation_order INTEGER NOT NULL,
            ticket TEXT NOT NULL,
            issued INTEGER NOT NULL DEFAULT 0 CHECK(issued IN (0, 1)),
            settled INTEGER NOT NULL DEFAULT 0 CHECK(settled IN (0, 1)),
            CHECK(settled <= issued),
            PRIMARY KEY (session_id, operation_order),
            UNIQUE (session_id, ticket),
            FOREIGN KEY (session_id, ticket) REFERENCES complete_presses(session_id, ticket)
        )
    ''')
    db.execute('''
        CREATE INDEX IF NOT EXISTS pending_deliveries
        ON play_deliveries(session_id, operation_order) WHERE settled = 0
    ''')


def queue_press(db, press: Press):
    db.execute('''
        INSERT INTO play_deliveries(session_id, operation_order, ticket) VALUES (?, ?, ?)
    ''', (press.session_id, press.operation_order, press.ticket))


def read_delivery(db, session_id, ticket):
    row = db.execute('SELECT * FROM play_deliveries WHERE session_id = ? AND ticket = ?',
                     (session_id, ticket)).fetchone()
    return None if row is None else Delivery(**dict(row))


def pending_deliveries(db, session_id):
    return tuple(Delivery(**dict(row)) for row in db.execute('''
        SELECT * FROM play_deliveries WHERE session_id = ? AND settled = 0 ORDER BY operation_order
    ''', (session_id,)))


def last_issued_order(db, session_id):
    return db.execute('''
        SELECT COALESCE(MAX(operation_order), 0) FROM play_deliveries WHERE session_id = ? AND issued = 1
    ''', (session_id,)).fetchone()[0]


def issue_press(db, session_id, ticket):
    with db:
        db.execute('BEGIN IMMEDIATE')
        press = read_completed_press(db, session_id, ticket)
        delivery = read_delivery(db, session_id, ticket)
        if press is None or delivery is None:
            return None
        session = read_session(db, session_id)
        if not delivery.issued:
            if session.closed:
                return None
            prior = db.execute('''
                SELECT settled FROM play_deliveries WHERE session_id = ? AND operation_order = ?
            ''', (session_id, press.operation_order - 1)).fetchone()
            if press.operation_order > 1 and (prior is None or not prior['settled']):
                return None
            db.execute('UPDATE play_deliveries SET issued = 1 WHERE session_id = ? AND ticket = ?',
                       (session_id, ticket))
        binding = current_binding(db, session_id)
        return PlayCommand(session_id, ticket, press.operation_order, binding.epoch, binding.line)


def confirm_delivery(db, session_id, ticket):
    with db:
        db.execute('UPDATE play_deliveries SET settled = 1 WHERE session_id = ? AND ticket = ? AND issued = 1',
                   (session_id, ticket))
