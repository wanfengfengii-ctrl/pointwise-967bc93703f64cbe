from calls.admission import read_session
from calls.lines import current_binding
from keys.delivery import read_delivery
from playback.progression import select_first_segment, select_next_segment
from playback.receipts import outcome_visible, receipt, save_first_receipt
from playback.simulator import PlayCommand, start_simulated_playback


TERMINAL = ('played', 'end')


def init_play_jobs_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS play_jobs (
            session_id INTEGER NOT NULL REFERENCES call_sessions(session_id),
            operation_order INTEGER NOT NULL CHECK(operation_order >= 0),
            ticket TEXT NOT NULL,
            disposition TEXT NOT NULL CHECK(disposition IN ('pending', 'played', 'end')),
            PRIMARY KEY (session_id, operation_order),
            UNIQUE (session_id, ticket)
        )
    ''')


def _pending(command, reason):
    return {'status': 'pending', 'ticket': command.ticket, 'reason': reason}


def _rejected(reason):
    return {'status': 'rejected', 'reason': reason}


def _job(db, session_id, order):
    return db.execute('''
        SELECT ticket, disposition FROM play_jobs WHERE session_id = ? AND operation_order = ?
    ''', (session_id, order)).fetchone()


def _is_issued(db, command):
    if command.operation_order == 0:
        return command.ticket == 'opening'
    delivery = read_delivery(db, command.session_id, command.ticket)
    return (delivery is not None and delivery.issued
            and delivery.operation_order == command.operation_order)


def start_first_segment(db, session_id, hooks=None):
    binding = current_binding(db, session_id)
    if binding is None:
        return _rejected('unknown_session')
    command = PlayCommand(session_id, 'opening', 0, binding.epoch, binding.line)
    return dispatch_operation(db, command, hooks)


def dispatch_operation(db, command, hooks=None):
    with db:
        db.execute('BEGIN IMMEDIATE')
        session = read_session(db, command.session_id)
        if session is None:
            return _rejected('unknown_session')
        order = command.operation_order
        if not _is_issued(db, command) or (session.closed and order > session.close_order):
            return _rejected('unissued_play')
        job = _job(db, command.session_id, order)
        if job is not None and job['ticket'] != command.ticket:
            return _rejected('play_identity_conflict')
        if job is not None and job['disposition'] in TERMINAL:
            return receipt(db, command.session_id, command.ticket, hooks)

        # The original outcome remains readable across transfer. A new start needs current authority.
        binding = current_binding(db, command.session_id)
        if (binding.epoch, binding.line) != (command.epoch, command.line):
            return _pending(command, 'stale_line')
        if order > 0:
            previous = _job(db, command.session_id, order - 1)
            if previous is None or previous['disposition'] not in TERMINAL:
                return _pending(command, 'predecessor_unconfirmed')
            if not outcome_visible(hooks, command.session_id, previous['ticket']):
                return _pending(command, 'predecessor_unconfirmed')
        if job is None:
            db.execute('''
                INSERT INTO play_jobs(session_id, operation_order, ticket, disposition) VALUES (?, ?, ?, 'pending')
            ''', (command.session_id, order, command.ticket))
        if hooks is not None and hooks.before_start is not None and not hooks.before_start(command):
            return _pending(command, 'play_deferred')

        if order == 0:
            decision = select_first_segment(db, session.edition_id)
        else:
            decision = select_next_segment(db, command.session_id, session.edition_id)
        disposition = 'end'
        if decision.segment is not None:
            existing = db.execute('''
                SELECT * FROM play_starts WHERE session_id = ? AND ticket = ?
            ''', (command.session_id, command.ticket)).fetchone()
            if existing is not None:
                # A gap provisional start for this press already happened on the real line.
                pass
            else:
                start = start_simulated_playback(db, command, decision.edition_id,
                                                 decision.segment, decision.play_number)
                save_first_receipt(db, start)
            disposition = 'played'
        db.execute('UPDATE play_jobs SET disposition = ? WHERE session_id = ? AND operation_order = ?',
                   (disposition, command.session_id, order))
    if hooks is not None and hooks.send_result is not None and not hooks.send_result(command):
        return _pending(command, 'play_reply_lost')
    return receipt(db, command.session_id, command.ticket, hooks)


def read_play_outcomes(db, session_id, through_order, hooks=None):
    rows = db.execute('''
        SELECT operation_order, ticket, disposition FROM play_jobs
        WHERE session_id = ? AND operation_order <= ? ORDER BY operation_order
    ''', (session_id, through_order))
    confirmed = {}
    for row in rows:
        if row['disposition'] in TERMINAL and outcome_visible(hooks, session_id, row['ticket']):
            confirmed[row['operation_order']] = row['disposition']
    return confirmed
