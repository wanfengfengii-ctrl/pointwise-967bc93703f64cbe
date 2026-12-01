from dataclasses import dataclass


@dataclass(frozen=True)
class LineBinding:
    session_id: int
    epoch: int
    line: str
    first_sequence: int
    last_sequence: int | None


def init_line_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS line_ranges (
            session_id INTEGER NOT NULL REFERENCES call_sessions(session_id),
            epoch INTEGER NOT NULL,
            line TEXT NOT NULL,
            first_sequence INTEGER NOT NULL,
            last_sequence INTEGER,
            PRIMARY KEY (session_id, epoch)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS line_occupancies (
            line TEXT PRIMARY KEY,
            session_id INTEGER NOT NULL UNIQUE REFERENCES call_sessions(session_id)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS line_transfers (
            session_id INTEGER NOT NULL,
            from_epoch INTEGER NOT NULL,
            old_line TEXT NOT NULL,
            new_line TEXT NOT NULL,
            cutoff INTEGER NOT NULL,
            confirmed INTEGER NOT NULL DEFAULT 0 CHECK(confirmed IN (0, 1)),
            PRIMARY KEY (session_id, from_epoch),
            UNIQUE (session_id, old_line, new_line, cutoff),
            FOREIGN KEY (session_id, from_epoch) REFERENCES line_ranges(session_id, epoch)
        )
    ''')


def line_owner(db, line):
    row = db.execute('SELECT session_id FROM line_occupancies WHERE line = ?', (line,)).fetchone()
    return None if row is None else row['session_id']


def claim_line(db, session_id, line, first_sequence):
    db.execute('INSERT INTO line_occupancies(line, session_id) VALUES (?, ?)', (line, session_id))
    db.execute('''
        INSERT INTO line_ranges(session_id, epoch, line, first_sequence) VALUES (?, 0, ?, ?)
    ''', (session_id, line, first_sequence))


def current_binding(db, session_id):
    row = db.execute('''
        SELECT * FROM line_ranges WHERE session_id = ? ORDER BY epoch DESC LIMIT 1
    ''', (session_id,)).fetchone()
    return None if row is None else LineBinding(**dict(row))


def classify_edge_line(db, session_id, line, sequence):
    row = db.execute('''
        SELECT r.*, t.cutoff AS proposed_cutoff FROM line_ranges AS r
        LEFT JOIN line_transfers AS t ON t.session_id = r.session_id
            AND t.from_epoch = r.epoch AND t.confirmed = 0
        WHERE r.session_id = ? AND r.first_sequence <= ?
            AND (r.last_sequence IS NULL OR r.last_sequence >= ?)
        ORDER BY r.epoch DESC LIMIT 1
    ''', (session_id, sequence, sequence)).fetchone()
    if row is None or row['line'] != line:
        return None
    if row['proposed_cutoff'] is not None and sequence > row['proposed_cutoff']:
        return None
    return LineBinding(row['session_id'], row['epoch'], row['line'],
                       row['first_sequence'], row['last_sequence'])


def apply_line_transfer(db, binding, new_line, cutoff):
    db.execute('''
        UPDATE line_ranges SET last_sequence = ? WHERE session_id = ? AND epoch = ?
    ''', (cutoff, binding.session_id, binding.epoch))
    epoch = binding.epoch + 1
    db.execute('''
        INSERT INTO line_ranges(session_id, epoch, line, first_sequence) VALUES (?, ?, ?, ?)
    ''', (binding.session_id, epoch, new_line, cutoff + 1))
    db.execute('UPDATE line_occupancies SET line = ? WHERE session_id = ?',
               (new_line, binding.session_id))
    db.execute('''
        UPDATE line_transfers SET confirmed = 1 WHERE session_id = ? AND from_epoch = ?
    ''', (binding.session_id, binding.epoch))
    return epoch


def release_lines(db, session_id):
    db.execute('DELETE FROM line_occupancies WHERE session_id = ?', (session_id,))
