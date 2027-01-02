import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from events import followed_events, group_events
from rules import fingerprint


class EventsTest(unittest.TestCase):
    def test_window_and_complete_timeline(self):
        def row(hour, asset, selected):
            return SimpleNamespace(id=str(hour), assets=[asset], title="ETF", summary="", score=3,
                                   published=datetime(2026, 1, 1) + timedelta(hours=hour),
                                   selected=selected)

        groups = group_events([row(0, "BTC", False), row(1, "ETH", True),
                               row(72, "BTC", True), row(145, "BTC", True)], 72)
        self.assertEqual([e["ids"] for e in groups], [["145"], ["0", "72"], ["1"]])

    def test_follow_survives_an_earlier_story_and_window_merge(self):
        merged = {"name": "BTC", "ids": ["early", "original", "bridge", "later"]}
        anchors = [fingerprint(key, "BTC") for key in ("original", "later")]
        wrong_topic = fingerprint("original", "BTC · ETF")
        self.assertEqual(list(followed_events([merged], [*anchors, wrong_topic])),
                         [(anchor, merged) for anchor in anchors])
