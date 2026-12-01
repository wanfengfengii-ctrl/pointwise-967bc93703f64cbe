from dataclasses import dataclass

from calls.admission import read_session
from calls.lines import apply_line_transfer, current_binding, line_owner
from keys.gap import read_gap_case
from keys.ledger import highest_sequence, next_sequence


@dataclass(frozen=True)
class HandoverResult:
    status: str
    session_id: int
    cutoff: int
    line: str | None = None
    epoch: int | None = None
    reason: str | None = None


def handover(db, session_id, old_line, new_line, cutoff):
    def reject(reason):
        return HandoverResult('rejected', session_id, cutoff, reason=reason)

    with db:
        db.execute('BEGIN IMMEDIATE')
        session = read_session(db, session_id)
        if session is None:
            return reject('unknown_session')
        exact = db.execute('''
            SELECT from_epoch, confirmed FROM line_transfers
            WHERE session_id = ? AND old_line = ? AND new_line = ? AND cutoff = ?
        ''', (session_id, old_line, new_line, cutoff)).fetchone()
        if exact is not None and exact['confirmed']:
            return HandoverResult('transferred', session_id, cutoff, new_line, exact['from_epoch'] + 1)
        if session.closed:
            return reject('closed_session')
        open_gap = read_gap_case(db, session_id)
        if open_gap is not None and open_gap.status == 'open':
            return reject('gap_open')
        binding = current_binding(db, session_id)
        if binding.line != old_line or old_line == new_line:
            return reject('wrong_line')
        if line_owner(db, new_line) is not None:
            return reject('line_in_use')
        proposal = db.execute('''
            SELECT new_line, cutoff FROM line_transfers WHERE session_id = ? AND from_epoch = ?
        ''', (session_id, binding.epoch)).fetchone()
        if proposal is not None and tuple(proposal) != (new_line, cutoff):
            return reject('transfer_conflict')
        highest = highest_sequence(db, session_id)
        if cutoff < binding.first_sequence - 1 or (highest is not None and cutoff < highest):
            return reject('invalid_cutoff')
        if proposal is None:
            db.execute('''
                INSERT INTO line_transfers(session_id, from_epoch, old_line, new_line, cutoff)
                VALUES (?, ?, ?, ?, ?)
            ''', (session_id, binding.epoch, old_line, new_line, cutoff))
        if next_sequence(db, session_id, session.first_sequence) <= cutoff:
            return HandoverResult('pending', session_id, cutoff, reason='edge_gap')
        epoch = apply_line_transfer(db, binding, new_line, cutoff)
        return HandoverResult('transferred', session_id, cutoff, new_line, epoch)
