from dataclasses import dataclass

from calls.admission import read_session
from calls.closing import CloseBoundary, read_close_boundary
from playback.dispatch import read_play_outcomes


@dataclass(frozen=True)
class ArchiveReadiness:
    status: str
    reason: str | None = None
    boundary: CloseBoundary | None = None


def check_archive_readiness(db, session_id, hooks=None):
    if read_session(db, session_id) is None:
        return ArchiveReadiness('rejected', 'unknown_session')
    boundary = read_close_boundary(db, session_id)
    if boundary is None:
        return ArchiveReadiness('rejected', 'open_session')
    outcomes = read_play_outcomes(db, session_id, boundary.through_order, hooks)
    if len(outcomes) != boundary.through_order + 1:
        return ArchiveReadiness('pending', 'outcomes_unconfirmed', boundary)
    return ArchiveReadiness('ready', boundary=boundary)
