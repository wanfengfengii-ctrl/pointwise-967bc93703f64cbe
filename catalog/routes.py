import json
from dataclasses import asdict, dataclass

from catalog.segments import DraftSegment


@dataclass(frozen=True)
class Route:
    route_id: str
    draft: tuple[DraftSegment, ...]
    available_edition: int | None


def init_route_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS routes (
            route_id TEXT PRIMARY KEY,
            draft_json TEXT NOT NULL,
            available_edition INTEGER REFERENCES editions(edition_id)
        )
    ''')


def save_route_draft(db, route_id, segments):
    draft_json = json.dumps([asdict(segment) for segment in segments], ensure_ascii=False)
    db.execute('''
        INSERT INTO routes(route_id, draft_json) VALUES (?, ?)
        ON CONFLICT(route_id) DO UPDATE SET draft_json = excluded.draft_json
    ''', (route_id, draft_json))


def read_route(db, route_id):
    row = db.execute('SELECT * FROM routes WHERE route_id = ?', (route_id,)).fetchone()
    if row is None:
        return None
    draft = tuple(DraftSegment(**entry) for entry in json.loads(row['draft_json']))
    return Route(row['route_id'], draft, row['available_edition'])
