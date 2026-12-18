from datetime import datetime, timedelta, timezone
import re
from taskchampion import Replica, Status, Operations, Tag
import uuid

TASK_DIR = "/root/.task/"

def _new_replica() -> Replica:
    """Create a new Replica instance for the current thread."""
    return Replica.new_on_disk(TASK_DIR, False)


def task_list_pending(due_date_start: datetime, due_date_end: datetime | None = None):
    """Return a list of tasks. Will add more features to this eventually for the sake of DRY."""
    replica = _new_replica()
    tasks = []
    task_dict = replica.all_tasks()
    for uuid_ in task_dict.keys():
        task = replica.get_task(uuid_)
        if task.get_status () == Status.Pending:
            tasks.append(task)
    filtered_tasks = [
        task for task in tasks if task.get_due() is not None
    ]  # filter out tasks without due dates
    if due_date_start and due_date_end:
        return [
            task
            for task in filtered_tasks
            if due_date_start <= task.get_due() <= due_date_end
        ]
    elif due_date_start:
        return [
            task
            for task in filtered_tasks
            if task.get_due().year == due_date_start.year
            and task.get_due().month == due_date_start.month
            and task.get_due().day == due_date_start.day
        ]
    else:
       return tasks


def task_list_overdue():
    replica = _new_replica()
    tasks = []
    task_dict = replica.all_tasks()
    for uuid in task_dict.keys():
        task = replica.get_task(uuid)
        if task.get_status () == Status.Pending:
            tasks.append(task)
    filtered_tasks = [
        task for task in tasks if task.get_due() is not None
    ]  # filter out tasks without due dates
    present = datetime.now().astimezone()
    return [task for task in filtered_tasks if task.get_due() < present]


def task_list_completed():
    """Return all completed tasks"""
    replica = _new_replica()
    tasks = []
    task_dict = replica.all_tasks()
    for uuid in task_dict.keys():
        task = replica.get_task(uuid)
        if task.get_status () == Status.Completed:
            tasks.append(task)
    return tasks


def mark_task_completed(task_uuid: str):
    """Mark a task completed"""
    replica = _new_replica()
    our_task = replica.get_task(task_uuid)
    operations = Operations()
    our_task.set_status(Status.Completed, operations)
    replica.commit_operations(operations)


def add_task(task_description: str, task_project: str, tags: str, due_date: datetime):
    replica = _new_replica()
    tag_list = tags.split()
    operations = Operations()
    task_uuid = str(uuid.uuid4())
    task = replica.create_task(task_uuid, operations)
    task.set_description(task_description, operations)
    task.set_entry(datetime.now(timezone.utc), operations)
    task.set_due(due_date.astimezone(timezone.utc), operations)
    task.set_value("project", task_project, operations)
    task.set_status(Status.Pending, operations)
    for tag in tag_list:
        this_tag = Tag(tag)
        task.add_tag(this_tag, operations)
    replica.commit_operations(operations)


def mark_task_incomplete(task_uuid: str):
    replica = _new_replica()
    our_task = replica.get_task(task_uuid)
    operations = Operations()
    our_task.set_status(Status.Pending, operations)
    replica.commit_operations(operations)


def get_task(task_uuid: str):
    """Gets a task from taskwarrior.

    Currently only used when getting a task for modification.
    """
    replica = _new_replica()
    return replica.get_task(task_uuid)


def modify_task(
    task_description: str,
    task_project: str,
    tags: str,
    due_date: datetime,
    task_uuid: str,
):
    replica = _new_replica()
    operations = Operations()
    tag_list = tags.split()
    task_to_modify = replica.get_task(task_uuid)
    task_to_modify.set_description(task_description, operations)
    task_to_modify.set_due(due_date.astimezone(timezone.utc), operations)
    task_to_modify.set_value("project", task_project, operations)
    for tag in tag_list:
        this_tag = Tag(tag)
        task_to_modify.add_tag(this_tag, operations)
    replica.commit_operations(operations)


def _alphanumeric_key(value: str) -> list[tuple[int, int | str]]:
    """Split a string into comparable text and numeric segments for natural sorting."""
    parts = re.split(r"(\d+)", value.casefold())
    return [(0, int(part)) if part.isdigit() else (1, part) for part in parts if part]


def _due_key(due: datetime) -> datetime:
    """Normalize a due datetime to UTC for consistent chronological comparison."""
    if due.tzinfo is None:
        return due.replace(tzinfo=timezone.utc)
    return due.astimezone(timezone.utc)


def sort_tasks(tasks: list, sort_by: str | None, sort_dir: str | None = "asc") -> list:
    """Sort tasks by 'task', 'project', or 'due_date' in 'asc' or 'desc' order."""
    if sort_by not in {"task", "project", "due_date"}:
        return list(tasks)

    reverse = sort_dir == "desc"

    if sort_by == "task":
        return sorted(
            tasks,
            key=lambda t: _alphanumeric_key(t.get_description() or ""),
            reverse=reverse,
        )

    if sort_by == "project":
        with_project = [(t, proj) for t in tasks if (proj := t.get_value("project"))]
        without_project = [t for t in tasks if not t.get_value("project")]
        sorted_with = [
            t
            for t, _ in sorted(
                with_project,
                key=lambda item: _alphanumeric_key(item[1]),
                reverse=reverse,
            )
        ]
        return sorted_with + without_project

    with_due = [(t, due) for t in tasks if (due := t.get_due()) is not None]
    without_due = [t for t in tasks if t.get_due() is None]
    sorted_with = [
        t
        for t, _ in sorted(
            with_due,
            key=lambda item: _due_key(item[1]),
            reverse=reverse,
        )
    ]
    return sorted_with + without_due