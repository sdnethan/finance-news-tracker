import socket
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from subscriptions import active_feeds, public_address


class SubscriptionTest(unittest.TestCase):
    def test_overrides_keep_other_defaults(self):
        rows = [SimpleNamespace(source="内置", url=None),
                SimpleNamespace(source="新增", url="https://example.org/feed")]
        db = SimpleNamespace(execute=lambda statement: rows)
        with patch("subscriptions.config", {"feeds": {"内置": "https://example.org/default",
                                                      "保留": "https://example.org/keep"}}):
            self.assertEqual(active_feeds(db), {"保留": "https://example.org/keep",
                                               "新增": "https://example.org/feed"})

    def test_public_address_checks_resolved_ip(self):
        url = httpx.URL("https://example.org/feed")
        record = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", 443))
        with patch("subscriptions.socket.getaddrinfo", return_value=[record]):
            self.assertEqual(public_address(url), record[4][0])
        with self.assertRaises(ValueError):
            public_address(httpx.URL("http://127.0.0.1/feed"))
