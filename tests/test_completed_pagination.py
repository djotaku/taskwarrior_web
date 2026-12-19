import sys
import types
import unittest
from enum import Enum
from pathlib import Path
from unittest.mock import patch


taskchampion_stub = types.ModuleType("taskchampion")
taskchampion_stub.Replica = object
taskchampion_stub.Status = Enum(
    "Status", "Pending Completed Deleted Recurring Unknown"
)
taskchampion_stub.Operations = object
taskchampion_stub.Tag = object
sys.modules.setdefault("taskchampion", taskchampion_stub)

from src import task


class FakeTaskData:
    def __init__(self, status, properties=None):
        self.status = status
        self.properties = properties or {}

    def get(self, property_name):
        return self.properties.get(
            property_name,
            self.status if property_name == "status" else None,
        )


class FakeTask:
    def __init__(self, uuid):
        self.uuid = uuid


class FakeReplica:
    def __init__(self, statuses, properties=None):
        self.statuses = statuses
        self.properties = properties or {}
        self.loaded_tasks = []

    def all_task_uuids(self):
        return list(self.statuses)

    def get_task_data(self, uuid):
        return FakeTaskData(self.statuses[uuid], self.properties.get(uuid))

    def get_task(self, uuid):
        self.loaded_tasks.append(uuid)
        return FakeTask(uuid)


class CompletedTaskPaginationTests(unittest.TestCase):
    def test_returns_only_requested_page_of_completed_tasks(self):
        statuses = {
            f"task-{number}": "completed" if number < 45 else "pending"
            for number in range(50)
        }
        replica = FakeReplica(statuses)

        with patch.object(task, "_new_replica", return_value=replica):
            tasks, total_count, page = task.task_list_completed(page=2)

        self.assertEqual(total_count, 45)
        self.assertEqual(page, 2)
        self.assertEqual([item.uuid for item in tasks], [f"task-{n}" for n in range(20, 40)])
        self.assertEqual(replica.loaded_tasks, [f"task-{n}" for n in range(20, 40)])

    def test_clamps_out_of_range_page_to_last_page(self):
        statuses = {f"task-{number}": "completed" for number in range(41)}
        replica = FakeReplica(statuses)

        with patch.object(task, "_new_replica", return_value=replica):
            tasks, total_count, page = task.task_list_completed(page=999)

        self.assertEqual(total_count, 41)
        self.assertEqual(page, 3)
        self.assertEqual([item.uuid for item in tasks], ["task-40"])

    def test_empty_completed_list_returns_empty_first_page(self):
        replica = FakeReplica({"pending": "pending"})

        with patch.object(task, "_new_replica", return_value=replica):
            tasks, total_count, page = task.task_list_completed()

        self.assertEqual(tasks, [])
        self.assertEqual(total_count, 0)
        self.assertEqual(page, 1)

    def test_sorting_is_applied_before_pagination(self):
        ordered_ids = ["task-21"] + [f"task-{number}" for number in range(1, 21)]
        statuses = {uuid: "completed" for uuid in ordered_ids}
        properties = {
            uuid: {"description": f"Task {uuid.removeprefix('task-')}"}
            for uuid in ordered_ids
        }
        replica = FakeReplica(statuses, properties)

        with patch.object(task, "_new_replica", return_value=replica):
            tasks, total_count, page = task.task_list_completed(page=2, sort_by="task")

        self.assertEqual(total_count, 21)
        self.assertEqual(page, 2)
        self.assertEqual([item.uuid for item in tasks], ["task-21"])

    def test_completed_template_has_page_navigation_and_preserves_sort(self):
        template_path = (
            Path(__file__).parents[1]
            / "src"
            / "templates"
            / "partials"
            / "task_table.html"
        )
        template = template_path.read_text()

        self.assertIn('hx-get="/completed?page=1{{ sort_query }}"', template)
        self.assertIn('hx-get="/completed?page={{ page - 1 }}{{ sort_query }}"', template)
        self.assertIn('hx-get="/completed?page={{ page + 1 }}{{ sort_query }}"', template)
        self.assertIn('hx-get="/completed?page={{ total_pages }}{{ sort_query }}"', template)
        self.assertIn("Page {{ page }} of {{ total_pages }}", template)
        self.assertIn("First", template)
        self.assertIn("Previous", template)
        self.assertIn("Next", template)
        self.assertIn("Last", template)
        self.assertIn("&page={{ page }}", template)


if __name__ == "__main__":
    unittest.main()