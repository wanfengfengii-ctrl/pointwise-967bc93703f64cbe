from calls.admission import read_session
from calls.lines import classify_edge_line
from keys.delivery import queue_press
from keys.ledger import EdgeRecord, find_edge, next_sequence, read_contiguous_edges, save_cursor, store_edge
from keys.presses import apply_ordered_edge
from keys.recovery import EdgeResult as EdgeResult
from keys.recovery import recover_edge_result, resume_deliveries


def edge(db, session_id, line, sequence, key, direction, hooks=None):
    candidate = EdgeRecord(session_id, sequence, line, key, direction)
    with db:
        db.execute('BEGIN IMMEDIATE')
        session = read_session(db, session_id)
        if session is None:
            return EdgeResult('rejected', sequence, reason='unknown_session')
        original = find_edge(db, session_id, sequence)
        if original is not None:
            if original.parameters != candidate.parameters:
                return EdgeResult('rejected', sequence, reason='edge_conflict')
        else:
            if session.closed:
                return EdgeResult('rejected', sequence, reason='closed_session')
            if key != 'next' or direction not in ('up', 'down'):
                return EdgeResult('rejected', sequence, reason='unsupported_signal')
            if classify_edge_line(db, session_id, line, sequence) is None:
                return EdgeResult('rejected', sequence, reason='wrong_line')
            store_edge(db, candidate)
            cursor = next_sequence(db, session_id, session.first_sequence)
            contiguous = read_contiguous_edges(db, session_id, cursor)
            for ordered in contiguous:
                completed = apply_ordered_edge(db, ordered)
                if completed is not None:
                    queue_press(db, completed)
            if contiguous:
                save_cursor(db, session_id, contiguous[-1].sequence + 1)
    outcomes = resume_deliveries(db, session_id, hooks)
    return recover_edge_result(db, session_id, sequence, outcomes, hooks)
