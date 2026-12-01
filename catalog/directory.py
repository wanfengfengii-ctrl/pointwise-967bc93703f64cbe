from catalog.editions import load_edition
from catalog.routes import read_route


def set_available_edition(db, route_id, edition_id):
    edition = load_edition(db, edition_id)
    if edition is None or edition.route_id != route_id or not edition.segments:
        raise ValueError('unavailable_edition')
    db.execute('UPDATE routes SET available_edition = ? WHERE route_id = ?', (edition_id, route_id))


def resolve_edition(db, route_id):
    route = read_route(db, route_id)
    if route is None or route.available_edition is None:
        return None
    edition = load_edition(db, route.available_edition)
    if edition is None or edition.route_id != route_id or not edition.segments:
        return None
    return edition
