from tests.harness import GuideCase
from tests.phone import manuscript


class GapCase(GuideCase):
    def start_call(self, route='ferry-gap', line='A', count=4):
        self.call('publish', route_id=route, segments=manuscript(count=count))
        dialed = self.call('dial', route_id=route, line=line)
        return dialed['session_id'], dialed['edition_id']

    def signal(self, session_id, sequence, direction, line='A', http=200):
        return self.call('edge', http, session_id=session_id, line=line, sequence=sequence,
                         key='next', direction=direction)

    def gap(self, session_id, sequence, http=202):
        return self.call('gap', http, session_id=session_id, sequence=sequence)

    def base_gap(self, session_id):
        self.signal(session_id, 1, 'down')
        self.assert_pending(self.signal(session_id, 3, 'down', http=202), 'edge_gap')
        self.assert_pending(self.signal(session_id, 4, 'up', http=202), 'edge_gap')
        self.assertEqual(self.actual_numbers(session_id), [1])


class GapRegistrationTests(GapCase):
    def test_invalid_fields_and_unknown_session(self):
        session, _ = self.start_call()
        self.base_gap(session)
        code, body = self.guide.request('gap', session_id=session, sequence='2')
        self.assertEqual((code, body['reason']), (400, 'invalid_fields'))
        code, body = self.guide.request('gap', session_id=session, sequence=2, extra=1)
        self.assertEqual((code, body['reason']), (400, 'invalid_fields'))
        code, body = self.guide.request('gap', session_id=9999, sequence=2)
        self.assertEqual((code, body['reason']), (404, 'unknown_session'))

    def test_first_gap_must_be_first_missing_edge_with_successor(self):
        session, _ = self.start_call()
        self.base_gap(session)
        self.assertEqual(self.gap(session, 3, 409)['reason'], 'gap_sequence_invalid')
        self.assertEqual(self.gap(session, 5, 409)['reason'], 'gap_without_successor')
        opened = self.gap(session, 2)
        self.assertEqual(opened, {'session_id': session, 'sequence': 2, 'status': 'pending',
                                  'starts': [
                                      {'segment_number': 2, 'play_number': 2,
                                       'edition_id': opened['starts'][0]['edition_id'],
                                       'source': 'old/采访-2'}]})
        # A second, different gap while one is open is a conflict.
        self.assertEqual(self.gap(session, 5, 409)['reason'], 'gap_conflict')

    def test_pending_gap_blocks_hangup_and_transfer_but_keeps_line(self):
        session, _ = self.start_call()
        self.base_gap(session)
        self.gap(session, 2)
        self.assert_pending(self.call('hangup', 202, session_id=session, request_id='close'),
                            'gap_pending')
        refused = self.call('handover', 409, session_id=session, old_line='A', new_line='B', cutoff=4)
        self.assertEqual(refused['reason'], 'gap_open')
        # The line is retained: a same-parameter dial re-joins the still-open call.
        redial = self.call('dial', route_id='ferry-gap', line='A')
        self.assertEqual(redial['session_id'], session)


class GapSettlementTests(GapCase):
    def test_up_supplement_attributes_b_and_c(self):
        session, edition = self.start_call(count=3)
        self.base_gap(session)
        pending = self.gap(session, 2)
        self.assertEqual([item['play_number'] for item in pending['starts']], [2])
        self.assertEqual(self.actual_numbers(session), [1, 2])
        up = self.signal(session, 2, 'up')
        self.assert_played(up, 2, 2, 'edge-2')
        follow = self.call('receipt', session_id=session, ticket='edge-4')
        self.assert_played(follow, 3, 3, 'edge-4')
        settled = self.gap(session, 2, 200)
        self.assertEqual(settled['status'], 'settled')
        self.assertEqual(settled['starts'], [{
            'segment_number': 2, 'play_number': 2, 'edition_id': edition,
            'source': 'old/采访-2', 'ticket': 'edge-2'}])
        self.assertEqual(self.actual_numbers(session), [1, 2, 3])

    def test_down_supplement_only_b_plays_and_second_press_is_invalid(self):
        session, edition = self.start_call(count=3)
        self.base_gap(session)
        self.gap(session, 2)
        down = self.signal(session, 2, 'down', http=409)
        self.assertEqual(down['reason'], 'already_pressed')
        settled = self.gap(session, 2, 200)
        self.assertEqual(settled['starts'], [{
            'segment_number': 2, 'play_number': 2, 'edition_id': edition,
            'source': 'old/采访-2', 'ticket': 'edge-4'}])
        self.assertEqual(self.actual_numbers(session), [1, 2])
        # The real direction was used to settle even though the signal itself was invalid.
        self.assertEqual(self.call('receipt', session_id=session, ticket='edge-4')['receipt']
                         ['play_number'], 2)
        # Re-sending the opposite direction after settlement is still a conflict.
        self.assertEqual(self.signal(session, 2, 'up', http=409)['reason'], 'edge_conflict')

    def test_duplicate_down_direction_still_settles_gap(self):
        session, _ = self.start_call(count=3)
        self.base_gap(session)
        self.gap(session, 2)
        self.assertEqual(self.signal(session, 2, 'down', http=409)['reason'],
                         'already_pressed')
        settled = self.gap(session, 2, 200)
        self.assertEqual(settled['starts'][0]['ticket'], 'edge-4')


