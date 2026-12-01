import argparse
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, HTTPServer

from archive.retrieval import archive
from archive.sealing import init_archive_schema
from calls.admission import dial, init_session_schema
from calls.closing import hangup
from calls.handover import handover
from calls.lines import init_line_schema
from catalog.editions import init_edition_schema
from catalog.publication import publish
from catalog.routes import init_route_schema
from keys.admission import edge
from keys.delivery import init_delivery_schema
from keys.gap import gap_request, init_gap_schema
from keys.ledger import init_edge_schema
from keys.presses import init_press_schema
from keys.recovery import lookup_delivery_receipt
from playback.dispatch import init_play_jobs_schema
from playback.history import init_history_schema
from playback.receipts import init_receipt_schema


MAX_BODY = 256 * 1024
MAX_SEQUENCE = 9223372036854775806


def open_database(path):
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_database(db):
    with db:
        db.execute('BEGIN IMMEDIATE')
        for initialize in (init_route_schema, init_edition_schema, init_session_schema, init_line_schema,
                           init_edge_schema, init_press_schema, init_delivery_schema, init_play_jobs_schema,
                           init_history_schema, init_receipt_schema, init_archive_schema, init_gap_schema):
            initialize(db)


OPERATIONS = {
    '/publish': (publish, {'route_id': str, 'segments': list}, {}, False),
    '/dial': (dial, {'route_id': str, 'line': str}, {'first_sequence': int}, True),
    '/edge': (edge, {'session_id': int, 'line': str, 'sequence': int, 'key': str, 'direction': str}, {}, True),
    '/gap': (gap_request, {'session_id': int, 'sequence': int}, {}, True),
    '/handover': (handover, {'session_id': int, 'old_line': str, 'new_line': str, 'cutoff': int}, {}, False),
    '/receipt': (lookup_delivery_receipt, {'session_id': int, 'ticket': str}, {}, True),
    '/hangup': (hangup, {'session_id': int, 'request_id': str}, {}, False),
    '/archive': (archive, {}, {'session_id': int, 'archive_number': str}, True),
}


def _valid_fields(payload, required, optional):
    if not isinstance(payload, dict) or not required.keys() <= payload.keys() <= (required | optional).keys():
        return False
    fields = required | optional
    for name, value in payload.items():
        if type(value) is not fields[name]:
            return False
        if isinstance(value, int) and not (int(name != 'cutoff') <= value <= MAX_SEQUENCE):
            return False
        if isinstance(value, str) and not (0 < len(value) <= 128 and value.isprintable() and value == value.strip()):
            return False
    return True


def _http_status(result):
    if result['status'] == 'pending':
        return 202
    if result['status'] != 'rejected':
        return 200
    reason = result['reason']
    if reason in {'unknown_session', 'unknown_ticket', 'unknown_archive', 'unavailable_edition'}:
        return 404
    if reason == 'invalid_fields':
        return 400
    return 409


class GuideRequestHandler(BaseHTTPRequestHandler):
    def _send(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _reject(self, status, reason):
        self._send(status, {'status': 'rejected', 'reason': reason})

    def do_POST(self):
        operation = OPERATIONS.get(self.path)
        if operation is None:
            self._reject(404, 'unknown_operation')
            return
        try:
            length = int(self.headers.get('Content-Length', ''))
            if not 0 < length <= MAX_BODY:
                self._reject(400, 'invalid_length')
                return
            payload = json.loads(self.rfile.read(length).decode('utf-8'))
        except (ValueError, RecursionError):
            self._reject(400, 'malformed_json')
            return
        action, required, optional, needs_hooks = operation
        if not _valid_fields(payload, required, optional):
            self._reject(400, 'invalid_fields')
            return
        if needs_hooks:
            payload['hooks'] = self.server.playback_hooks
        try:
            with closing(open_database(self.server.database)) as db:
                result = action(db, **payload)
        except sqlite3.Error as exc:
            self.log_error('SQLite operation failed: %s', type(exc).__name__)
            self._send(500, {'status': 'error', 'reason': 'database_error'})
            return
        if not isinstance(result, dict):
            result = {name: value for name, value in asdict(result).items() if value is not None}
        self._send(_http_status(result), result)


def create_server(database, port=8765, hooks=None):
    with closing(open_database(database)) as db:
        initialize_database(db)
    server = HTTPServer(('127.0.0.1', port), GuideRequestHandler)
    server.database = database
    server.playback_hooks = hooks
    return server


def main():
    parser = argparse.ArgumentParser(description='Local oral history telephone guide')
    parser.add_argument('--database', required=True)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    with create_server(args.database, args.port) as server:
        print(f'Listening at http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
