from dataclasses import dataclass

from calls.admission import read_session
from keys.delivery import confirm_delivery, issue_press, pending_deliveries, read_delivery
from keys.gap import candidate_pending_tickets, read_gap_case
from keys.ledger import find_edge
from keys.presses import press_ticket
from playback.dispatch import dispatch_operation, start_first_segment
from playback.receipts import receipt


def _ticket_awaits_gap(db, session_id, ticket):
    case = read_gap_case(db, session_id)
    if case is None or case.status != 'open':
        return False
    return ticket in candidate_pending_tickets(db, session_id, case.sequence)


@dataclass(frozen=True)
class EdgeResult:
    status: str
    sequence: int
    ticket: str | None = None
    reason: str | None = None
    receipt: dict | None = None


def resume_deliveries(db, session_id, hooks):
    opening = receipt(db, session_id, 'opening', hooks)
    if opening['status'] != 'played':
        opening = start_first_segment(db, session_id, hooks)
        if opening['status'] != 'played':
            return {}
    results = {}
    for pending in pending_deliveries(db, session_id):
        command = issue_press(db, session_id, pending.ticket)
        if command is None:
            break
        result = dispatch_operation(db, command, hooks)
        results[pending.ticket] = result
        if result['status'] not in ('played', 'end'):
            break
        confirm_delivery(db, session_id, pending.ticket)
    return results


def recover_edge_result(db, session_id, sequence, outcomes, hooks=None):
    record = find_edge(db, session_id, sequence)
    if record.interpretation == 'pending':
        ticket = press_ticket(sequence) if record.direction == 'up' else None
        if read_session(db, session_id).closed:
            return EdgeResult('rejected', sequence, ticket, 'outside_close')
        return EdgeResult('pending', sequence, ticket, 'edge_gap')
    if record.interpretation == 'accepted':
        return EdgeResult('accepted', sequence)
    if record.interpretation != 'complete':
        return EdgeResult('rejected', sequence, reason=record.interpretation)
    ticket = record.ticket
    result = outcomes.get(ticket)
    if result is None:
        delivery = read_delivery(db, session_id, ticket)
        if not delivery.issued and read_session(db, session_id).closed:
            return EdgeResult('rejected', sequence, ticket, 'outside_close')
        result = receipt(db, session_id, ticket, hooks)
    return EdgeResult(result['status'], sequence, ticket, result.get('reason'), result.get('receipt'))


def lookup_delivery_receipt(db, session_id, ticket, hooks=None):
    session = read_session(db, session_id)
    if session is None:
        return {'status': 'rejected', 'reason': 'unknown_session'}
    if ticket == 'opening':
        return start_first_segment(db, session_id, hooks)
    delivery = read_delivery(db, session_id, ticket)
    if delivery is None:
        suffix = ticket.removeprefix('edge-')
        if suffix != ticket and suffix.isascii() and suffix.isdecimal() and len(suffix) <= 19:
            sequence = int(suffix)
            if 0 < sequence <= 9223372036854775806 and ticket == press_ticket(sequence):
                edge = find_edge(db, session_id, sequence)
                if edge is not None and edge.direction == 'up' and edge.interpretation == 'pending':
                    if session.closed:
                        return {'status': 'rejected', 'reason': 'outside_close'}
                    return {'status': 'pending', 'ticket': ticket, 'reason': 'edge_gap'}
                if _ticket_awaits_gap(db, session_id, ticket):
                    if session.closed:
                        return {'status': 'rejected', 'reason': 'outside_close'}
                    return {'status': 'pending', 'ticket': ticket, 'reason': 'edge_gap'}
        return {'status': 'rejected', 'reason': 'unknown_ticket'}
    if not delivery.issued and session.closed:
        return {'status': 'rejected', 'reason': 'outside_close'}
    if not delivery.settled:
        outcomes = resume_deliveries(db, session_id, hooks)
        if ticket in outcomes:
            return outcomes[ticket]
    return receipt(db, session_id, ticket, hooks)
