import asyncio
from datetime import datetime
from unittest.mock import patch
import secrets
import unittest

import sqlalchemy as sa
from fastapi.testclient import TestClient

import auth
import main
from storage import news, notification_batches


class PermissionTest(unittest.TestCase):
    def setUp(self):
        engine = sa.create_engine("sqlite://", poolclass=sa.pool.StaticPool,
                                  connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        self.engine = engine
        self.password = secrets.token_urlsafe(18)
        with engine.begin() as db:
            db.connection.driver_connection.create_collation("utf8mb4_bin",
                                                              lambda a, b: (a > b) - (a < b))
            db.exec_driver_sql("PRAGMA foreign_keys = ON")
            auth.accounts.create(db)
            auth.account_ids.create(db)
            auth.administrator.create(db)
            for name in ("admin", "reader"):
                auth.save_account(db, auth.Credentials(username=name, password=self.password))

        def database():
            with engine.connect() as db:
                yield db

        main.app.dependency_overrides[main.database] = database
        self.addCleanup(main.app.dependency_overrides.clear)
        self.addCleanup(auth.sessions.clear)
        self.addCleanup(auth.attempts.clear)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def login(self, name):
        response = self.client.post("/api/login", json={"username": name, "password": self.password})
        self.assertEqual(response.status_code, 200)
        self.assertIn("HttpOnly", response.headers["set-cookie"])

    def test_reader_and_guest_permissions(self):
        for status in (401, 403):
            for method, path in (("GET", "subscriptions"), ("POST", "subscriptions"),
                                 ("DELETE", "subscriptions?source=example"), ("POST", "refresh"),
                                 ("POST", "refresh?source=example"), ("POST", "users"),
                                 ("GET", "users"), ("DELETE", "users?username=reader")):
                with self.subTest(method=method, path=path, status=status):
                    self.assertEqual(self.client.request(method, "/api/" + path).status_code, status)
            if status == 401:
                self.assertEqual(self.client.get("/api/export").status_code, 401)
                self.login("reader")
        self.assertEqual(self.client.get("/api/status").json()["username"], "reader")
        self.client.post("/api/logout")
        self.assertEqual(self.client.get("/api/status").status_code, 401)
        self.assertFalse(auth.sessions)

    def test_admin_can_create_only_readers(self):
        self.login("admin")
        body = {"username": "newreader", "password": self.password}
        self.assertEqual(self.client.post("/api/users", json=body).status_code, 201)
        self.assertEqual(self.client.post("/api/users", json=body).status_code, 409)
        body["username"] = "admin"
        self.assertEqual(self.client.post("/api/users", json=body).status_code, 409)
        self.login("newreader")
        self.assertEqual(self.client.post("/api/refresh").status_code, 403)

    def test_notifications_keep_story_targets_and_paginate(self):
        timestamp = datetime(2027, 1, 1, 12)
        story = dict(id="a" * 64, title="重要消息", source="test", score=5)
        with self.engine.begin() as db:
            news.create(db)
            notification_batches.create(db)
            db.execute(news.insert().values(**story, published=timestamp))
            db.execute(notification_batches.insert(), [
                {"created": timestamp, "stories": [story]} for _ in range(12)
            ])
        self.assertEqual(self.client.get("/api/notifications").status_code, 401)
        path = "/api/news/" + story["id"]
        self.assertEqual(self.client.get(path).status_code, 401)
        self.login("reader")
        latest = self.client.get("/api/notifications?after=11").json()
        self.assertEqual(latest, {"items": [dict(id=12, story=story, count=1)]})
        history = self.client.get("/api/notifications").json()
        self.assertTrue(history["more"])
        self.assertEqual(history["items"][0]["stories"], [story])
        cursor = history["items"][-1]["id"]
        older = self.client.get(f"/api/notifications?before={cursor}").json()
        self.assertEqual([row["id"] for row in older["items"]], [2, 1])
        self.assertFalse(older["more"])
        self.assertEqual(self.client.get(path).json()["title"], story["title"])
        self.assertEqual(self.client.get("/api/news/" + "b" * 64).status_code, 404)

    def test_bad_password_and_expiry(self):
        body = {"username": "admin", "password": secrets.token_urlsafe(18)}
        self.assertEqual(self.client.post("/api/login", json=body).status_code, 401)
        self.assertFalse(auth.sessions)
        self.login("admin")
        with patch("auth.LIFETIME", -1):
            self.login("admin")
        self.assertEqual(self.client.get("/api/status").status_code, 401)

    def test_manual_collection(self):
        self.login("admin")
        with (patch.object(main, "wake", asyncio.Event()),
              patch.object(main, "state", dict(busy=False)),
              patch.object(main, "active_feeds", return_value={"test": "url"})):
            self.assertEqual(self.client.post("/api/refresh?source=test").status_code, 202)
            self.assertEqual(main.state["source"], "test")
            main.state["busy"] = False
            main.wake.clear()
            self.assertEqual(self.client.post("/api/refresh").status_code, 202)
            self.assertIsNone(main.state["source"])

    def test_reset_requires_existing_account(self):
        credentials = auth.Credentials(username="typo", password=self.password)
        with self.engine.begin() as db:
            with self.assertRaises(auth.HTTPException) as error:
                auth.save_account(db, credentials, replace=True)
            self.assertEqual(error.exception.status_code, 404)
            self.assertIsNone(db.scalar(sa.select(auth.accounts.c.username).where(
                auth.accounts.c.username == credentials.username)))

    def test_failed_logins_only_throttle_the_originating_client(self):
        body = {"username": "admin", "password": secrets.token_urlsafe(20)}
        with patch("auth.derive", return_value=bytes(32)):
            for _ in range(5):
                self.assertEqual(self.client.post("/api/login", json=body).status_code, 401)
        self.assertEqual(self.client.post("/api/login", json=body).status_code, 429)
        body["password"] = self.password
        self.login("reader")
        other = TestClient(main.app, client=("192.0.2.2", 5000))
        self.addCleanup(other.close)
        self.assertEqual(other.post("/api/login", json=body).status_code, 200)
        body["username"] = "other"
        self.assertEqual(other.post("/api/users", json=body).status_code, 201)

    def test_inflight_login_reserves_the_last_attempt(self):
        body = {"username": "admin", "password": secrets.token_urlsafe(20)}
        with patch("auth.derive", return_value=bytes(32)):
            for _ in range(4):
                self.assertEqual(self.client.post("/api/login", json=body).status_code, 401)

        def during_verification(password, salt):
            with patch("auth.derive", return_value=bytes(32)):
                self.assertEqual(self.client.post("/api/login", json=body).status_code, 429)
            return bytes(32)

        with patch("auth.derive", side_effect=during_verification):
            self.assertEqual(self.client.post("/api/login", json=body).status_code, 401)

    def test_client_budget_spans_distinct_usernames(self):
        with patch("auth.derive", return_value=bytes(32)):
            for i in range(31):
                body = {"username": f"missing{i}", "password": self.password}
                response = self.client.post("/api/login", json=body)
                self.assertEqual(response.status_code, 401 if i < 30 else 429)

    def test_custom_admin_survives_config_changes(self):
        with self.engine.begin() as db:
            db.execute(auth.accounts.delete().where(auth.accounts.c.username == "admin"))
            with patch.dict("os.environ", ADMIN_USERNAME="owner", ADMIN_PASSWORD=self.password):
                auth.initialize_admin(db)
            with patch.dict("os.environ", ADMIN_USERNAME="reader", ADMIN_PASSWORD=secrets.token_hex()):
                auth.initialize_admin(db)
            auth.save_account(db, auth.Credentials(username="admin", password=self.password))
        self.login("owner")
        self.assertEqual(self.client.delete("/api/users?username=owner&account_id=legacy").status_code, 403)
        self.assertTrue(self.client.get("/api/status").json()["is_admin"])
        body = {"username": "guest", "password": self.password}
        self.assertEqual(self.client.post("/api/users", json=body).status_code, 201)
        for name in ("reader", "admin"):
            self.login(name)
            self.assertFalse(self.client.get("/api/status").json()["is_admin"])
            self.assertEqual(self.client.post("/api/refresh").status_code, 403)

    def test_upgrade_preserves_old_admin(self):
        with self.engine.begin() as db, patch.dict("os.environ", ADMIN_USERNAME="reader",
                                                   ADMIN_PASSWORD=secrets.token_hex()):
            auth.initialize_admin(db)
            self.assertEqual(db.scalar(sa.select(auth.administrator.c.username)), "admin")
        self.login("admin")
        self.assertTrue(self.client.get("/api/status").json()["is_admin"])

    def test_invalid_initial_configuration(self):
        with self.engine.begin() as db:
            db.execute(auth.accounts.delete().where(auth.accounts.c.username == "admin"))
            for username, password in [("owner", ""), ("", self.password), ("reader", self.password),
                                       ("owner", self.password + "\n"), ("owner", "\r" + self.password)]:
                with patch.dict("os.environ", ADMIN_USERNAME=username, ADMIN_PASSWORD=password):
                    with self.assertRaises(auth.AdminConfigError):
                        auth.initialize_admin(db)
            self.assertIsNone(db.scalar(sa.select(auth.administrator.c.username)))

    def test_delete_reader_revokes_all_sessions_and_protects_admin(self):
        self.login("admin")
        users = self.client.get("/api/users").json()["items"]
        self.assertEqual([(u["username"], u["is_admin"]) for u in users],
                         [("admin", True), ("reader", False)])
        self.assertEqual(self.client.delete("/api/users?username=admin&account_id=legacy").status_code, 403)
        readers = [TestClient(main.app) for _ in range(2)]
        body = {"username": "reader", "password": self.password}
        for reader in readers:
            self.addCleanup(reader.close)
            self.assertEqual(reader.post("/api/login", json=body).status_code, 200)
        path = "/api/users?username=reader&account_id=" + users[1]["account_id"]
        self.assertEqual(self.client.delete(path).status_code, 200)
        self.assertEqual(self.client.delete(path).status_code, 404)
        self.assertEqual(readers[0].post("/api/login", json=body).status_code, 401)
        self.assertEqual(self.client.post("/api/users", json=body).status_code, 201)
        for reader in readers:
            self.assertEqual(reader.get("/api/status").status_code, 401)
        self.assertEqual(self.client.delete(path).status_code, 409)
        self.login("reader")
        self.assertNotEqual(self.client.get("/api/status").json()["account_id"], users[1]["account_id"])
