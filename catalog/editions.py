from dataclasses import dataclass


@dataclass(frozen=True)
class EditionSegment:
    number: int
    text: str
    source: str


@dataclass(frozen=True)
class Edition:
    edition_id: int
    route_id: str
    segments: tuple[EditionSegment, ...]


def init_edition_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS editions (
            edition_id INTEGER PRIMARY KEY,
            route_id TEXT NOT NULL REFERENCES routes(route_id)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS edition_segments (
            edition_id INTEGER NOT NULL REFERENCES editions(edition_id),
            number INTEGER NOT NULL CHECK(number > 0),
            text TEXT NOT NULL,
            source TEXT NOT NULL,
            PRIMARY KEY (edition_id, number)
        )
    ''')


def store_edition(db, route_id, segments):
    cursor = db.execute('INSERT INTO editions(route_id) VALUES (?)', (route_id,))
    edition_id = cursor.lastrowid
    db.executemany('''
        INSERT INTO edition_segments(edition_id, number, text, source) VALUES (?, ?, ?, ?)
    ''', [(edition_id, item.number, item.text, item.source) for item in segments])
    return edition_id


def load_edition(db, edition_id):
    edition = db.execute('SELECT * FROM editions WHERE edition_id = ?', (edition_id,)).fetchone()
    if edition is None:
        return None
    rows = db.execute('''
        SELECT number, text, source FROM edition_segments
        WHERE edition_id = ? ORDER BY number
    ''', (edition_id,))
    return Edition(edition_id, edition['route_id'], tuple(EditionSegment(*row) for row in rows))
