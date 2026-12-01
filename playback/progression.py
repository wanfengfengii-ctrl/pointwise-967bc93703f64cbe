from dataclasses import dataclass

from catalog.editions import EditionSegment, load_edition
from playback.history import last_start


@dataclass(frozen=True)
class PlayDecision:
    edition_id: int
    segment: EditionSegment | None
    play_number: int | None


def _select(db, edition_id, segment_number, play_number):
    edition = load_edition(db, edition_id)
    if edition is None or not edition.segments:
        raise RuntimeError('bound edition missing')
    if segment_number > len(edition.segments):
        return PlayDecision(edition_id, None, None)
    return PlayDecision(edition_id, edition.segments[segment_number - 1], play_number)


def select_first_segment(db, edition_id):
    return _select(db, edition_id, 1, 1)


def select_next_segment(db, session_id, edition_id):
    actual = last_start(db, session_id)
    if actual is None or actual.edition_id != edition_id:
        raise RuntimeError('opening start missing from bound edition')
    return _select(db, edition_id, actual.segment_number + 1, actual.play_number + 1)
