import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from collector import collect


class CollectorTest(unittest.TestCase):
    def test_quotes_continue_without_subscriptions(self):
        db = Mock()
        db.scalars.return_value = []
        engine = Mock()
        engine.begin.return_value = nullcontext(db)
        engine.connect.return_value = nullcontext(db)
        with (patch("collector.active_feeds", return_value={}),
              patch("collector.get_quotes", return_value={"BTC": 100}),
              patch("collector.save_quotes") as save_quotes):
            added, _ = collect(engine)
        self.assertEqual(added, 0)
        save_quotes.assert_called_once()
        self.assertEqual(save_quotes.call_args.args[1], {"BTC": 100})
