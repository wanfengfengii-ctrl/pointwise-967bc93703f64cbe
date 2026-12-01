import json
from dataclasses import dataclass

from calls.admission import read_session
from calls.lines import current_binding
from catalog.editions import load_edition
from keys.ledger import find_edge, next_sequence
from keys.presses import press_ticket
from playback.dispatch import TERMINAL
from playback.history import PlayStart, last_start, record_start
from playback.progression import select_next_segment
from playback.receipts import outcome_visible, receipt, save_first_receipt
from playback.simulator import PlayCommand


@dataclass(frozen=True)
class GapCase:
    session_id: int
    sequence: int
    status: str
    supplement: str | None
    starts_json: str


def init_gap_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS gap_cases (
            session_id INTEGER PRIMARY KEY REFERENCES call_sessions(session_id),
            sequence INTEGER NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('open', 'settled')),
            supplement TEXT CHECK(supplement IS NULL OR supplement IN ('down', 'up')),
            starts_json TEXT NOT NULL DEFAULT '[]'
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS gap_history (
            session_id INTEGER NOT NULL REFERENCES call_sessions(session_id),
            sequence INTEGER NOT NULL,
            supplement TEXT NOT NULL CHECK(supplement IN ('down', 'up')),
            starts_json TEXT NOT NULL,
            PRIMARY KEY (session_id, sequence)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS gap_plays (
            session_id INTEGER NOT NULL REFERENCES call_sessions(session_id),
            play_number INTEGER NOT NULL,
            operation_order INTEGER NOT NULL,
            ticket TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('pending', 'started')),
            PRIMARY KEY (session_id, play_number)
        )
    ''')


def read_gap_history(db, session_id, sequence):
    row = db.execute('SELECT * FROM gap_history WHERE session_id = ? AND sequence = ?',
                     (session_id, sequence)).fetchone()
    return None if row is None else dict(row)


def _archive_settled_case(db, case):
    db.execute('''
        INSERT INTO gap_history(session_id, sequence, supplement, starts_json)
        VALUES (?, ?, ?, ?)
    ''', (case.session_id, case.sequence, case.supplement, case.starts_json))
    db.execute('DELETE FROM gap_cases WHERE session_id = ?', (case.session_id,))


def provisional_ticket(session_id, play_number):
    return f'gap-pre-{session_id}-{play_number}'


def read_gap_case(db, session_id):
    row = db.execute('SELECT * FROM gap_cases WHERE session_id = ?', (session_id,)).fetchone()
    return None if row is None else GapCase(**dict(row))


def _simulate_press_tickets(db, session_id, gap_sequence, virtual_direction):
    """Dry-run press pairing for one possible direction of the missing edge."""
    is_open = db.execute('SELECT 1 FROM open_presses WHERE session_id = ?',
                         (session_id,)).fetchone() is not None
    tickets = []
    if virtual_direction == 'up':
        if is_open:
            tickets.append(press_ticket(gap_sequence))
            is_open = False
    else:
        is_open = True
    rows = db.execute('''
        SELECT sequence, direction FROM phone_edges
        WHERE session_id = ? AND sequence > ? ORDER BY sequence
    ''', (session_id, gap_sequence))
    for row in rows:
        if row['direction'] == 'down':
            is_open = True
        elif is_open:
            is_open = False
            tickets.append(press_ticket(row['sequence']))
    return tickets


def candidate_pending_tickets(db, session_id, gap_sequence):
    return set(_simulate_press_tickets(db, session_id, gap_sequence, 'up')) | \
        set(_simulate_press_tickets(db, session_id, gap_sequence, 'down'))


def _common_play_numbers(db, session_id, gap_sequence):
    # Real play numbers already include the opening start and every confirmed play.
    base = last_start(db, session_id).play_number
    up_count = len(_simulate_press_tickets(db, session_id, gap_sequence, 'up'))
    down_count = len(_simulate_press_tickets(db, session_id, gap_sequence, 'down'))
    common_count = min(up_count, down_count)
    session = read_session(db, session_id)
    edition = load_edition(db, session.edition_id)
    # Presses past the final segment settle as `end`; they cannot be pre-played.
    capacity = len(edition.segments) - base
    common_count = max(0, min(common_count, capacity))
    return [base + index + 1 for index in range(common_count)]


def start_gap_play(db, session_id, play_number, operation_order, ticket, hooks=None):
    with db:
        db.execute('BEGIN IMMEDIATE')
        state = db.execute('''
            SELECT state FROM gap_plays WHERE session_id = ? AND play_number = ?
        ''', (session_id, play_number)).fetchone()
        if state is None:
            return {'status': 'pending', 'ticket': ticket, 'reason': 'play_unconfirmed'}
        if state['state'] == 'started':
            return receipt(db, session_id, ticket, hooks)
        binding = current_binding(db, session_id)
        command = PlayCommand(session_id, ticket, operation_order, binding.epoch, binding.line)
        if play_number > 1:
            predecessor = db.execute('''
                SELECT ticket, state FROM gap_plays WHERE session_id = ? AND play_number = ?
            ''', (session_id, play_number - 1)).fetchone()
            if predecessor is None:
                # The predecessor is a real (non-provisional) play, e.g. the opening start.
                real = db.execute('''
                    SELECT ticket, disposition FROM play_jobs
                    WHERE session_id = ? AND operation_order = ?
                ''', (session_id, play_number - 2)).fetchone()
                if real is None or real['disposition'] not in TERMINAL \
                        or not outcome_visible(hooks, session_id, real['ticket']):
                    return {'status': 'pending', 'ticket': ticket, 'reason': 'predecessor_unconfirmed'}
            elif predecessor['state'] != 'started' \
                    or not outcome_visible(hooks, session_id, predecessor['ticket']):
                return {'status': 'pending', 'ticket': ticket, 'reason': 'predecessor_unconfirmed'}
        if hooks is not None and hooks.before_start is not None and not hooks.before_start(command):
            return {'status': 'pending', 'ticket': ticket, 'reason': 'play_deferred'}
        session = read_session(db, session_id)
        decision = select_next_segment(db, session_id, session.edition_id)
        if decision.segment is None:
            raise RuntimeError('gap play beyond edition segments')
        start = PlayStart(session_id, ticket, operation_order, decision.edition_id,
                          decision.segment.number, play_number, decision.segment.source,
                          decision.segment.text)
        record_start(db, start)
        save_first_receipt(db, start)
        db.execute('''
            UPDATE gap_plays SET state = 'started' WHERE session_id = ? AND play_number = ?
        ''', (session_id, play_number))
    if hooks is not None and hooks.send_result is not None and not hooks.send_result(command):
        return {'status': 'pending', 'ticket': ticket, 'reason': 'play_reply_lost'}
    return receipt(db, session_id, ticket, hooks)


def resume_gap_plays(db, session_id, hooks=None):
    rows = db.execute('SELECT * FROM gap_plays WHERE session_id = ? ORDER BY play_number',
                      (session_id,))
    for row in rows:
        if row['state'] == 'started':
            if not outcome_visible(hooks, session_id, row['ticket']):
                break
            continue
        result = start_gap_play(db, session_id, row['play_number'],
                                row['operation_order'], row['ticket'], hooks)
        if result['status'] not in TERMINAL:
            break


def _prior_outcomes_confirmed(db, session_id, hooks):
    rows = db.execute('SELECT ticket, disposition FROM play_jobs WHERE session_id = ?', (session_id,))
    for row in rows:
        if row['disposition'] not in TERMINAL:
            return False
        if not outcome_visible(hooks, session_id, row['ticket']):
            return False
    return True


def _check_gap_eligibility(db, session, sequence, hooks):
    if session.closed:
        return 'closed_session'
    if find_edge(db, session.session_id, sequence) is not None:
        return 'gap_sequence_invalid'
    cursor = next_sequence(db, session.session_id, session.first_sequence)
    successor = find_edge(db, session.session_id, sequence + 1)
    if successor is None:
        return 'gap_without_successor'
    if cursor != sequence:
        return 'gap_sequence_invalid'
    if successor.key != 'next':
        return 'gap_successor_missing'
    if not _prior_outcomes_confirmed(db, session.session_id, hooks):
        return 'prior_unconfirmed'
    return None


def _open_gap_case(db, session, sequence):
    planned = _common_play_numbers(db, session.session_id, sequence)
    db.execute('''
        INSERT INTO gap_cases(session_id, sequence, status, starts_json)
        VALUES (?, ?, 'open', ?)
    ''', (session.session_id, sequence, json.dumps(planned)))
    for index, play_number in enumerate(planned, 1):
        db.execute('''
            INSERT INTO gap_plays(session_id, play_number, operation_order, ticket, state)
            VALUES (?, ?, ?, ?, 'pending')
        ''', (session.session_id, play_number, -index,
              provisional_ticket(session.session_id, play_number)))
    return read_gap_case(db, session.session_id)


def _settled_starts(db, session_id, planned_json):
    starts = []
    for play_number in json.loads(planned_json):
        row = db.execute('''
            SELECT segment_number, play_number, edition_id, source, ticket
            FROM play_starts WHERE session_id = ? AND play_number = ?
        ''', (session_id, play_number)).fetchone()
        if row is None:
            continue
        starts.append({
            'segment_number': row['segment_number'],
            'play_number': row['play_number'],
            'edition_id': row['edition_id'],
            'source': row['source'],
            'ticket': row['ticket'],
        })
    return starts


def _settled_response(db, session_id, sequence, planned_json):
    return {
        'session_id': session_id,
        'sequence': sequence,
        'status': 'settled',
        'starts': _settled_starts(db, session_id, planned_json),
    }


def _pending_starts(db, case, hooks):
    planned = json.loads(case.starts_json)
    starts = []
    for play_number in planned:
        row = db.execute('''
            SELECT s.segment_number, s.play_number, s.edition_id, s.source, g.ticket AS gap_ticket
            FROM gap_plays AS g JOIN play_starts AS s
            ON s.session_id = g.session_id AND s.play_number = g.play_number
            WHERE g.session_id = ? AND g.play_number = ? AND g.state = 'started'
        ''', (case.session_id, play_number)).fetchone()
        if row is None or not outcome_visible(hooks, case.session_id, row['gap_ticket']):
            continue
        starts.append({
            'segment_number': row['segment_number'],
            'play_number': row['play_number'],
            'edition_id': row['edition_id'],
            'source': row['source'],
        })
    return starts


def gap_request(db, session_id, sequence, hooks=None):
    with db:
        db.execute('BEGIN IMMEDIATE')
        session = read_session(db, session_id)
        if session is None:
            return {'status': 'rejected', 'reason': 'unknown_session'}
        history = read_gap_history(db, session_id, sequence)
        if history is not None:
            return _settled_response(db, session_id, sequence, history['starts_json'])
        case = read_gap_case(db, session_id)
        if case is not None:
            if case.status == 'settled' and case.sequence == sequence:
                return _settled_response(db, session_id, case.sequence, case.starts_json)
            if case.status == 'open' and case.sequence != sequence:
                return {'status': 'rejected', 'reason': 'gap_conflict'}
            if case.status == 'settled':
                reason = _check_gap_eligibility(db, session, sequence, hooks)
                if reason is not None:
                    return {'status': 'rejected', 'reason': reason}
                _archive_settled_case(db, case)
                case = _open_gap_case(db, session, sequence)
        else:
            reason = _check_gap_eligibility(db, session, sequence, hooks)
            if reason is not None:
                return {'status': 'rejected', 'reason': reason}
            case = _open_gap_case(db, session, sequence)
    if case.status == 'open':
        resume_gap_plays(db, session_id, hooks)
        case = read_gap_case(db, session_id)
        if case.status == 'open':
            return {
                'session_id': session_id,
                'sequence': sequence,
                'status': 'pending',
                'starts': _pending_starts(db, case, hooks),
            }
    return _settled_response(db, session_id, sequence, case.starts_json)


def refresh_gap_planning(db, session_id):
    """Recompute provisional plays from newly arrived original edges (caller holds no transaction)."""
    with db:
        db.execute('BEGIN IMMEDIATE')
        case = read_gap_case(db, session_id)
        if case is None or case.status != 'open':
            return
        common_numbers = _common_play_numbers(db, session_id, case.sequence)
        common_set = set(common_numbers)
        rows = db.execute('''
            SELECT play_number, ticket FROM gap_plays WHERE session_id = ? ORDER BY play_number
        ''', (session_id,)).fetchall()
        for row in rows:
            if row['play_number'] not in common_set:
                # Evidence no longer supports this play under both supplement directions:
                # tear it down so the provisional chain stays the common prefix.
                db.execute('DELETE FROM first_receipts WHERE session_id = ? AND ticket = ?',
                           (session_id, row['ticket']))
                db.execute('DELETE FROM play_starts WHERE session_id = ? AND ticket = ?',
                           (session_id, row['ticket']))
                db.execute('DELETE FROM gap_plays WHERE session_id = ? AND play_number = ?',
                           (session_id, row['play_number']))
        existing = {row['play_number']: row for row in db.execute(
            'SELECT play_number, operation_order, ticket, state FROM gap_plays WHERE session_id = ?',
            (session_id,))}
        kept = sorted(common_set | set(existing))
        db.execute('UPDATE gap_cases SET starts_json = ? WHERE session_id = ?',
                   (json.dumps(kept), session_id))
        next_order = min((row['operation_order'] for row in existing.values()), default=0) - 1
        for play_number in common_numbers:
            if play_number not in existing:
                db.execute('''
                    INSERT INTO gap_plays(session_id, play_number, operation_order, ticket, state)
                    VALUES (?, ?, ?, ?, 'pending')
                ''', (session_id, play_number, next_order,
                      provisional_ticket(session_id, play_number)))
                next_order -= 1


def settle_gap_case(db, session_id):
    """Re-attribute provisional starts to the real presses after the supplement arrives."""
    case = read_gap_case(db, session_id)
    if case is None or case.status != 'open':
        return case
    supplement = find_edge(db, session_id, case.sequence)
    started = db.execute('''
        SELECT play_number, ticket FROM gap_plays
        WHERE session_id = ? AND state = 'started' ORDER BY play_number
    ''', (session_id,)).fetchall()
    presses = {row['operation_order'] + 1: dict(row) for row in db.execute('''
        SELECT * FROM complete_presses WHERE session_id = ?
    ''', (session_id,))}
    # A provisional start at play number N is the play of the press whose play number is N.
    reconciled = []
    for provisional in started:
        press = presses.get(provisional['play_number'])
        if press is None:
            # Not a real press under the actual supplement direction: remove the provisional start.
            db.execute('DELETE FROM first_receipts WHERE session_id = ? AND ticket = ?',
                       (session_id, provisional['ticket']))
            db.execute('DELETE FROM play_starts WHERE session_id = ? AND ticket = ?',
                       (session_id, provisional['ticket']))
            continue
        db.execute('''
            UPDATE play_starts SET ticket = ?, operation_order = ?
            WHERE session_id = ? AND play_number = ?
        ''', (press['ticket'], press['operation_order'], session_id, provisional['play_number']))
        # ON UPDATE CASCADE rewrites the matching first_receipts row to the real ticket.
        reconciled.append(provisional['play_number'])
    # Any provisional play that never actually started is discarded with the planning rows.
    db.execute('DELETE FROM gap_plays WHERE session_id = ?', (session_id,))
    db.execute('''
        UPDATE gap_cases SET status = 'settled', supplement = ?, starts_json = ?
        WHERE session_id = ?
    ''', (supplement.direction, json.dumps(sorted(reconciled)), session_id))
    return read_gap_case(db, session_id)
