from contextlib import closing

from calls.http_api import open_database
from tests.harness import GuideCase
from tests.phone import Phone, manuscript


class OpenTests(GuideCase):
    def test_t1_fixed_edition_and_new_entry(self):
        old = self.call('publish', route_id='ferry', segments=manuscript())
        first = self.call('dial', route_id='ferry', line='A')
        self.assertEqual(first['status'], 'dialed')
        self.assertEqual(first['receipt']['text'], 'old：清晨从老渡口出船。')
        self.assertEqual(first['receipt']['play_number'], 1)
        self.assertEqual(first, self.call('dial', route_id='ferry', line='A'))
        revised = self.call('publish', route_id='ferry', segments=manuscript('new'))
        second = self.call('dial', route_id='ferry', line='B')
        self.assertNotEqual(old['edition_id'], revised['edition_id'])
        self.assertEqual(second['edition_id'], revised['edition_id'])
        self.assertEqual(second['receipt']['text'], 'new：清晨从老渡口出船。')
        status, answer = Phone(self.guide, first['session_id']).press('A', 1)
        self.assertEqual(status, 200)
        actual = self.assert_played(answer, 2, 2, 'edge-2')
        self.assertEqual(actual['text'], 'old：船工沿石阶挑担。')
        self.assertEqual(actual['edition_id'], old['edition_id'])
        self.assertEqual(self.actual_numbers(first['session_id']), [1, 2])

    def test_t1_no_edition(self):
        result = self.call('dial', 404, route_id='unknown', line='A')
        self.assertEqual(result, {'status': 'rejected', 'reason': 'unavailable_edition'})
        with closing(open_database(self.guide.database)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM call_sessions').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM play_starts').fetchone()[0], 0)
        self.call('publish', route_id='known', segments=manuscript())
        self.assertEqual(self.call('dial', route_id='known', line='A')['status'], 'dialed')

    def test_t1_restart_catalog(self):
        old = self.call('publish', route_id='ferry', segments=manuscript())
        existing = self.call('dial', route_id='ferry', line='A')
        latest = self.call('publish', route_id='ferry', segments=manuscript('revised'))
        self.guide.restart()
        new_call = self.call('dial', route_id='ferry', line='B')
        self.assertEqual(new_call['receipt']['edition_id'], latest['edition_id'])
        self.assertEqual(new_call['receipt']['source'], 'revised/采访-1')
        historical = self.call('receipt', session_id=existing['session_id'], ticket='opening')
        self.assertEqual(historical['receipt']['edition_id'], old['edition_id'])
        self.assertEqual(historical['receipt'], existing['receipt'])

    def test_t2_invalid_republication_preserves_entry(self):
        original = self.call('publish', route_id='ferry', segments=manuscript())
        rejected = self.call('publish', 409, route_id='ferry', segments=[])
        self.assertEqual(rejected['reason'], 'empty_segments')
        malformed = manuscript('bad')
        malformed[1]['text'] = '  '
        rejected = self.call('publish', 409, route_id='ferry', segments=malformed)
        self.assertEqual(rejected['reason'], 'invalid_segment')
        dialed = self.call('dial', route_id='ferry', line='A')
        self.assertEqual(dialed['edition_id'], original['edition_id'])
        self.assertEqual(dialed['receipt']['source'], 'old/采访-1')
        self.assertEqual(self.actual_numbers(dialed['session_id']), [1])