class GapVisibilityTests(GapCase):
    def _hide_provisional(self, session):
        window = {'dropped': False, 'hidden': True}

        def send_result(command):
            if command.session_id == session and not window['dropped']:
                window['dropped'] = True
                return False
            return True

        def can_observe(session_id, ticket):
            return session_id != session or ticket == 'opening' or not window['hidden']

        from playback.simulator import PlaybackHooks
        hooks = PlaybackHooks(send_result=send_result, can_observe=can_observe)
        self.guide.windows.hooks = hooks
        self.guide.server.playback_hooks = hooks
        return window

    def test_provisional_start_hidden_until_observable_and_survives_restart(self):
        session, _ = self.start_call(count=3)
        self.base_gap(session)
        window = self._hide_provisional(session)
        pending = self.gap(session, 2)
        self.assertEqual(pending['starts'], [])
        self.assertTrue(window['dropped'])
        # The playback really happened even though its result is not yet queryable.
        self.assertEqual(self.actual_numbers(session), [1, 2])
        self.guide.restart()
        self.assertEqual(self.gap(session, 2)['starts'], [])
        self.assertEqual(self.call('receipt', 202, session_id=session, ticket='edge-4')
                         ['reason'], 'edge_gap')
        window['hidden'] = False
        visible = self.gap(session, 2)
        self.assertEqual([item['play_number'] for item in visible['starts']], [2])
        self.assertNotIn('ticket', visible['starts'][0])

    def test_candidate_ticket_pending_before_supplement_unknown_after(self):
        session, _ = self.start_call(count=3)
        self.base_gap(session)
        self.gap(session, 2)
        self.assert_pending(self.call('receipt', 202, session_id=session, ticket='edge-4'),
                            'edge_gap')
        self.assertEqual(self.call('receipt', 404, session_id=session, ticket='edge-9')
                         ['reason'], 'unknown_ticket')
        self.signal(session, 2, 'up')
        self.assertEqual(self.call('receipt', session_id=session, ticket='edge-4')
                         ['receipt']['play_number'], 3)


class GapArchiveTests(GapCase):
    def test_settled_gap_reclaimed_after_hangup_restart_and_archive(self):
        session, edition = self.start_call(count=3)
        self.base_gap(session)
        self.gap(session, 2)
        self.signal(session, 2, 'up')
        settled = self.gap(session, 2, 200)
        self.call('hangup', session_id=session, request_id='close')
        self.assertEqual(self.gap(session, 2, 200), settled)
        sealed = self.call('archive', session_id=session)['archive']
        self.assertEqual([(entry['play_number'], entry['ticket']) for entry in sealed['entries']],
                         [(1, 'opening'), (2, 'edge-2'), (3, 'edge-4')])
        self.guide.restart()
        self.assertEqual(self.gap(session, 2, 200), settled)

    def test_second_gap_after_first_settles_and_history_keeps_first(self):
        session, _ = self.start_call(count=5)
        self.signal(session, 1, 'down')
        self.signal(session, 3, 'down', http=202)
        self.gap(session, 2)
        self.signal(session, 5, 'up', http=202)
        self.signal(session, 2, 'up')
        first = self.gap(session, 2, 200)
        # First gap settled; a new gap at the next missing edge is now registrable.
        second = self.gap(session, 4)
        self.assertEqual(second['status'], 'pending')
        self.assertEqual([item['segment_number'] for item in second['starts']], [3])
        # The already-pressed key means a down supplement is an invalid signal but settles.
        self.assertEqual(self.signal(session, 4, 'down', http=409)['reason'],
                         'already_pressed')
        second_settled = self.gap(session, 4, 200)
        self.assertEqual(second_settled['starts'][0]['ticket'], 'edge-5')
        # The first gap remains re-claimable from history.
        self.assertEqual(self.gap(session, 2, 200), first)
        self.assertEqual(self.actual_numbers(session), [1, 2, 3])


