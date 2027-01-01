import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from events import group_events


class EventsTest(unittest.TestCase):
    def test_window_and_complete_timeline(self):
        def row(hour, asset, selected):
            return SimpleNamespace(id=str(hour), assets=[asset], title="ETF", summary="", score=3,
                                   published=datetime(2026, 1, 1) + timedelta(hours=hour),
                                   selected=selected)

        groups = group_events([row(0, "BTC", False), row(1, "ETH", True),
                               row(72, "BTC", True), row(145, "BTC", True)], 72)
        self.assertEqual([e["ids"] for e in groups], [["145"], ["0", "72"], ["1"]])
