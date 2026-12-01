import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tests.harness import GuideCase, RunningGuide
from tests.phone import Phone


SAMPLES = Path(__file__).resolve().parents[1] / 'samples'


def replay_case(check, guide, filename):
    sample = json.loads((SAMPLES / filename).read_text(encoding='utf-8'))
    code, publication = guide.request('publish', route_id=sample['route_id'], segments=sample['segments'])
    check.assertEqual((code, publication['status']), (200, 'published'))
    code, dial = guide.request('dial', route_id=sample['route_id'], line='A', first_sequence=sample['first_sequence'])
    check.assertEqual((code, dial['status']), (200, 'dialed'))
    session = dial['session_id']
    phone = Phone(guide, session)
    if sample['case_id'] == 'T4':
        tickets = ['opening', 'edge-18', 'edge-20']
        expected_events = [(200, 'accepted'), (200, 'transferred'), (200, 'accepted'), (200, 'played'),
                           (200, 'played'), (200, 'accepted'), (200, 'played')]
        sources = ['渡口稿/开场', '渡口稿/石阶', '渡口稿/木排']
    else:
        check.assertEqual(sample['case_id'], 'T6')
        tickets = ['opening', 'edge-2', 'edge-4']
        expected_events = [(200, 'accepted'), (202, 'pending'), (200, 'accepted'), (200, 'transferred'),
                           (200, 'played'), (200, 'played')]
        sources = ['夜渡稿/开场', '夜渡稿/灯火', '夜渡稿/对岸']

    observed_events = []
    for event in sample['events']:
        op, params = event['op'], event.get('params', {})
        if op == 'drop_reply':
            guide.windows.drop_reply.add((session, params['ticket']))
        elif op == 'restart':
            guide.restart()
        elif op == 'late_command':
            late = guide.late_command(session, params['ticket'])
            check.assertEqual(late['status'], 'played')
            check.assertEqual((late['receipt']['segment_number'], late['receipt']['play_number']), (2, 2))
        else:
            code, response = phone.request(op, **params)
            observed_events.append((code, response['status']))
            if code == 202:
                check.assertNotIn('receipt', response)
                check.assertEqual([start.segment_number for start in guide.actual(session)], [1, 2])
    check.assertEqual(observed_events, expected_events)
    observed_plays = [(item.ticket, item.segment_number, item.play_number, item.source)
                      for item in guide.actual(session)]
    expected_plays = list(zip(tickets, [1, 2, 3], [1, 2, 3], sources))
    check.assertEqual(observed_plays, expected_plays)
    for ticket, number in zip(tickets, [1, 2, 3]):
        code, reply = phone.request('receipt', ticket=ticket)
        check.assertEqual((code, reply['status']), (200, 'played'))
        check.assertEqual((reply['receipt']['segment_number'], reply['receipt']['play_number']), (number, number))

    code, closed = phone.request('hangup', request_id='shift-end')
    check.assertEqual((code, closed['status'], closed['through_order']), (200, 'closed', 2))
    code, sealed = phone.request('archive')
    check.assertEqual((code, sealed['status']), (200, 'archived'))
    number = sealed['archive']['archive_number']
    guide.restart()
    code, retrieved = guide.request('archive', archive_number=number)
    check.assertEqual(code, 200)
    check.assertEqual(retrieved, sealed)
    observed_entries = [(entry['ticket'], entry['segment_number'], entry['play_number'], entry['source'])
                        for entry in retrieved['archive']['entries']]
    check.assertEqual(observed_entries, expected_plays)
    check.assertEqual({entry['edition_id'] for entry in retrieved['archive']['entries']},
                      {publication['edition_id']})
    return {
        'case_id': sample['case_id'],
        'input': sample,
        'expected': {'events': expected_events, 'starts': expected_plays},
        'actual': {'events': observed_events, 'starts': observed_plays},
        'downstream_expected': expected_plays,
        'downstream_actual': observed_entries,
        'code_paths': ['calls/handover.py', 'keys/presses.py', 'playback/dispatch.py', 'archive/assembly.py'],
        'oracle': '从第 1 段开场手算两次独立按压，逐次只前进一步。重投与换线不占用实播号，封存照抄这三次实播的原稿出处。',
    }


class ScenarioTests(GuideCase):
    def test_shift_sample(self):
        replay_case(self, self.guide, 'shift.json')

    def test_recovery_sample(self):
        replay_case(self, self.guide, 'recovery.json')


def main():
    check = TestCase()
    for name in ('shift.json', 'recovery.json'):
        with TemporaryDirectory() as directory:
            guide = RunningGuide(Path(directory) / 'guide.sqlite3')
            try:
                result = replay_case(check, guide, name)
                print('POINTWISE_SCENARIO ' + json.dumps(result, ensure_ascii=False, separators=(',', ':')))
            finally:
                guide.close()


if __name__ == '__main__':
    main()
