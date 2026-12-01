def manuscript(version='old', count=4):
    lines = ('清晨从老渡口出船。', '船工沿石阶挑担。', '木排停在芦苇边。', '末班渡船系上缆绳。')
    return [{'text': f'{version}：{text}', 'source': f'{version}/采访-{number}'}
            for number, text in enumerate(lines[:count], 1)]


class Phone:
    def __init__(self, guide, session_id):
        self.guide = guide
        self.session_id = session_id

    def request(self, operation, **payload):
        return self.guide.request(operation, session_id=self.session_id, **payload)

    def edge(self, line, sequence, direction, key='next'):
        return self.request('edge', line=line, sequence=sequence, key=key, direction=direction)

    def press(self, line, first_sequence):
        down = self.edge(line, first_sequence, 'down')
        if down != (200, {'status': 'accepted', 'sequence': first_sequence}):
            raise AssertionError(f'Unexpected first edge: {down!r}')
        return self.edge(line, first_sequence + 1, 'up')
