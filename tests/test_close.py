from tests.harness import GuideCase
from tests.phone import Phone, manuscript


class CloseTests(GuideCase):
    def start_call(self):
        published = self.call('publish', route_id='ferry', segments=manuscript())
        dialed = self.call('dial', route_id='ferry', line='A')
        return dialed['session_id'], published['edition_id']

    def test_t7_fixed_archive_and_hangup_replay(self):
        session, edition = self.start_call()
        code, result = Phone(self.guide, session).press('A', 1)
        self.assertEqual(code, 200)
        self.assert_played(result, 2, 2, 'edge-2')
        self.assertEqual(self.call('archive', 409, session_id=session)['reason'], 'open_session')
        closed = self.call('hangup', session_id=session, request_id='end-1')
        self.assertEqual(closed['through_order'], 1)
        self.assertEqual(closed, self.call('hangup', session_id=session, request_id='end-1'))
        self.assertEqual(self.call('hangup', 409, session_id=session, request_id='different')['reason'],
                         'hangup_conflict')
        sealed = self.call('archive', session_id=session)
        document = sealed['archive']
        self.assertEqual(document['edition_id'], edition)
        self.assertEqual(document['entries'], [
            {'segment_number': 1, 'play_number': 1, 'edition_id': edition, 'ticket': 'opening',
             'source': 'old/采访-1', 'operation_order': 0},
            {'segment_number': 2, 'play_number': 2, 'edition_id': edition, 'ticket': 'edge-2',
             'source': 'old/采访-2', 'operation_order': 1},
        ])
        self.guide.restart()
        self.assertEqual(self.call('archive', archive_number=document['archive_number']), sealed)
        self.assertEqual(self.call('archive', session_id=session), sealed)

    def test_t7_closed_session_blocks_new_signals_and_releases_line(self):
        session, _ = self.start_call()
        phone = Phone(self.guide, session)
        self.assertEqual(phone.edge('A', 1, 'down')[0], 200)
        self.call('hangup', session_id=session, request_id='end')
        for sequence, direction in ((2, 'up'), (3, 'down'), (4, 'up')):
            status, result = phone.edge('A', sequence, direction)
            self.assertEqual(status, 409)
            self.assertEqual(result['reason'], 'closed_session')
        new_call = self.call('dial', route_id='ferry', line='A')
        self.assertNotEqual(new_call['session_id'], session)
        self.assertEqual(self.actual_numbers(session), [1])
        sealed = self.call('archive', session_id=session)['archive']
        self.assertEqual([entry['ticket'] for entry in sealed['entries']], ['opening'])

    def test_t7_original_source_after_republication(self):
        session, original = self.start_call()
        status, reply = Phone(self.guide, session).press('A', 1)
        self.assertEqual(status, 200)
        self.assert_played(reply, 2, 2, 'edge-2')
        self.call('hangup', session_id=session, request_id='close-before-edit')
        revised = self.call('publish', route_id='ferry', segments=manuscript('new'))
        self.assertNotEqual(original, revised['edition_id'])
        rendered = self.call('archive', session_id=session)['archive']
        self.guide.restart()
        received = self.call('archive', archive_number=rendered['archive_number'])['archive']
        self.assertEqual(received, rendered)
        self.assertEqual([(item['edition_id'], item['segment_number'], item['source'])
                          for item in received['entries']], [(original, 1, 'old/采访-1'), (original, 2, 'old/采访-2')])

    def test_t8_archive_waits_when_actual_outcome_unavailable(self):
        session, _ = self.start_call()
        key = session, 'edge-2'
        self.guide.windows.drop_reply.add(key)
        self.guide.windows.hidden.add(key)
        status, result = Phone(self.guide, session).press('A', 1)
        self.assertEqual(status, 202)
        self.assert_pending(result, 'play_reply_lost')
        self.assertEqual(self.actual_numbers(session), [1, 2])
        closed = self.call('hangup', session_id=session, request_id='awaiting-result')
        self.assertEqual(closed['through_order'], 1)
        self.assert_pending(self.call('archive', 202, session_id=session), 'outcomes_unconfirmed')
        self.assertIsNone(self.guide.sealed(session))
        self.guide.restart()
        self.assert_pending(self.call('archive', 202, session_id=session), 'outcomes_unconfirmed')
        self.guide.windows.hidden.remove(key)
        sealed = self.call('archive', session_id=session)
        self.assertEqual([item['segment_number'] for item in sealed['archive']['entries']], [1, 2])
        self.assertEqual(self.call('archive', archive_number=sealed['archive']['archive_number']), sealed)

    def test_issued_work_can_settle_after_close_and_queued_work_cannot_start(self):
        session, _ = self.start_call()
        key = session, 'edge-2'
        self.guide.windows.held_before.add(key)
        phone = Phone(self.guide, session)
        code, first = phone.press('A', 1)
        self.assertEqual(code, 202)
        self.assert_pending(first, 'play_deferred')
        code, second = phone.press('A', 3)
        self.assertEqual(code, 202)
        self.assert_pending(second)
        self.assertEqual(self.call('hangup', session_id=session, request_id='end')['through_order'], 1)
        self.assert_pending(self.call('archive', 202, session_id=session))
        self.assertEqual(self.call('receipt', 409, session_id=session, ticket='edge-4')['reason'], 'outside_close')
        self.guide.windows.held_before.remove(key)
        self.assert_played(self.call('receipt', session_id=session, ticket='edge-2'), 2, 2, 'edge-2')
        self.assertEqual(self.actual_numbers(session), [1, 2])
        sealed = self.call('archive', session_id=session)['archive']
        self.assertEqual([item['ticket'] for item in sealed['entries']], ['opening', 'edge-2'])
