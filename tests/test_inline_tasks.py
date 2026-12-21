import re
import sys
import unittest
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import app as web_app  # noqa: E402
import task as task_module  # noqa: E402


class _FakeStatus(Enum):
    Pending = 1
    Completed = 2


class _FakeTag:
    def __init__(self, name: str, is_user: bool | None = None):
        if not name or any(ch.isspace() for ch in name) or name.startswith(("+", "-")):
            raise ValueError("Invalid tag")
        self._name = name
        if is_user is None:
            self._is_user = name != "PENDING"
        else:
            self._is_user = is_user

    def is_user(self) -> bool:
        return self._is_user

    def __str__(self) -> str:
        return self._name


class _FakeOperations:
    def __init__(self):
        self.committed = False


class _FakeTask:
    def __init__(
        self,
        task_uuid: str,
        description: str = "",
        project: str | None = None,
        tags: list[_FakeTag] | None = None,
        due: datetime | None = None,
        status: _FakeStatus = _FakeStatus.Pending,
    ):
        self._uuid = task_uuid
        self._description = description
        self._values: dict[str, str] = {}
        if project is not None:
            self._values["project"] = project
        self._tags: list[_FakeTag] = list(tags or [_FakeTag("PENDING", is_user=False)])
        self._due = due
        self._status = status
        self._entry: datetime | None = None

    def get_uuid(self) -> str:
        return self._uuid

    def get_description(self) -> str:
        return self._description

    def get_value(self, key: str) -> str | None:
        return self._values.get(key)

    def get_tags(self) -> list[_FakeTag]:
        return list(self._tags)

    def get_due(self) -> datetime | None:
        return self._due

    def get_status(self) -> _FakeStatus:
        return self._status

    def set_description(self, value: str, _ops) -> None:
        self._description = value

    def set_entry(self, value: datetime, _ops) -> None:
        self._entry = value

    def set_due(self, value: datetime | None, _ops) -> None:
        self._due = value

    def set_value(self, key: str, value: str | None, _ops) -> None:
        if value is None:
            self._values.pop(key, None)
        else:
            self._values[key] = value

    def set_status(self, status: _FakeStatus, _ops) -> None:
        self._status = status

    def add_tag(self, tag: _FakeTag, _ops) -> None:
        if all(str(t) != str(tag) for t in self._tags):
            self._tags.append(tag)

    def remove_tag(self, tag: _FakeTag, _ops) -> None:
        self._tags = [t for t in self._tags if str(t) != str(tag)]


class _FakeReplica:
    def __init__(self, initial_tasks: dict[str, _FakeTask] | None = None):
        self.tasks: dict[str, _FakeTask] = dict(initial_tasks or {})
        self.commit_count = 0

    def create_task(self, task_uuid: str, _ops) -> _FakeTask:
        new_task = _FakeTask(task_uuid)
        self.tasks[task_uuid] = new_task
        return new_task

    def get_task(self, task_uuid: str) -> _FakeTask | None:
        return self.tasks.get(task_uuid)

    def all_tasks(self) -> dict[str, _FakeTask]:
        return dict(self.tasks)

    def commit_operations(self, ops: _FakeOperations) -> None:
        ops.committed = True
        self.commit_count += 1


