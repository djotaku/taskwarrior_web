import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import app as web_app  # noqa: E402


class _FakeTag:
    def __init__(self, name: str, is_user: bool = True):
        self._name = name
        self._is_user = is_user

    def is_user(self) -> bool:
        return self._is_user

    def __str__(self) -> str:
        return self._name


class _FakeTask:
    def __init__(
        self,
        task_uuid: str,
        description: str,
        project: str | None = None,
        tags: list[_FakeTag] | None = None,
        due: datetime | None = None,
    ):
        self._uuid = task_uuid
        self._description = description
        self._project = project
        self._tags = list(tags or [])
        self._due = due

    def get_uuid(self) -> str:
        return self._uuid

    def get_description(self) -> str:
        return self._description

    def get_value(self, key: str) -> str | None:
        return self._project if key == "project" else None

    def get_tags(self) -> list[_FakeTag]:
        return list(self._tags)

    def get_due(self) -> datetime | None:
        return self._due


class FaviconTests(unittest.TestCase):
    def setUp(self):
        self._orig_testing = web_app.app.config.get("TESTING")
        self._orig_login_disabled = web_app.app.config.get("LOGIN_DISABLED")
        self._orig_csrf_enabled = web_app.app.config.get("WTF_CSRF_ENABLED")

        web_app.app.config["TESTING"] = True
        web_app.app.config["LOGIN_DISABLED"] = True
        web_app.app.config["WTF_CSRF_ENABLED"] = False
        self.client = web_app.app.test_client()

        self.sample_task = _FakeTask(
            "uuid-1",
            description="Check favicon links",
            project="UI",
            tags=[_FakeTag("icon")],
            due=datetime(2026, 12, 25, 17, 30, tzinfo=timezone.utc),
        )

    def tearDown(self):
        web_app.app.config["TESTING"] = self._orig_testing
        web_app.app.config["LOGIN_DISABLED"] = self._orig_login_disabled
        if self._orig_csrf_enabled is None:
            web_app.app.config.pop("WTF_CSRF_ENABLED", None)
        else:
            web_app.app.config["WTF_CSRF_ENABLED"] = self._orig_csrf_enabled

    def test_favicon_links_rendered_on_all_pages(self):
        with patch.object(
            web_app.task, "task_list_pending", return_value=[self.sample_task]
        ):
            responses = [
                self.client.get("/"),
                self.client.get("/login"),
                self.client.get("/tasks"),
            ]

        expected_links = (
            '<link rel="icon" href="/favicon.ico" sizes="any">',
            '<link rel="icon" type="image/png" sizes="32x32" href="/static/images/favicon-32x32.png">',
            '<link rel="icon" type="image/png" sizes="192x192" href="/static/images/favicon-192x192.png">',
            '<link rel="apple-touch-icon" sizes="180x180" href="/static/images/apple-touch-icon.png">',
        )
        for resp in responses:
            html = resp.get_data(as_text=True)
            self.assertEqual(resp.status_code, 200)
            for tag in expected_links:
                self.assertIn(tag, html)

    def test_favicon_ico_served_unauthenticated_without_csrf_header(self):
        web_app.app.config["LOGIN_DISABLED"] = False
        web_app.app.config["WTF_CSRF_ENABLED"] = True
        client = web_app.app.test_client()

        resp = client.get("/favicon.ico")
        try:
            data = resp.get_data()
            self.assertEqual(resp.status_code, 200)
            self.assertIn("image/vnd.microsoft.icon", resp.content_type)
            self.assertTrue(data.startswith(b"\x00\x00\x01\x00"))
            self.assertNotIn("X-CSRFToken", resp.headers)
        finally:
            resp.close()

    def test_png_favicons_served_unauthenticated(self):
        web_app.app.config["LOGIN_DISABLED"] = False
        web_app.app.config["WTF_CSRF_ENABLED"] = True
        client = web_app.app.test_client()

        for path in (
            "/static/images/favicon-32x32.png",
            "/static/images/favicon-192x192.png",
            "/static/images/apple-touch-icon.png",
        ):
            with self.subTest(path=path):
                resp = client.get(path)
                try:
                    data = resp.get_data()
                    self.assertEqual(resp.status_code, 200)
                    self.assertIn("image/png", resp.content_type)
                    self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
                finally:
                    resp.close()


if __name__ == "__main__":
    unittest.main()
