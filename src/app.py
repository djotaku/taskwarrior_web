from datetime import datetime, timezone
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import (
    Flask,
    abort,
    make_response,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from flask_login import LoginManager, UserMixin, login_required, login_user
from flask_moment import Moment
from flask_wtf import FlaskForm
from flask_wtf.csrf import CSRFError, CSRFProtect, generate_csrf
import jinja_partials
from werkzeug.security import check_password_hash
from wtforms import BooleanField, PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired

from date_ranges import month_bounds
import task

DEFAULT_TIMEZONE = "America/New_York"
VALID_TABS = {"overdue", "due-today", "due-this-month", "all-incomplete", "completed"}
DATE_FILTERED_TABS = {"overdue", "due-today", "due-this-month"}


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired()])
    password = PasswordField("Password", validators=[DataRequired()])
    remember_me = BooleanField("Keep Me Logged In")
    submit = SubmitField("Login")


class User(UserMixin):
    id: str | None = None


app = Flask(__name__)
app.config.from_file("secrets_config", load=json.load)
app.config.setdefault("WTF_CSRF_TIME_LIMIT", None)
csrf = CSRFProtect(app)
moment = Moment(app)
jinja_partials.register_extensions(app)
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.init_app(app)


@app.after_request
def attach_csrf_header(response):
    """Send a current CSRF token header on non-static responses so HTMX tabs stay in sync."""
    if (
        request.endpoint not in {"static", "favicon"}
        and app.config.get("WTF_CSRF_ENABLED", True)
    ):
        response.headers.setdefault("X-CSRFToken", generate_csrf())
    return response


@app.errorhandler(CSRFError)
def handle_csrf_error(error: CSRFError):
    response = make_response(error.description or "Invalid CSRF token.", 400)
    if request.headers.get("HX-Request") == "true":
        response.headers["X-CSRF-Error"] = "true"
        response.headers["X-CSRFToken"] = generate_csrf()
    return response


@login_manager.unauthorized_handler
def handle_unauthorized():
    login_url = url_for("login", next=url_for("tasks"))
    if request.headers.get("HX-Request") == "true":
        response = make_response("", 200)
        response.headers["HX-Redirect"] = login_url
        return response
    return redirect(url_for("login", next=request.full_path))


@login_manager.user_loader
def load_user(user_id):
    with open("secrets_config", "r") as file:
        secrets = json.load(file)
    if user_id not in secrets["user"]:
        print("Username not found!")
    user = User()
    user.id = user_id
    return user


def verify_password(user: str, password: str):
    with open("secrets_config", "r") as file:
        secrets = json.load(file)
        return check_password_hash(secrets["user"][user]["password"], password)


def _get_request_timezone() -> ZoneInfo:
    """Resolve the client's IANA timezone from request headers/params with fallback."""
    raw_tz = request.headers.get("X-Timezone") or request.values.get("tz")
    if raw_tz:
        try:
            return ZoneInfo(raw_tz)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return ZoneInfo(DEFAULT_TIMEZONE)


def _format_due_for_input(due: datetime | None, tz: ZoneInfo) -> str:
    """Format a UTC (or naive UTC) datetime as YYYY-MM-DDTHH:MM in the given timezone."""
    if due is None:
        return ""
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    return due.astimezone(tz).strftime("%Y-%m-%dT%H:%M")


