import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from collector import collect
from storage import notification_batches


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

    def test_only_new_important_stories_trigger_an_alert(self):
        db = Mock()
        db.scalars.return_value = ["old"]
        engine = Mock()
        engine.begin.return_value = nullcontext(db)
        engine.connect.return_value = nullcontext(db)
        rows = {name: dict(id=name, title=name, score=score, published=1, source="test")
                for name, score in [("old", 5), ("ordinary", 3), ("major", 4), ("critical", 5)]}
        with (patch("collector.active_feeds", return_value={"test": "url"}),
              patch("collector.fetch_subscription", return_value=(rows, 1)),
              patch("collector.get_quotes", return_value={}),
              patch("collector.save_quotes")):
            collect(engine)
            db.scalars.return_value = list(rows)
            collect(engine)
        batches = [call.args[0].compile().params["stories"] for call in db.execute.call_args_list
                   if call.args[0].table.name == notification_batches.name]
        self.assertEqual(batches, [[
            dict(id="critical", title="critical", source="test", score=5),
            dict(id="major", title="major", source="test", score=4),
        ]])
