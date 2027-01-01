import asyncio
import socket
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from subscriptions import active_feeds, fetch_public_feed, public_address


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


    def test_deadline_does_not_wait_for_dns_thread(self):
        release = Event()
        done = Event()

        def resolve(url):
            release.wait(2)
            done.set()
            return "93.184.215.14"

        try:
            with (patch("subscriptions.FETCH_DEADLINE", 0.02),
                  patch("subscriptions.public_address", side_effect=resolve),
                  patch("subscriptions.httpx.AsyncClient") as client):
                with self.assertRaises(TimeoutError):
                    asyncio.run(fetch_public_feed("https://example.org/feed", {}))
                self.assertFalse(done.is_set())
                client.assert_not_called()
        finally:
            release.set()