class TaskBackendInlineTests(unittest.TestCase):
    def setUp(self):
        self.existing = _FakeTask(
            "uuid-1",
            description="Existing task",
            project="Work",
            tags=[
                _FakeTag("PENDING", is_user=False),
                _FakeTag("alpha"),
                _FakeTag("beta"),
            ],
            due=datetime(2026, 12, 25, 17, 30, tzinfo=timezone.utc),
        )
        self.replica = _FakeReplica({"uuid-1": self.existing})

    def _patch_task_doubles(self):
        return (
            patch.object(task_module, "_new_replica", return_value=self.replica),
            patch.object(task_module, "Operations", _FakeOperations),
            patch.object(task_module, "Tag", _FakeTag),
            patch.object(task_module, "Status", _FakeStatus),
        )

    def test_add_task_with_description_only(self):
        p1, p2, p3, p4 = self._patch_task_doubles()
        with p1, p2, p3, p4:
            new_uuid = task_module.add_task("  Buy milk  ")

        created = self.replica.tasks[new_uuid]
        self.assertEqual(created.get_description(), "Buy milk")
        self.assertIsNone(created.get_value("project"))
        self.assertIsNone(created.get_due())
        self.assertEqual([str(t) for t in created.get_tags() if t.is_user()], [])
        self.assertEqual(self.replica.commit_count, 1)

    def test_add_task_with_all_fields(self):
        due = datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc)
        p1, p2, p3, p4 = self._patch_task_doubles()
        with p1, p2, p3, p4:
            new_uuid = task_module.add_task(
                task_description="Ship release",
                task_project="App",
                tags="release urgent release",
                due_date=due,
            )

        created = self.replica.tasks[new_uuid]
        self.assertEqual(created.get_description(), "Ship release")
        self.assertEqual(created.get_value("project"), "App")
        self.assertEqual(created.get_due(), due)
        self.assertEqual(
            [str(t) for t in created.get_tags() if t.is_user()],
            ["release", "urgent"],
        )

    def test_add_task_rejects_blank_description_and_invalid_tags(self):
        p1, p2, p3, p4 = self._patch_task_doubles()
        with p1, p2, p3, p4:
            with self.assertRaises(ValueError):
                task_module.add_task("   ")
            with self.assertRaises(ValueError):
                task_module.add_task("Task", tags="+invalid")
            with self.assertRaises(ValueError):
                task_module.add_task("Task", tags="PENDING")
        self.assertEqual(self.replica.commit_count, 0)

    def test_update_task_field_updates_and_clears_fields(self):
        p1, p2, p3, p4 = self._patch_task_doubles()
        with p1, p2, p3, p4:
            task_module.update_task_field("uuid-1", "task", "  Renamed task  ")
            self.assertEqual(self.existing.get_description(), "Renamed task")

            task_module.update_task_field("uuid-1", "project", "")
            self.assertIsNone(self.existing.get_value("project"))
            task_module.update_task_field("uuid-1", "project", "Personal")
            self.assertEqual(self.existing.get_value("project"), "Personal")

            task_module.update_task_field("uuid-1", "tags", "beta gamma")
            self.assertEqual(
                [str(t) for t in self.existing.get_tags() if not t.is_user()],
                ["PENDING"],
            )
            self.assertEqual(
                sorted(str(t) for t in self.existing.get_tags() if t.is_user()),
                ["beta", "gamma"],
            )

            task_module.update_task_field("uuid-1", "tags", "")
            self.assertEqual(
                [str(t) for t in self.existing.get_tags() if not t.is_user()],
                ["PENDING"],
            )
            self.assertEqual(
                [str(t) for t in self.existing.get_tags() if t.is_user()],
                [],
            )

            task_module.update_task_field("uuid-1", "due_date", None)
            self.assertIsNone(self.existing.get_due())

            new_due = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
            task_module.update_task_field("uuid-1", "due_date", new_due)
            self.assertEqual(self.existing.get_due(), new_due)

    def test_update_task_field_validation_and_missing_task(self):
        p1, p2, p3, p4 = self._patch_task_doubles()
        with p1, p2, p3, p4:
            with self.assertRaises(ValueError):
                task_module.update_task_field("uuid-1", "task", "   ")
            with self.assertRaises(ValueError):
                task_module.update_task_field("uuid-1", "unknown", "x")
            with self.assertRaises(ValueError):
                task_module.update_task_field("uuid-1", "tags", "-bad")
            with self.assertRaises(LookupError):
                task_module.update_task_field("missing-uuid", "project", "Home")


