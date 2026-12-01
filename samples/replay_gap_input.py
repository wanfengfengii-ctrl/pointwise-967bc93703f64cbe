import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from playback.simulator import PlaybackHooks
from tests.harness import RunningGuide


def need(response, statuses):
    code, body = response
    if code not in statuses:
        raise AssertionError((statuses, code, body))
    return body


def starts_view(starts):
    return [(row["play_number"], row["source"], row.get("ticket")) for row in starts]


def lose_next_start(guide, session):
    window = {"dropped": False, "hidden": True}

    def send_result(command):
        if command.session_id == session and not window["dropped"]:
            window["dropped"] = True
            return False
        return True

    def can_observe(session_id, ticket):
        return (session_id != session or ticket == "opening"
                or not (window["dropped"] and window["hidden"]))

    guide.windows.hooks = PlaybackHooks(send_result=send_result, can_observe=can_observe)
    guide.server.playback_hooks = guide.windows.hooks
    return window


def replay(guide, supplement, feature):
    texts = ("渡船清早开。", "码头边有人等船。", "对岸亮着灯。")
    segments = [{"text": text, "source": source} for source, text in zip("ABC", texts)]
    edition = need(guide.request("publish", route_id="ferry-gap", segments=segments), (200,))["edition_id"]
    session = need(guide.request("dial", route_id="ferry-gap", line="desk-a"), (200,))["session_id"]

    def request(operation, **payload):
        return guide.request(operation, session_id=session, **payload)

    def edge(sequence, direction):
        return request("edge", line="desk-a", key="next", sequence=sequence, direction=direction)

    def actual():
        return [(row.play_number, row.source) for row in guide.actual(session)]

    opening = [(1, "A", "opening")]
    need(edge(1, "down"), (200,))
    need(edge(3, "down"), (202,))
    need(edge(4, "up"), (202,))
    assert actual() == [(1, "A")]
    need(request("receipt", ticket="edge-4"), (202,))

    if feature:
        window = lose_next_start(guide, session)
        pending = need(request("gap", sequence=2), (202,))
        assert pending["sequence"] == 2 and pending["starts"] == [] and window["dropped"]
        assert actual() == [(1, "A"), (2, "B")]
        guide.restart()
        need(request("gap", sequence=2), (202,))
        need(request("gap", sequence=5), (409,))
        need(request("receipt", ticket="edge-4"), (202,))
        need(request("hangup", request_id="close"), (202,))
        need(request("handover", old_line="desk-a", new_line="desk-b", cutoff=4), (409,))
        window["hidden"] = False
        pending = need(request("gap", sequence=2), (202,))
        assert starts_view(pending["starts"]) == [(2, "B", None)]
        assert pending["starts"][0]["edition_id"] == edition

    before = actual()
    statuses = (200, 202) if feature else (200,)
    need(edge(2, supplement), (409,) if supplement == "down" else statuses)
    first_ticket = "edge-2" if supplement == "up" else "edge-4"
    expected = opening + [(2, "B", first_ticket)]
    if supplement == "up":
        expected.append((3, "C", "edge-4"))
    if feature:
        settled = need(request("gap", sequence=2), (200,))
        assert starts_view(settled["starts"]) == [(2, "B", first_ticket)]
        need(edge(2, "down" if supplement == "up" else "up"), (409,))
    for number, source, ticket in expected:
        receipt = need(request("receipt", ticket=ticket), (200,))["receipt"]
        assert (receipt["play_number"], receipt["source"], receipt["edition_id"]) == (number, source, edition)
    played = actual()
    expected_plays = [(number, source) for number, source, _ in expected]
    assert played == expected_plays, (expected_plays, played)
    need(request("hangup", request_id="close"), (200,))
    sealed = need(request("archive"), (200,))["archive"]
    assert starts_view(sealed["entries"]) == expected
    guide.restart()
    if feature:
        assert need(request("gap", sequence=2), (200,)) == settled
    assert need(guide.request("archive", archive_number=sealed["archive_number"]), (200,))["archive"] == sealed
    return {"supplement": supplement, "before_supplement": before, "actual": played,
            "archive": sealed["entries"]}


def main():
    parser = argparse.ArgumentParser(description="Replay both versions of the missing signal")
    parser.add_argument("--gap", action="store_true", help="Opt in to the new gap workflow")
    args = parser.parse_args()
    for direction in ("up", "down"):
        with TemporaryDirectory() as directory:
            guide = RunningGuide(Path(directory) / "guide.sqlite3")
            try:
                print(json.dumps(replay(guide, direction, args.gap), ensure_ascii=False))
            finally:
                guide.close()


if __name__ == "__main__":
    main()
