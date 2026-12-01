from dataclasses import dataclass

from playback.history import list_actual_starts


@dataclass(frozen=True)
class ArchiveEntry:
    play_number: int
    segment_number: int
    operation_order: int
    ticket: str
    edition_id: int
    source: str


def assemble_archive(db, session_id, through_order):
    starts = list_actual_starts(db, session_id)
    return tuple(ArchiveEntry(start.play_number, start.segment_number, start.operation_order,
                              start.ticket, start.edition_id, start.source)
                 for start in starts if start.operation_order <= through_order)
