from tests.harness import GuideCase
from tests.phone import Phone, manuscript


class ContinueTests(GuideCase):
    def start_call(self, first_sequence=1, count=4):
        self.call('publish', route_id='ferry', segments=manuscript(count=count))
        dialed = self.call('dial', route_id='ferry', line='A', first_sequence=first_sequence)
        return dialed['session_id']

    def signal(self, session_id, line, sequence, direction, http=200, key='next'):
        return self.call('edge', http, session_id=session_id, line=line, sequence=sequence,
                         key=key, direction=direction)

    def transfer(self, session_id, cutoff, code=200, target='B'):
        return self.call('handover', code, session_id=session_id, old_line='A', new_line=target, cutoff=cutoff)

    def test_t3_two_real_presses_and_replay(self):
        session = self.start_call()
        phone = Phone(self.guide, session)
        status, one = phone.press('A', 1)
        self.assertEqual(status, 200)
        first = self.assert_played(one, 2, 2, 'edge-2')
        status, two = phone.press('A', 3)
        self.assertEqual(status, 200)
        self.assert_played(two, 3, 3, 'edge-4')
        for sequence, direction in ((1, 'down'), (2, 'up')):
            original = self.signal(session, 'A', sequence, direction)
            self.assertEqual(original['receipt'], first)
        self.assertEqual(self.actual_numbers(session), [1, 2, 3])

    def test_t3_route_end(self):
        session = self.start_call(count=2)
        phone = Phone(self.guide, session)
        code, answer = phone.press('A', 1)
        self.assertEqual(code, 200)
        self.assert_played(answer, 2, 2, 'edge-2')
        status, result = phone.press('A', 3)
        self.assertEqual(status, 200)
        self.assertEqual(result, {'status': 'end', 'sequence': 4, 'ticket': 'edge-4'})
        self.assertEqual(self.call('receipt', session_id=session, ticket='edge-4'),
                         {'status': 'end', 'ticket': 'edge-4'})
        self.assertEqual(self.actual_numbers(session), [1, 2])
        self.call('hangup', session_id=session, request_id='route-end')
        artifact = self.call('archive', session_id=session)['archive']
        self.assertEqual([entry['segment_number'] for entry in artifact['entries']], [1, 2])
        self.assertEqual(artifact['through_order'], 2)

    def test_t4_cross_line_press(self):
        session = self.start_call(17)
        self.assertEqual(self.signal(session, 'A', 17, 'down')['status'], 'accepted')
        self.assertEqual(self.transfer(session, 17)['status'], 'transferred')
        first = self.assert_played(self.signal(session, 'B', 18, 'up'), 2, 2, 'edge-18')
        self.assertEqual(self.signal(session, 'A', 17, 'down')['receipt'], first)
        self.assertEqual(self.signal(session, 'B', 18, 'up')['receipt'], first)
        self.signal(session, 'B', 19, 'down')
        self.assert_played(self.signal(session, 'B', 20, 'up'), 3, 3, 'edge-20')
        self.assertEqual(self.actual_numbers(session), [1, 2, 3])

    def test_t4_cutoff_replay(self):
        session = self.start_call(17)
        original = self.signal(session, 'A', 17, 'down')
        moved = self.transfer(session, 17)
        self.assertEqual(self.transfer(session, 17), moved)
        self.assertEqual(self.signal(session, 'A', 17, 'down'), original)
        self.assertEqual(self.signal(session, 'A', 18, 'up', 409)['reason'], 'wrong_line')
        first = self.signal(session, 'B', 18, 'up')
        self.assert_played(first, 2, 2, 'edge-18')
        self.signal(session, 'B', 19, 'down')
        self.assert_played(self.signal(session, 'B', 20, 'up'), 3, 3, 'edge-20')
        self.assertEqual(self.actual_numbers(session), [1, 2, 3])

    def test_t5_gap_keeps_prior_order_and_other_call_moves(self):
        session = self.start_call(17)
        other = self.call('dial', route_id='ferry', line='C')['session_id']
        self.signal(session, 'A', 17, 'down')
        self.transfer(session, 17)
        self.assert_pending(self.signal(session, 'B', 19, 'down', 202), 'edge_gap')
        self.assert_pending(self.signal(session, 'B', 20, 'up', 202), 'edge_gap')
        self.assert_pending(self.call('receipt', 202, session_id=session, ticket='edge-20'), 'edge_gap')
        self.assertEqual(self.actual_numbers(session), [1])
        code, result = Phone(self.guide, other).press('C', 1)
        self.assertEqual(code, 200)
        self.assert_played(result, 2, 2, 'edge-2')
        self.assertEqual(self.actual_numbers(other), [1, 2])
        self.assert_played(self.signal(session, 'B', 18, 'up'), 2, 2, 'edge-18')
        self.assert_played(self.call('receipt', session_id=session, ticket='edge-20'), 3, 3, 'edge-20')
        self.assertEqual(self.actual_numbers(session), [1, 2, 3])

    def test_transfer_waits_for_old_evidence_and_checks_occupancy(self):
        session = self.start_call(17)
        other = self.call('dial', route_id='ferry', line='C')['session_id']
        self.assertNotEqual(other, session)
        self.assertEqual(self.transfer(session, 17, 409, 'C')['reason'], 'line_in_use')
        self.assert_pending(self.transfer(session, 17, 202), 'edge_gap')
        self.assertEqual(self.signal(session, 'B', 18, 'up', 409)['reason'], 'wrong_line')
        self.assertEqual(self.signal(session, 'A', 18, 'up', 409)['reason'], 'wrong_line')
        self.guide.restart()
        self.assertEqual(self.transfer(session, 18, 409)['reason'], 'transfer_conflict')
        self.signal(session, 'A', 17, 'down')
        self.assertEqual(self.transfer(session, 17)['status'], 'transferred')
        self.assert_played(self.signal(session, 'B', 18, 'up'), 2, 2, 'edge-18')

    def test_t6_lost_reply_after_commit(self):
        session = self.start_call()
        key = session, 'edge-2'
        self.guide.windows.drop_reply.add(key)
        self.guide.windows.hidden.add(key)
        self.signal(session, 'A', 1, 'down')
        self.assert_pending(self.signal(session, 'A', 2, 'up', 202), 'play_reply_lost')
        self.assertEqual(self.actual_numbers(session), [1, 2])
        self.signal(session, 'A', 3, 'down')
        self.transfer(session, 3)
        self.guide.restart()
        self.assert_pending(self.guide.late_command(*key), 'outcome_unavailable')
        self.assert_pending(self.signal(session, 'B', 4, 'up', 202))
        self.assertEqual(self.actual_numbers(session), [1, 2])
        self.guide.windows.hidden.remove(key)
        original = self.assert_played(self.signal(session, 'A', 2, 'up'), 2, 2, 'edge-2')
        self.assertEqual(self.guide.late_command(*key)['receipt'], original)
        self.assertEqual(self.signal(session, 'A', 2, 'down', 409)['reason'], 'edge_conflict')
        self.assertEqual(self.signal(session, 'A', 2, 'up', 409, 'other')['reason'], 'edge_conflict')
        self.assertEqual(self.call('receipt', session_id=session, ticket='edge-2')['receipt'], original)
        self.assert_played(self.call('receipt', session_id=session, ticket='edge-4'), 3, 3, 'edge-4')
        self.assertEqual([p.ticket for p in self.guide.actual(session)], ['opening', 'edge-2', 'edge-4'])

    def test_t6_before_commit(self):
        session = self.start_call()
        key = session, 'edge-2'
        self.guide.windows.held_before.add(key)
        self.signal(session, 'A', 1, 'down')
        self.assert_pending(self.signal(session, 'A', 2, 'up', 202), 'play_deferred')
        self.signal(session, 'A', 3, 'down')
        self.transfer(session, 3)
        self.guide.restart()
        self.assert_pending(self.signal(session, 'B', 4, 'up', 202))
        self.assert_pending(self.call('receipt', 202, session_id=session, ticket='edge-4'))
        self.assertEqual(self.actual_numbers(session), [1])
        self.guide.windows.held_before.remove(key)
        self.assert_pending(self.guide.late_command(*key), 'stale_line')
        self.assertEqual(self.actual_numbers(session), [1])
        original = self.assert_played(self.call('receipt', session_id=session, ticket='edge-2'), 2, 2, 'edge-2')
        self.assertEqual(self.guide.late_command(*key)['receipt'], original)
        self.assert_played(self.call('receipt', session_id=session, ticket='edge-4'), 3, 3, 'edge-4')
        self.assertEqual(self.actual_numbers(session), [1, 2, 3])

    def test_unmatched_signal_cannot_start_playback(self):
        session = self.start_call()
        self.assertEqual(self.signal(session, 'A', 1, 'up', 409)['reason'], 'unmatched_up')
        self.signal(session, 'A', 2, 'down')
        self.assertEqual(self.signal(session, 'A', 3, 'down', 409)['reason'], 'already_pressed')
        self.assert_played(self.signal(session, 'A', 4, 'up'), 2, 2, 'edge-4')
        self.assertEqual(self.actual_numbers(session), [1, 2])
