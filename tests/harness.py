import json
import threading
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from archive.sealing import load_sealed_by_session
from calls.http_api import create_server, open_database
from playback.dispatch import dispatch_operation
from playback.history import list_actual_starts
from playback.simulator import PlaybackHooks


class PlaybackWindows:
    def __init__(self):
        self.held_before = set()
        self.drop_reply = set()
        self.hidden = set()
        self.held_commands = {}
        self.hooks = PlaybackHooks(self.before_start, self.send_result, self.can_observe)

    def before_start(self, command):
        key = command.session_id, command.ticket
        if key not in self.held_before:
            return True
        self.held_commands.setdefault(key, command)
        return False

    def send_result(self, command):
        key = command.session_id, command.ticket
        if key not in self.drop_reply:
            return True
        self.drop_reply.remove(key)
        self.held_commands.setdefault(key, command)
        return False

    def can_observe(self, session_id, ticket):
        return (session_id, ticket) not in self.hidden


class RunningGuide:
    def __init__(self, database):
        self.database = database
        self.windows = PlaybackWindows()
        self.opener = build_opener(ProxyHandler({}))
        self.server = None
        self.restart()

    def restart(self):
        self.close()
        self.server = create_server(self.database, port=0, hooks=self.windows.hooks)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        self.thread.start()

    def close(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join()
            self.server = None

    def request(self, operation, **payload):
        address = f'http://127.0.0.1:{self.server.server_port}/{operation}'
        req = Request(address, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
        try:
            with self.opener.open(req, timeout=5) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)

    def actual(self, session_id):
        with closing(open_database(self.database)) as db:
            return list_actual_starts(db, session_id)

    def sealed(self, session_id):
        with closing(open_database(self.database)) as db:
            return load_sealed_by_session(db, session_id)

    def late_command(self, session_id, ticket):
        command = self.windows.held_commands[session_id, ticket]
        with closing(open_database(self.database)) as db:
            return dispatch_operation(db, command, self.windows.hooks)


class GuideCase(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.guide = RunningGuide(Path(directory.name) / 'guide.sqlite3')
        self.addCleanup(self.guide.close)

    def call(self, operation, http_status=200, **payload):
        actual_status, body = self.guide.request(operation, **payload)
        self.assertEqual(actual_status, http_status, body)
        return body

    def assert_pending(self, response, reason=None):
        self.assertEqual(response['status'], 'pending')
        self.assertNotIn('receipt', response)
        self.assertNotIn('archive', response)
        if reason is not None:
            self.assertEqual(response['reason'], reason)

    def assert_played(self, response, segment, play_number, ticket):
        self.assertEqual(response['status'], 'played')
        receipt = response['receipt']
        self.assertEqual((receipt['segment_number'], receipt['play_number'], receipt['ticket']),
                         (segment, play_number, ticket))
        return receipt

    def actual_numbers(self, session_id):
        return [start.segment_number for start in self.guide.actual(session_id)]