class InlineTaskRoutesTests(unittest.TestCase):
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
            description="Write tests",
            project="Dev",
            tags=[_FakeTag("PENDING", is_user=False), _FakeTag("python")],
            due=datetime(2026, 12, 25, 17, 30, tzinfo=timezone.utc),
        )

    def tearDown(self):
        web_app.app.config["TESTING"] = self._orig_testing
        web_app.app.config["LOGIN_DISABLED"] = self._orig_login_disabled
        if self._orig_csrf_enabled is None:
            web_app.app.config.pop("WTF_CSRF_ENABLED", None)
        else:
            web_app.app.config["WTF_CSRF_ENABLED"] = self._orig_csrf_enabled

    def test_tasks_page_uses_inline_controls_and_removes_legacy_form(self):
        with patch.object(
            web_app.task, "task_list_pending", return_value=[self.sample_task]
        ):
            resp = self.client.get("/tasks")

        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("+ Add Task", html)
        self.assertNotIn('id="add_task"', html)
        self.assertNotIn(">Modify<", html)
        self.assertIn('id="incompleteTab" class="is-active"', html)

    def test_get_edit_form_for_all_fields_with_timezone_prefill(self):
        with patch.object(web_app.task, "get_task", return_value=self.sample_task):
            r_task = self.client.get("/tasks/uuid-1/edit/task?tab=all-incomplete")
            r_proj = self.client.get("/tasks/uuid-1/edit/project?tab=all-incomplete")
            r_tags = self.client.get("/tasks/uuid-1/edit/tags?tab=all-incomplete")
            r_due = self.client.get(
                "/tasks/uuid-1/edit/due_date?tab=all-incomplete",
                headers={"X-Timezone": "America/New_York"},
            )

        self.assertIn('value="Write tests"', r_task.get_data(as_text=True))
        self.assertIn('value="Dev"', r_proj.get_data(as_text=True))
        self.assertIn('value="python"', r_tags.get_data(as_text=True))
        due_html = r_due.get_data(as_text=True)
        self.assertIn('type="datetime-local"', due_html)
        self.assertIn('value="2026-12-25T12:30"', due_html)

    def test_get_cell_returns_read_mode_cell(self):
        with patch.object(web_app.task, "get_task", return_value=self.sample_task):
            resp = self.client.get("/tasks/uuid-1/cell/project?tab=all-incomplete")

        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('class="editable-cell"', html)
        self.assertIn("Dev", html)

    def test_post_edit_saves_field_and_converts_timezone(self):
        updated = _FakeTask(
            "uuid-1",
            description="Write tests",
            project="Ops",
            tags=[_FakeTag("PENDING", is_user=False), _FakeTag("python")],
            due=datetime(2026, 12, 25, 19, 45, tzinfo=timezone.utc),
        )
        with patch.object(
            web_app.task, "update_task_field", return_value=updated
        ) as mock_update:
            resp_proj = self.client.post(
                "/tasks/uuid-1/edit/project",
                data={"value": "Ops", "tab": "all-incomplete", "page": "1"},
            )
            resp_due = self.client.post(
                "/tasks/uuid-1/edit/due_date",
                data={
                    "value": "2026-12-25T14:45",
                    "tab": "all-incomplete",
                    "page": "1",
                },
                headers={"X-Timezone": "America/New_York"},
            )

        self.assertEqual(resp_proj.status_code, 200)
        self.assertNotIn("HX-Retarget", resp_proj.headers)
        self.assertIn("Ops", resp_proj.get_data(as_text=True))
        self.assertEqual(resp_due.status_code, 200)
        due_call_args = mock_update.call_args_list[1].args
        self.assertEqual(due_call_args[0], "uuid-1")
        self.assertEqual(due_call_args[1], "due_date")
        self.assertEqual(
            due_call_args[2], datetime(2026, 12, 25, 19, 45, tzinfo=timezone.utc)
        )

    def test_post_edit_retargets_table_when_sort_or_date_tab_affected(self):
        with (
            patch.object(
                web_app.task, "update_task_field", return_value=self.sample_task
            ),
            patch.object(
                web_app.task, "task_list_pending", return_value=[self.sample_task]
            ),
        ):
            r_sort = self.client.post(
                "/tasks/uuid-1/edit/project",
                data={
                    "value": "Ops",
                    "tab": "all-incomplete",
                    "page": "1",
                    "sort_by": "project",
                    "sort_dir": "asc",
                },
            )
            r_due_tab = self.client.post(
                "/tasks/uuid-1/edit/due_date",
                data={"value": "2026-12-25T14:45", "tab": "due-today", "page": "1"},
            )

        self.assertEqual(r_sort.headers.get("HX-Retarget"), "#task_table_container")
        self.assertEqual(r_sort.headers.get("HX-Reswap"), "innerHTML")
        self.assertEqual(r_due_tab.headers.get("HX-Retarget"), "#task_table_container")
        self.assertEqual(r_due_tab.headers.get("HX-Reswap"), "innerHTML")

    def test_post_edit_validation_error_returns_200_with_inline_message(self):
        with (
            patch.object(
                web_app.task,
                "update_task_field",
                side_effect=ValueError("Task description is required."),
            ),
            patch.object(web_app.task, "get_task", return_value=self.sample_task),
        ):
            resp = self.client.post(
                "/tasks/uuid-1/edit/task",
                data={"value": "   ", "tab": "all-incomplete", "page": "1"},
            )

        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("inline-edit-cell", html)
        self.assertIn("Task description is required.", html)

        with (
            patch.object(
                web_app.task,
                "update_task_field",
                side_effect=ValueError("Invalid tag: '-bad'"),
            ),
            patch.object(web_app.task, "get_task", return_value=self.sample_task),
        ):
            resp_tag = self.client.post(
                "/tasks/uuid-1/edit/tags",
                data={"value": "-bad", "tab": "all-incomplete", "page": "1"},
            )

        self.assertEqual(resp_tag.status_code, 200)
        self.assertIn("Invalid tag: &#39;-bad&#39;", resp_tag.get_data(as_text=True))

    def test_get_new_row_renders_all_inputs_and_buttons(self):
        resp = self.client.get("/tasks/new-row?tab=all-incomplete&page=1")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('id="new-task-row"', html)
        self.assertIn('name="task"', html)
        self.assertIn('name="project"', html)
        self.assertIn('name="tags"', html)
        self.assertIn('name="due_date"', html)
        self.assertIn(">Save<", html)
        self.assertIn(">Cancel<", html)

    def test_create_task_success_error_and_filter_notice(self):
        with (
            patch.object(web_app.task, "add_task", return_value="new-uuid") as mock_add,
            patch.object(
                web_app.task, "task_list_pending", return_value=[self.sample_task]
            ),
        ):
            r_ok = self.client.post(
                "/tasks/create",
                data={"task": "New task", "tab": "all-incomplete", "page": "1"},
            )
            r_today_notice = self.client.post(
                "/tasks/create",
                data={"task": "No due date", "tab": "due-today", "page": "1"},
            )

        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(mock_add.call_args_list[0].kwargs["task_description"], "New task")
        self.assertIsNone(mock_add.call_args_list[0].kwargs["due_date"])
        self.assertIn(
            "Task added. Switch to All Incomplete Tasks to view it.",
            r_today_notice.get_data(as_text=True),
        )

        with patch.object(
            web_app.task,
            "task_list_completed",
            return_value=([], 0, 1),
        ), patch.object(web_app.task, "add_task", return_value="new-uuid-2"):
            r_completed_notice = self.client.post(
                "/tasks/create",
                data={"task": "Another task", "tab": "completed", "page": "1"},
            )
        self.assertIn(
            "Task added. Switch to All Incomplete Tasks to view it.",
            r_completed_notice.get_data(as_text=True),
        )

        with patch.object(
            web_app.task,
            "add_task",
            side_effect=ValueError("Task description is required."),
        ):
            r_err = self.client.post(
                "/tasks/create",
                data={"task": "   ", "project": "Home", "tab": "all-incomplete"},
            )

        self.assertEqual(r_err.status_code, 200)
        self.assertEqual(r_err.headers.get("HX-Retarget"), "#new-task-row")
        self.assertEqual(r_err.headers.get("HX-Reswap"), "outerHTML")
        err_html = r_err.get_data(as_text=True)
        self.assertIn("Task description is required.", err_html)
        self.assertIn('value="Home"', err_html)

    def test_csrf_protection_enforced_for_htmx_posts(self):
        web_app.app.config["WTF_CSRF_ENABLED"] = True
        with patch.object(
            web_app.task, "task_list_pending", return_value=[self.sample_task]
        ):
            page_resp = self.client.get("/tasks")

        match = re.search(
            r'<meta name="csrf-token" content="([^"]+)"',
            page_resp.get_data(as_text=True),
        )
        self.assertIsNotNone(match)
        assert match is not None
        csrf_token = match.group(1)

        with patch.object(web_app.task, "add_task", return_value="new-uuid"):
            rejected = self.client.post(
                "/tasks/create",
                data={"task": "Blocked", "tab": "all-incomplete"},
            )
        self.assertEqual(rejected.status_code, 400)

        with (
            patch.object(web_app.task, "add_task", return_value="new-uuid"),
            patch.object(
                web_app.task, "task_list_pending", return_value=[self.sample_task]
            ),
        ):
            allowed = self.client.post(
                "/tasks/create",
                data={"task": "Allowed", "tab": "all-incomplete"},
                headers={"X-CSRFToken": csrf_token},
            )
        self.assertEqual(allowed.status_code, 200)

    def test_csrf_time_limit_defaults_to_none_for_long_lived_tabs(self):
        self.assertIsNone(web_app.app.config.get("WTF_CSRF_TIME_LIMIT"))

    def test_htmx_responses_refresh_csrf_header_and_stale_csrf_returns_recovery_headers(
        self,
    ):
        web_app.app.config["WTF_CSRF_ENABLED"] = True
        new_row_resp = self.client.get(
            "/tasks/new-row?tab=all-incomplete&page=1",
            headers={"HX-Request": "true"},
        )
        self.assertEqual(new_row_resp.status_code, 200)
        self.assertTrue(new_row_resp.headers.get("X-CSRFToken"))

        with patch.object(web_app.task, "add_task", return_value="new-uuid"):
            stale_create = self.client.post(
                "/tasks/create",
                data={"task": "Recovered task", "tab": "all-incomplete"},
                headers={"HX-Request": "true", "X-CSRFToken": "stale-token"},
            )
        self.assertEqual(stale_create.status_code, 400)
        self.assertEqual(stale_create.headers.get("X-CSRF-Error"), "true")
        fresh_create_token = stale_create.headers.get("X-CSRFToken")
        self.assertTrue(fresh_create_token)

        with (
            patch.object(web_app.task, "add_task", return_value="new-uuid") as mock_add,
            patch.object(
                web_app.task, "task_list_pending", return_value=[self.sample_task]
            ),
        ):
            retry_create = self.client.post(
                "/tasks/create",
                data={"task": "Recovered task", "tab": "all-incomplete"},
                headers={
                    "HX-Request": "true",
                    "X-CSRFToken": fresh_create_token,
                    "X-CSRF-Retry": "1",
                },
            )
        self.assertEqual(retry_create.status_code, 200)
        mock_add.assert_called_once()

        with patch.object(web_app.task, "mark_task_completed"):
            stale_complete = self.client.post(
                "/all-incomplete?task_id=uuid-1",
                headers={"HX-Request": "true", "X-CSRFToken": "stale-token"},
            )
        self.assertEqual(stale_complete.status_code, 400)
        self.assertEqual(stale_complete.headers.get("X-CSRF-Error"), "true")
        fresh_complete_token = stale_complete.headers.get("X-CSRFToken")
        self.assertTrue(fresh_complete_token)

        with (
            patch.object(web_app.task, "mark_task_completed") as mock_complete,
            patch.object(web_app.task, "task_list_pending", return_value=[]),
        ):
            retry_complete = self.client.post(
                "/all-incomplete?task_id=uuid-1",
                headers={
                    "HX-Request": "true",
                    "X-CSRFToken": fresh_complete_token,
                    "X-CSRF-Retry": "1",
                },
            )
        self.assertEqual(retry_complete.status_code, 200)
        mock_complete.assert_called_once_with("uuid-1")

    def test_unauthorized_htmx_request_sets_hx_redirect(self):
        web_app.app.config["LOGIN_DISABLED"] = False
        web_app.app.config["WTF_CSRF_ENABLED"] = False
        resp = self.client.post(
            "/all-incomplete?task_id=uuid-1",
            headers={"HX-Request": "true"},
        )
        self.assertEqual(resp.status_code, 200)
        hx_redirect = resp.headers.get("HX-Redirect", "")
        self.assertIn("/login", hx_redirect)

    def test_new_row_includes_hx_include_and_status_buttons_have_type_button(self):
        new_row_html = self.client.get(
            "/tasks/new-row?tab=all-incomplete&page=1"
        ).get_data(as_text=True)
        self.assertIn('hx-include="#new-task-row input"', new_row_html)

        with patch.object(
            web_app.task, "task_list_pending", return_value=[self.sample_task]
        ):
            tasks_html = self.client.get("/tasks").get_data(as_text=True)
        self.assertIn(
            '<button type="button" class="button is-blue task-status-btn"', tasks_html
        )

        with patch.object(
            web_app.task,
            "task_list_completed",
            return_value=([self.sample_task], 1, 1),
        ):
            completed_html = self.client.get("/completed?page=1").get_data(as_text=True)
        self.assertIn(
            '<button type="button" class="button is-blue task-status-btn"',
            completed_html,
        )

    def test_layout_contains_csrf_sync_and_retry_handlers(self):
        with patch.object(
            web_app.task, "task_list_pending", return_value=[self.sample_task]
        ):
            html = self.client.get("/tasks").get_data(as_text=True)
        self.assertIn("htmx:afterRequest", html)
        self.assertIn("htmx:responseError", html)
        self.assertIn("X-CSRF-Error", html)
        self.assertIn("X-CSRF-Retry", html)


if __name__ == "__main__":
    unittest.main()
