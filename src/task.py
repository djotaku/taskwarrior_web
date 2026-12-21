import math
import re
import threading
import uuid
from datetime import datetime, timezone

from taskchampion import Operations, Replica, Status, Tag

TASK_DIR = "/root/.task/"
COMPLETED_PAGE_SIZE = 20
_REPLICA_LOCK = threading.RLock()
EDITABLE_FIELDS: frozenset[str] = frozenset({"task", "project", "tags", "due_date"})


def _new_replica() -> Replica:
    """Create a new Replica instance for the current thread."""
    return Replica.new_on_disk(TASK_DIR, False)


def _parse_user_tags(tags: str | None) -> list[Tag]:
    """Parse and validate whitespace-separated user tags, preserving order."""
    if not tags or not tags.strip():
        return []
    seen: set[str] = set()
    parsed: list[Tag] = []
    for token in tags.split():
        if token in seen:
            continue
        seen.add(token)
        try:
            tag_obj = Tag(token)
        except ValueError as exc:
            raise ValueError(f"Invalid tag: '{token}'") from exc
        if hasattr(tag_obj, "is_user") and not tag_obj.is_user():
            raise ValueError(f"Invalid tag: '{token}' is a reserved tag")
        parsed.append(tag_obj)
    return parsed


def task_list_pending(
    due_date_start: datetime | None, due_date_end: datetime | None = None
):
    """Return a list of pending tasks optionally filtered by due date range."""
    with _REPLICA_LOCK:
        replica = _new_replica()
        tasks = []
        task_dict = replica.all_tasks()
        for uuid_ in task_dict:
            loaded_task = replica.get_task(uuid_)
            if (
                loaded_task is not None
                and loaded_task.get_status() == Status.Pending
            ):
                tasks.append(loaded_task)
    if due_date_start and due_date_end:
        return [
            t
            for t in tasks
            if (due := t.get_due()) is not None and due_date_start <= due < due_date_end
        ]
    elif due_date_start:
        return [
            t
            for t in tasks
            if (due := t.get_due()) is not None
            and due.year == due_date_start.year
            and due.month == due_date_start.month
            and due.day == due_date_start.day
        ]
    else:
        return tasks


def task_list_overdue():
    with _REPLICA_LOCK:
        replica = _new_replica()
        tasks = []
        task_dict = replica.all_tasks()
        for task_uuid in task_dict:
            loaded_task = replica.get_task(task_uuid)
            if (
                loaded_task is not None
                and loaded_task.get_status() == Status.Pending
            ):
                tasks.append(loaded_task)
    present = datetime.now().astimezone()
    return [t for t in tasks if (due := t.get_due()) is not None and due < present]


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
    with _REPLICA_LOCK:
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
    """Mark a task completed."""
    with _REPLICA_LOCK:
        replica = _new_replica()
        our_task = replica.get_task(task_uuid)
        if our_task is None:
            raise LookupError(f"Task not found: {task_uuid}")
        operations = Operations()
        our_task.set_status(Status.Completed, operations)
        replica.commit_operations(operations)


def add_task(
    task_description: str,
    task_project: str | None = None,
    tags: str | None = None,
    due_date: datetime | None = None,
) -> str:
    """Create a new pending task with a required description and optional metadata."""
    cleaned_description = task_description.strip()
    if not cleaned_description:
        raise ValueError("Task description is required.")
    parsed_tags = _parse_user_tags(tags)
    cleaned_project = (task_project or "").strip()

    with _REPLICA_LOCK:
        replica = _new_replica()
        operations = Operations()
        task_uuid = str(uuid.uuid4())
        new_task = replica.create_task(task_uuid, operations)
        new_task.set_description(cleaned_description, operations)
        new_task.set_entry(datetime.now(timezone.utc), operations)
        if due_date is not None:
            new_task.set_due(due_date.astimezone(timezone.utc), operations)
        if cleaned_project:
            new_task.set_value("project", cleaned_project, operations)
        new_task.set_status(Status.Pending, operations)
        for this_tag in parsed_tags:
            new_task.add_tag(this_tag, operations)
        replica.commit_operations(operations)
        return task_uuid


def mark_task_incomplete(task_uuid: str):
    """Mark a completed task pending again."""
    with _REPLICA_LOCK:
        replica = _new_replica()
        our_task = replica.get_task(task_uuid)
        if our_task is None:
            raise LookupError(f"Task not found: {task_uuid}")
        operations = Operations()
        our_task.set_status(Status.Pending, operations)
        replica.commit_operations(operations)


def get_task(task_uuid: str):
    """Get a single task by UUID."""
    with _REPLICA_LOCK:
        replica = _new_replica()
        return replica.get_task(task_uuid)


def update_task_field(
    task_uuid: str, field: str, value: str | datetime | None
):
    """Update a single editable field on an existing task and return the updated task."""
    if field not in EDITABLE_FIELDS:
        raise ValueError(f"Unsupported field: {field}")

    cleaned_description = ""
    cleaned_project = ""
    parsed_tags: list[Tag] = []

    if field == "task":
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Task description is required.")
        cleaned_description = value.strip()
    elif field == "project":
        cleaned_project = value.strip() if isinstance(value, str) else ""
    elif field == "tags":
        parsed_tags = _parse_user_tags(value if isinstance(value, str) else None)
    elif field == "due_date":
        if value is not None and not isinstance(value, datetime):
            raise ValueError("Due date must be a datetime or None.")

    with _REPLICA_LOCK:
        replica = _new_replica()
        task_to_modify = replica.get_task(task_uuid)
        if task_to_modify is None:
            raise LookupError(f"Task not found: {task_uuid}")
        operations = Operations()
        if field == "task":
            task_to_modify.set_description(cleaned_description, operations)
        elif field == "project":
            task_to_modify.set_value("project", cleaned_project or None, operations)
        elif field == "tags":
            existing_user_tags = {
                str(t): t for t in (task_to_modify.get_tags() or []) if t.is_user()
            }
            desired_user_tags = {str(t): t for t in parsed_tags}
            for tag_name, tag_obj in existing_user_tags.items():
                if tag_name not in desired_user_tags:
                    task_to_modify.remove_tag(tag_obj, operations)
            for tag_name, tag_obj in desired_user_tags.items():
                if tag_name not in existing_user_tags:
                    task_to_modify.add_tag(tag_obj, operations)
        elif field == "due_date":
            assert value is None or isinstance(value, datetime)
            task_to_modify.set_due(
                value.astimezone(timezone.utc) if value is not None else None,
                operations,
            )
        replica.commit_operations(operations)
        return replica.get_task(task_uuid)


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