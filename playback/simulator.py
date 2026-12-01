from dataclasses import dataclass
from typing import Callable

from catalog.editions import EditionSegment
from playback.history import PlayStart, record_start


@dataclass(frozen=True)
class PlayCommand:
    session_id: int
    ticket: str
    operation_order: int
    epoch: int
    line: str


@dataclass(frozen=True)
class PlaybackHooks:
    before_start: Callable[[PlayCommand], bool] | None = None
    send_result: Callable[[PlayCommand], bool] | None = None
    can_observe: Callable[[int, str], bool] | None = None


def start_simulated_playback(db, command, edition_id, segment: EditionSegment, play_number):
    start = PlayStart(command.session_id, command.ticket, command.operation_order, edition_id,
                      segment.number, play_number, segment.source, segment.text)
    record_start(db, start)
    return start
