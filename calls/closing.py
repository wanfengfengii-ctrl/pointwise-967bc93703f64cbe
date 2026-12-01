from dataclasses import asdict, dataclass

from calls.admission import read_session
from calls.lines import release_lines
from keys.delivery import last_issued_order
from keys.gap import read_gap_case


@dataclass(frozen=True)
class CloseBoundary:
    session_id: int
    request_id: str
    through_order: int


def read_close_boundary(db, session_id):
    session = read_session(db, session_id)
    if session is None or not session.closed:
        return None
    return CloseBoundary(session_id, session.closed_by, session.close_order)


def hangup(db, session_id, request_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        session = read_session(db, session_id)
        if session is None:
            return {'status': 'rejected', 'reason': 'unknown_session'}
        if session.closed and session.closed_by != request_id:
            return {'status': 'rejected', 'reason': 'hangup_conflict'}
        if not session.closed:
            open_gap = read_gap_case(db, session_id)
            if open_gap is not None and open_gap.status == 'open':
                return {'status': 'pending', 'reason': 'gap_pending'}
            through_order = last_issued_order(db, session_id)
            db.execute('UPDATE call_sessions SET closed_by = ?, close_order = ? WHERE session_id = ?',
                       (request_id, through_order, session_id))
            release_lines(db, session_id)
        boundary = read_close_boundary(db, session_id)
    return {'status': 'closed', **asdict(boundary)}
