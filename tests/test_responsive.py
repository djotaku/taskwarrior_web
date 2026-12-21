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


class ResponsiveLayoutTests(unittest.TestCase):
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
            description="Check mobile cards",
            project="UI",
            tags=[_FakeTag("mobile")],
            due=datetime(2026, 12, 25, 17, 30, tzinfo=timezone.utc),
        )

    def tearDown(self):
        web_app.app.config["TESTING"] = self._orig_testing
        web_app.app.config["LOGIN_DISABLED"] = self._orig_login_disabled
        if self._orig_csrf_enabled is None:
            web_app.app.config.pop("WTF_CSRF_ENABLED", None)
        else:
            web_app.app.config["WTF_CSRF_ENABLED"] = self._orig_csrf_enabled

    def test_viewport_meta_and_stylesheet_link_on_all_pages(self):
        with patch.object(
            web_app.task, "task_list_pending", return_value=[self.sample_task]
        ):
            responses = [
                self.client.get("/"),
                self.client.get("/login"),
                self.client.get("/tasks"),
            ]

        for resp in responses:
            html = resp.get_data(as_text=True)
            self.assertEqual(resp.status_code, 200)
            self.assertIn(
                '<meta name="viewport" content="width=device-width, initial-scale=1">',
                html,
            )
            self.assertIn("/static/css/app.css", html)

    def test_static_css_contains_mobile_stacked_card_rules(self):
        resp = self.client.get("/static/css/app.css")
        css = resp.get_data(as_text=True)
        resp.close()

        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/css", resp.content_type)
        self.assertIn("@media screen and (max-width: 768px)", css)
        self.assertIn("#task_table thead", css)
        self.assertIn("display: none;", css)
        self.assertIn("content: attr(data-label);", css)
        self.assertIn("min-height: 44px;", css)
        self.assertIn("font-size: 1rem;", css)
        self.assertIn("min-width: 0;", css)
        self.assertIn(".hero .title:not(.is-spaced) + .subtitle", css)
        self.assertIn("margin-top: 0;", css)
        self.assertIn("text-align: center;", css)
        self.assertIn(".mobile-tab-selector", css)

    def test_tasks_page_renders_responsive_classes_and_data_labels(self):
        with patch.object(
            web_app.task, "task_list_pending", return_value=[self.sample_task]
        ):
            resp = self.client.get("/tasks")

        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("mobile-tab-selector is-hidden-tablet", html)
        self.assertIn('id="mobileTabSelect"', html)
        self.assertIn('hx-get="/tasks/tab"', html)
        self.assertIn("task-tabs is-hidden-mobile", html)
        for option_value in (
            "overdue",
            "due-today",
            "due-this-month",
            "all-incomplete",
            "completed",
        ):
            self.assertIn(f'value="{option_value}"', html)
        self.assertIn("task-toolbar", html)
        self.assertIn("is-hidden-tablet", html)
        self.assertIn("mobile-sort-bar", html)
        self.assertIn('data-label="Task"', html)
        self.assertIn('data-label="Project"', html)
        self.assertIn('data-label="Tags"', html)
        self.assertIn('data-label="Due Date"', html)
        self.assertIn("task-action-cell", html)
        self.assertIn("task-status-btn", html)

    def test_mobile_tab_endpoint_renders_selected_tab(self):
        with patch.object(
            web_app.task, "task_list_pending", return_value=[self.sample_task]
        ):
            r_month = self.client.get("/tasks/tab?tab=due-this-month")
            r_invalid = self.client.get("/tasks/tab?tab=invalid")

        self.assertEqual(r_month.status_code, 200)
        self.assertIn('hx-get="/due-this-month?', r_month.get_data(as_text=True))
        self.assertEqual(r_invalid.status_code, 200)
        self.assertIn('hx-get="/all-incomplete?', r_invalid.get_data(as_text=True))

        with patch.object(
            web_app.task,
            "task_list_completed",
            return_value=([self.sample_task], 1, 1),
        ):
            r_completed = self.client.get("/tasks/tab?tab=completed")

        self.assertEqual(r_completed.status_code, 200)
        self.assertIn(
            "Change Status to Incomplete", r_completed.get_data(as_text=True)
        )

    def test_new_row_renders_data_labels_and_action_cell_class(self):
        resp = self.client.get("/tasks/new-row?tab=all-incomplete&page=1")
        html = resp.get_data(as_text=True)

        self.assertEqual(resp.status_code, 200)
        self.assertIn('data-label="Task"', html)
        self.assertIn('data-label="Project"', html)
        self.assertIn('data-label="Tags"', html)
        self.assertIn('data-label="Due Date"', html)
        self.assertIn('data-label="Actions" class="task-action-cell"', html)

    def test_completed_pagination_has_responsive_class(self):
        with patch.object(
            web_app.task,
            "task_list_completed",
            return_value=([self.sample_task], 21, 1),
        ):
            resp = self.client.get("/completed?page=1")

        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("completed-pagination", html)

    def test_login_page_renders_responsive_section_and_container(self):
        resp = self.client.get("/login")
        html = resp.get_data(as_text=True)

        self.assertEqual(resp.status_code, 200)
        self.assertIn("login-section", html)
        self.assertIn("login-container", html)

    def test_mobile_sort_bar_reflects_active_sort_indicator(self):
        with patch.object(
            web_app.task, "task_list_pending", return_value=[self.sample_task]
        ):
            resp = self.client.get("/all-incomplete?sort_by=due_date&sort_dir=asc")

        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        start = html.find('class="mobile-sort-bar"')
        self.assertNotEqual(start, -1)
        end = html.find("</div>", start)
        sort_bar_html = html[start:end]
        self.assertIn("is-primary", sort_bar_html)
        self.assertIn("▲", sort_bar_html)
        self.assertIn("Due Date", sort_bar_html)


if __name__ == "__main__":
    unittest.main()
