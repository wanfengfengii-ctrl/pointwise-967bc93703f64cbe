from dataclasses import dataclass


@dataclass(frozen=True)
class EdgeRecord:
    session_id: int
    sequence: int
    line: str
    key: str
    direction: str
    interpretation: str = 'pending'
    ticket: str | None = None

    @property
    def parameters(self):
        return self.line, self.key, self.direction


def init_edge_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS phone_edges (
            session_id INTEGER NOT NULL REFERENCES call_sessions(session_id),
            sequence INTEGER NOT NULL,
            line TEXT NOT NULL,
            key TEXT NOT NULL,
            direction TEXT NOT NULL CHECK(direction IN ('down', 'up')),
            interpretation TEXT NOT NULL DEFAULT 'pending',
            ticket TEXT,
            PRIMARY KEY (session_id, sequence)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS edge_cursors (
            session_id INTEGER PRIMARY KEY REFERENCES call_sessions(session_id),
            next_sequence INTEGER NOT NULL
        )
    ''')


def find_edge(db, session_id, sequence):
    row = db.execute('SELECT * FROM phone_edges WHERE session_id = ? AND sequence = ?',
                     (session_id, sequence)).fetchone()
    return None if row is None else EdgeRecord(**dict(row))


def store_edge(db, edge):
    db.execute('''
        INSERT INTO phone_edges(session_id, sequence, line, key, direction) VALUES (?, ?, ?, ?, ?)
    ''', (edge.session_id, edge.sequence, edge.line, edge.key, edge.direction))


def read_contiguous_edges(db, session_id, start):
    rows = db.execute('''
        SELECT * FROM phone_edges WHERE session_id = ? AND sequence >= ? ORDER BY sequence
    ''', (session_id, start))
    contiguous = []
    for expected, row in enumerate(rows, start):
        if row['sequence'] != expected:
            break
        contiguous.append(EdgeRecord(**dict(row)))
    return contiguous


def next_sequence(db, session_id, first_sequence):
    row = db.execute('SELECT next_sequence FROM edge_cursors WHERE session_id = ?', (session_id,)).fetchone()
    return first_sequence if row is None else row['next_sequence']


def save_cursor(db, session_id, sequence):
    db.execute('''
        INSERT INTO edge_cursors(session_id, next_sequence) VALUES (?, ?)
        ON CONFLICT(session_id) DO UPDATE SET next_sequence = excluded.next_sequence
    ''', (session_id, sequence))


def highest_sequence(db, session_id):
    return db.execute('SELECT MAX(sequence) FROM phone_edges WHERE session_id = ?', (session_id,)).fetchone()[0]


def annotate_edge(db, session_id, sequence, interpretation, ticket=None):
    db.execute('''
        UPDATE phone_edges SET interpretation = ?, ticket = ? WHERE session_id = ? AND sequence = ?
    ''', (interpretation, ticket, session_id, sequence))
