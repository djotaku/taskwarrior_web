import math
import re
import uuid
from datetime import datetime, timedelta, timezone

from taskchampion import Operations, Replica, Status, Tag

TASK_DIR = "/root/.task/"
COMPLETED_PAGE_SIZE = 20

def _new_replica() -> Replica:
    """Create a new Replica instance for the current thread."""
    return Replica.new_on_disk(TASK_DIR, False)


def task_list_pending(due_date_start: datetime, due_date_end: datetime | None = None):
    """Return a list of tasks. Will add more features to this eventually for the sake of DRY."""
    replica = _new_replica()
    tasks = []
    task_dict = replica.all_tasks()
    for uuid_ in task_dict:
        task = replica.get_task(uuid_)
        if task.get_status () == Status.Pending:  # ty:ignore[unresolved-attribute]
            tasks.append(task)
    filtered_tasks = [
        task for task in tasks if task.get_due() is not None
    ]  # filter out tasks without due dates
    if due_date_start and due_date_end:
        return [
            task
            for task in filtered_tasks
            if due_date_start <= task.get_due() < due_date_end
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
    for uuid in task_dict:
        task = replica.get_task(uuid)
        if task.get_status () == Status.Pending:
            tasks.append(task)
    filtered_tasks = [
        task for task in tasks if task.get_due() is not None
    ]  # filter out tasks without due dates
    present = datetime.now().astimezone()
    return [task for task in filtered_tasks if task.get_due() < present]


def _parse_task_data_due(raw_due: str | None) -> datetime | None:
    """Parse a TaskData 'due' property value into a UTC datetime."""
    if not raw_due:
        return None
    try:
        return datetime.fromtimestamp(int(raw_due), tz=timezone.utc)
    except ValueError:
        try:
            parsed = datetime.fromisoformat(raw_due.replace("Z", "+00:00"))
        except ValueError:
            return None
        return _due_key(parsed)


def task_list_completed(
    page: int = 1,
    page_size: int = COMPLETED_PAGE_SIZE,
    sort_by: str | None = None,
    sort_dir: str | None = "asc",
) -> tuple[list, int, int]:
    """Return a single page of completed tasks, total count, and clamped page."""
    replica = _new_replica()
    completed_entries = []
    for task_uuid in replica.all_task_uuids():
        task_data = replica.get_task_data(task_uuid)
        if task_data is not None and task_data.get("status") == "completed":
            completed_entries.append((task_uuid, task_data))

    total_count = len(completed_entries)
    if total_count == 0:
        return [], 0, 1

    sorted_entries = _sort_entries(
        completed_entries,
        sort_by,
        sort_dir,
        get_description=lambda entry: entry[1].get("description"),
        get_project=lambda entry: entry[1].get("project"),
        get_due=lambda entry: _parse_task_data_due(entry[1].get("due")),
    )

    effective_page_size = max(1, page_size)
    total_pages = math.ceil(total_count / effective_page_size)
    clamped_page = max(1, min(page, total_pages))
    start = (clamped_page - 1) * effective_page_size
    end = start + effective_page_size

    tasks = []
    for task_uuid, _ in sorted_entries[start:end]:
        loaded_task = replica.get_task(task_uuid)
        if loaded_task is not None:
            tasks.append(loaded_task)
    return tasks, total_count, clamped_page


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


def _sort_entries(
    entries: list,
    sort_by: str | None,
    sort_dir: str | None,
    get_description,
    get_project,
    get_due,
) -> list:
    """Sort task-like entries by 'task', 'project', or 'due_date' in 'asc' or 'desc' order."""
    if sort_by not in {"task", "project", "due_date"}:
        return list(entries)

    reverse = sort_dir == "desc"

    if sort_by == "task":
        return sorted(
            entries,
            key=lambda item: _alphanumeric_key(get_description(item) or ""),
            reverse=reverse,
        )

    if sort_by == "project":
        with_project = [(item, proj) for item in entries if (proj := get_project(item))]
        without_project = [item for item in entries if not get_project(item)]
        sorted_with = [
            item
            for item, _ in sorted(
                with_project,
                key=lambda pair: _alphanumeric_key(pair[1]),
                reverse=reverse,
            )
        ]
        return sorted_with + without_project

    with_due = [(item, due) for item in entries if (due := get_due(item)) is not None]
    without_due = [item for item in entries if get_due(item) is None]
    sorted_with = [
        item
        for item, _ in sorted(
            with_due,
            key=lambda pair: _due_key(pair[1]),
            reverse=reverse,
        )
    ]
    return sorted_with + without_due


def sort_tasks(tasks: list, sort_by: str | None, sort_dir: str | None = "asc") -> list:
    """Sort tasks by 'task', 'project', or 'due_date' in 'asc' or 'desc' order."""
    return _sort_entries(
        tasks,
        sort_by,
        sort_dir,
        get_description=lambda t: t.get_description(),
        get_project=lambda t: t.get_value("project"),
        get_due=lambda t: t.get_due(),
    )