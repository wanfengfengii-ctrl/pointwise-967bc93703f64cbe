from catalog.directory import set_available_edition
from catalog.editions import store_edition
from catalog.routes import save_route_draft
from catalog.segments import validate_segments


def publish(db, route_id, segments):
    try:
        draft = validate_segments(segments)
    except ValueError as exc:
        return {'status': 'rejected', 'reason': str(exc)}
    with db:
        db.execute('BEGIN IMMEDIATE')
        save_route_draft(db, route_id, draft)
        edition_id = store_edition(db, route_id, draft)
        set_available_edition(db, route_id, edition_id)
    return {'status': 'published', 'edition_id': edition_id, 'segment_count': len(draft)}