def _parse_due_input(raw_value: str | None, tz: ZoneInfo) -> datetime | None:
    """Parse a datetime-local string in the given timezone into a UTC datetime."""
    if raw_value is None:
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        return None
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError("Invalid due date.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(timezone.utc)


def _format_user_tags(task_obj) -> str:
    """Join a task's user-defined tags with single spaces."""
    return " ".join(str(t) for t in (task_obj.get_tags() or []) if t.is_user())


def _get_sort_params() -> tuple[str | None, str | None]:
    """Parse and validate sorting parameters from request query or form values."""
    raw_sort_by = request.values.get("sort_by")
    sort_by = raw_sort_by if raw_sort_by in {"task", "project", "due_date"} else None
    raw_sort_dir = request.values.get("sort_dir")
    sort_dir = (
        (raw_sort_dir if raw_sort_dir in {"asc", "desc"} else "asc")
        if sort_by is not None
        else None
    )
    return sort_by, sort_dir


def _parse_page_param() -> int:
    """Parse the requested page number from request query or form values."""
    try:
        page = int(request.values.get("page", 1))
    except (TypeError, ValueError):
        return 1
    return max(1, page)


def _get_tab_param(default: str = "all-incomplete") -> str:
    """Parse and validate the active tab name from request query or form values."""
    raw_tab = request.values.get("tab")
    return raw_tab if raw_tab in VALID_TABS else default


def _get_tab_tasks(tab: str, tz: ZoneInfo) -> list:
    """Fetch tasks belonging to one of the pending tabs."""
    if tab == "overdue":
        return task.task_list_overdue()
    if tab == "due-today":
        return task.task_list_pending(datetime.now(tz))
    if tab == "due-this-month":
        month_start, next_month_start = month_bounds(datetime.now(tz))
        return task.task_list_pending(month_start, next_month_start)
    return task.task_list_pending(None)


def _render_tab_table(
    tab: str,
    notice: str | None = None,
    tasks_list: list | None = None,
) -> str:
    """Render the task table partial for the given tab with sorting/pagination."""
    sort_by, sort_dir = _get_sort_params()
    if tab == "completed":
        page = _parse_page_param()
        page_size = task.COMPLETED_PAGE_SIZE
        completed_tasks, total_count, current_page = task.task_list_completed(
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
        total_pages = max(1, math.ceil(total_count / page_size))
        return render_template(
            "partials/task_table.html",
            tasks=completed_tasks,
            tab="completed",
            sort_by=sort_by,
            sort_dir=sort_dir,
            page=current_page,
            total_pages=total_pages,
            total_count=total_count,
            notice=notice,
        )

    pending_tasks = (
        tasks_list
        if tasks_list is not None
        else _get_tab_tasks(tab, _get_request_timezone())
    )
    sorted_tasks = task.sort_tasks(pending_tasks, sort_by, sort_dir)
    return render_template(
        "partials/task_table.html",
        tasks=sorted_tasks,
        tab=tab,
        sort_by=sort_by,
        sort_dir=sort_dir,
        notice=notice,
    )


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(
        Path(app.root_path) / "static",
        "favicon.ico",
        mimetype="image/vnd.microsoft.icon",
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    if form.validate_on_submit():
        user = load_user(form.username.data)
        if verify_password(user.get_id(), form.password.data):
            session.permanent = bool(form.remember_me.data)
            login_user(user, form.remember_me.data)
            next_ = request.args.get("next")
            if next_ is None or not next_.startswith("/"):
                next_ = url_for("index")
            return redirect(next_)
    return render_template("login.html", form=form)


@app.route("/tasks", methods=["GET"])
@login_required
def tasks():
    starting_tasks = task.task_list_pending(None)
    return render_template(
        "tasks.html",
        tasks=starting_tasks,
        tab="all-incomplete",
        sort_by=None,
        sort_dir=None,
    )


@app.route("/tasks/tab", methods=["GET"])
@login_required
def tasks_by_tab():
    """Render the task table partial for the tab selected in the mobile dropdown."""
    return _render_tab_table(_get_tab_param())


@app.route("/tasks/<task_uuid>/cell/<field>", methods=["GET"])
@login_required
def task_cell(task_uuid: str, field: str):
    if field not in task.EDITABLE_FIELDS:
        abort(400)
    this_task = task.get_task(task_uuid)
    if this_task is None:
        abort(404)
    sort_by, sort_dir = _get_sort_params()
    return render_template(
        "partials/task_cell.html",
        task=this_task,
        field=field,
        tab=_get_tab_param(),
        page=_parse_page_param(),
        sort_by=sort_by,
        sort_dir=sort_dir,
    )


@app.route("/tasks/<task_uuid>/edit/<field>", methods=["GET"])
@login_required
def task_cell_edit_form(task_uuid: str, field: str):
    if field not in task.EDITABLE_FIELDS:
        abort(400)
    this_task = task.get_task(task_uuid)
    if this_task is None:
        abort(404)
    if field == "task":
        value = this_task.get_description() or ""
    elif field == "project":
        value = this_task.get_value("project") or ""
    elif field == "tags":
        value = _format_user_tags(this_task)
    else:
        value = _format_due_for_input(this_task.get_due(), _get_request_timezone())
    sort_by, sort_dir = _get_sort_params()
    return render_template(
        "partials/task_cell_edit.html",
        task=this_task,
        field=field,
        value=value,
        error=None,
        tab=_get_tab_param(),
        page=_parse_page_param(),
        sort_by=sort_by,
        sort_dir=sort_dir,
    )


@app.route("/tasks/<task_uuid>/edit/<field>", methods=["POST"])
@login_required
def task_cell_edit_save(task_uuid: str, field: str):
    if field not in task.EDITABLE_FIELDS:
        abort(400)
    tab = _get_tab_param()
    page = _parse_page_param()
    sort_by, sort_dir = _get_sort_params()
    tz = _get_request_timezone()
    raw_value = request.form.get("value", "")

    try:
        parsed_value: str | datetime | None = (
            _parse_due_input(raw_value, tz) if field == "due_date" else raw_value
        )
        updated_task = task.update_task_field(task_uuid, field, parsed_value)
    except LookupError:
        abort(404)
    except ValueError as exc:
        this_task = task.get_task(task_uuid)
        if this_task is None:
            abort(404)
        return render_template(
            "partials/task_cell_edit.html",
            task=this_task,
            field=field,
            value=raw_value,
            error=str(exc),
            tab=tab,
            page=page,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )

    if (field == "due_date" and tab in DATE_FILTERED_TABS) or (sort_by == field):
        response = make_response(_render_tab_table(tab))
        response.headers["HX-Retarget"] = "#task_table_container"
        response.headers["HX-Reswap"] = "innerHTML"
        return response

    return render_template(
        "partials/task_cell.html",
        task=updated_task,
        field=field,
        tab=tab,
        page=page,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )


@app.route("/tasks/new-row", methods=["GET"])
@login_required
def new_task_row():
    sort_by, sort_dir = _get_sort_params()
    return render_template(
        "partials/new_task_row.html",
        values={"task": "", "project": "", "tags": "", "due_date": ""},
        error=None,
        tab=_get_tab_param(),
        page=_parse_page_param(),
        sort_by=sort_by,
        sort_dir=sort_dir,
    )


@app.route("/tasks/create", methods=["POST"])
@login_required
def create_task():
    tab = _get_tab_param()
    page = _parse_page_param()
    sort_by, sort_dir = _get_sort_params()
    tz = _get_request_timezone()
    values = {
        "task": request.form.get("task", ""),
        "project": request.form.get("project", ""),
        "tags": request.form.get("tags", ""),
        "due_date": request.form.get("due_date", ""),
    }

    try:
        due_date = _parse_due_input(values["due_date"], tz)
        new_uuid = task.add_task(
            task_description=values["task"],
            task_project=values["project"],
            tags=values["tags"],
            due_date=due_date,
        )
    except ValueError as exc:
        response = make_response(
            render_template(
                "partials/new_task_row.html",
                values=values,
                error=str(exc),
                tab=tab,
                page=page,
                sort_by=sort_by,
                sort_dir=sort_dir,
            )
        )
        response.headers["HX-Retarget"] = "#new-task-row"
        response.headers["HX-Reswap"] = "outerHTML"
        return response

    notice: str | None = None
    tasks_list: list | None = None
    if tab == "completed":
        notice = "Task added. Switch to All Incomplete Tasks to view it."
    elif tab in DATE_FILTERED_TABS:
        tasks_list = _get_tab_tasks(tab, tz)
        if not any(t.get_uuid() == new_uuid for t in tasks_list):
            notice = "Task added. Switch to All Incomplete Tasks to view it."

    return _render_tab_table(tab, notice=notice, tasks_list=tasks_list)


@app.route("/overdue", methods=["GET", "POST"])
@login_required
def overdue():
    if task_id := request.args.get("task_id"):
        try:
            task.mark_task_completed(task_id)
        except LookupError:
            abort(404)
    return _render_tab_table("overdue")


@app.route("/due-today", methods=["GET", "POST"])
@login_required
def due_today():
    """The tasks that have a due date of today."""
    if task_id := request.args.get("task_id"):
        try:
            task.mark_task_completed(task_id)
        except LookupError:
            abort(404)
    return _render_tab_table("due-today")


@app.route("/due-this-month", methods=["GET", "POST"])
@login_required
def due_this_month():
    if task_id := request.args.get("task_id"):
        try:
            task.mark_task_completed(task_id)
        except LookupError:
            abort(404)
    return _render_tab_table("due-this-month")


@app.route("/all-incomplete", methods=["GET", "POST"])
@login_required
def all_incomplete():
    if task_id := request.args.get("task_id"):
        try:
            task.mark_task_completed(task_id)
        except LookupError:
            abort(404)
    return _render_tab_table("all-incomplete")


@app.route("/completed", methods=["GET", "POST"])
@login_required
def completed():
    if task_id := request.args.get("task_id"):
        try:
            task.mark_task_incomplete(task_id)
        except LookupError:
            abort(404)
    return _render_tab_table("completed")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, threaded=False)
