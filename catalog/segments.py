from dataclasses import dataclass


@dataclass(frozen=True)
class DraftSegment:
    number: int
    text: str
    source: str


def validate_segments(items):
    if not isinstance(items, list) or not items:
        raise ValueError('empty_segments')
    segments = []
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict) or set(item) != {'text', 'source'}:
            raise ValueError('invalid_segment')
        text, source = item['text'], item['source']
        if not all(isinstance(value, str) and value.strip() for value in (text, source)):
            raise ValueError('invalid_segment')
        try:
            text.encode('utf-8')
            source.encode('utf-8')
        except UnicodeEncodeError as exc:
            raise ValueError('invalid_segment') from exc
        segments.append(DraftSegment(number, text, source))
    return tuple(segments)