class GapEvidenceTests(GapCase):
    def test_later_edges_expand_common_evidence_and_preplay(self):
        session, _ = self.start_call(count=4)
        self.signal(session, 1, 'down')
        self.signal(session, 3, 'down', http=202)
        # Only the immediate successor is known: no suffix press can be proven common yet.
        self.assertEqual(self.gap(session, 2)['starts'], [])
        self.signal(session, 4, 'up', http=202)
        one = self.gap(session, 2)
        self.assertEqual([row['play_number'] for row in one['starts']], [2])
        self.assertEqual(self.actual_numbers(session), [1, 2])
        self.signal(session, 5, 'down', http=202)
        self.signal(session, 6, 'up', http=202)
        grown = self.gap(session, 2)
        self.assertEqual([row['play_number'] for row in grown['starts']], [2, 3])
        self.assertEqual(self.actual_numbers(session), [1, 2, 3])
        # Up supplement keeps every provisional play and attributes them by play number.
        self.signal(session, 2, 'up')
        settled = self.gap(session, 2, 200)
        self.assertEqual([(row['play_number'], row['ticket']) for row in settled['starts']],
                         [(2, 'edge-2'), (3, 'edge-4')])
        self.assertEqual(self.actual_numbers(session), [1, 2, 3, 4])

    def test_settlement_keeps_only_plays_supported_by_real_direction(self):
        session, _ = self.start_call(count=4)
        self.signal(session, 1, 'down')
        self.signal(session, 3, 'down', http=202)
        self.gap(session, 2)
        # Full suffix makes two complete presses provable under the up pairing.
        self.signal(session, 4, 'up', http=202)
        self.signal(session, 5, 'down', http=202)
        self.signal(session, 6, 'up', http=202)
        self.assertEqual([row['play_number'] for row in self.gap(session, 2)['starts']], [2, 3])
        self.assertEqual(self.actual_numbers(session), [1, 2, 3])
        # Down supplement keeps the same two real presses (edge-4, edge-6); play numbers hold.
        self.assertEqual(self.signal(session, 2, 'down', http=409)['reason'],
                         'already_pressed')
        settled = self.gap(session, 2, 200)
        self.assertEqual([(row['play_number'], row['ticket']) for row in settled['starts']],
                         [(2, 'edge-4'), (3, 'edge-6')])
        self.assertEqual(self.actual_numbers(session), [1, 2, 3])
        # The up counterpart attributes the same plays to the up-derived tickets instead.
        self.assertEqual(self.call('receipt', session_id=session, ticket='edge-6')
                         ['receipt']['play_number'], 3)


class GapEndTests(GapCase):
    def test_presses_past_final_segment_settle_as_end_without_preplay(self):
        session, _ = self.start_call(count=1)
        self.signal(session, 1, 'down')
        self.signal(session, 3, 'down', http=202)
        self.signal(session, 4, 'up', http=202)
        pending = self.gap(session, 2)
        self.assertEqual(pending['starts'], [])
        end = self.signal(session, 2, 'up')
        self.assertEqual(end, {'status': 'end', 'sequence': 2, 'ticket': 'edge-2'})
        settled = self.gap(session, 2, 200)
        self.assertEqual(settled['starts'], [])
        self.assertEqual(self.call('receipt', session_id=session, ticket='edge-2'),
                         {'status': 'end', 'ticket': 'edge-2'})
        self.assertEqual(self.actual_numbers(session), [1])
