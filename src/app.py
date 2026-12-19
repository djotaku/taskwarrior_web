from datetime import datetime
import math
import pytz

from flask import Flask
from flask import render_template
from flask import request
from flask import url_for
from flask import redirect
from flask_login import LoginManager, login_required, login_user, UserMixin
import jinja_partials
import task
from date_ranges import month_bounds
import json
from flask_wtf import FlaskForm
from wtforms import (
    DateTimeLocalField,
    StringField,
    SubmitField,
    HiddenField,
    PasswordField,
    BooleanField,
)
from wtforms.validators import DataRequired
from werkzeug.security import check_password_hash
from flask_moment import Moment


class TaskForm(FlaskForm):
    task = StringField("Task", validators=[DataRequired()])
    project = StringField("Project", validators=[DataRequired()])
    tags = StringField("Tags", validators=[DataRequired()])
    due_date = DateTimeLocalField("Due Date", validators=[DataRequired()])
    uuid = HiddenField()
    submit = SubmitField("Add Task")
    modify = SubmitField("Modify Task")


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired()])
    password = PasswordField("Password", validators=[DataRequired()])
    remember_me = BooleanField("Keep Me Logged In")
    submit = SubmitField("Login")


class User(UserMixin):
    pass


app = Flask(__name__)
app.config.from_file("secrets_config", load=json.load)
moment = Moment(app)
jinja_partials.register_extensions(app)
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.init_app(app)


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


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    if form.validate_on_submit():
        user = load_user(form.username.data)
        if verify_password(user.get_id(), form.password.data):
            login_user(user, form.remember_me.data)
            next_ = request.args.get("next")
            if next_ is None or not next_.startswith("/"):
                next_ = url_for("index")
            return redirect(next_)
    return render_template("login.html", form=form)


@app.route("/modify_task", methods=["POST"])
@login_required
def modify_task():
    if not request.args:
        return None
    this_task = task.get_task(request.args["task_id"])
    tag_string = ""
    if this_task.get_tags():
        tags = this_task.get_tags()
        for tag in tags:
            if tag.is_user():
                tag_string = f"{tag_string} {str(tag)}"
    filled_out_form = TaskForm(
        task=this_task.get_description(),
        project=this_task.get_value("project"),
        tags=tag_string,
        due_date=this_task.get_due(), # date didn't get pushed to form
        uuid=request.args["task_id"],
    )
    return render_template(
        "partials/add_task.html", form=filled_out_form, modify=True
    )


@app.route("/tasks", methods=["GET", "POST"])
@login_required
def tasks():
    form = TaskForm()
    if form.validate_on_submit():
        if form.submit.data:
            task.add_task(
                task_description=form.task.data,
                task_project=form.project.data,
                tags=form.tags.data,
                due_date=form.due_date.data,
            )
        else:
            task.modify_task(
                task_description=form.task.data,
                task_project=form.project.data,
                tags=form.tags.data,
                due_date=form.due_date.data,
                task_uuid=form.uuid.data,
            )
        return redirect(url_for("tasks"))

    starting_tasks = task.task_list_pending(None)
    return render_template(
        "tasks.html",
        tasks=starting_tasks,
        form=form,
        tab="all-incomplete",
        sort_by=None,
        sort_dir=None,
    )


def _get_sort_params() -> tuple[str | None, str | None]:
    """Parse and validate sorting parameters from the request query string."""
    raw_sort_by = request.args.get("sort_by")
    sort_by = raw_sort_by if raw_sort_by in {"task", "project", "due_date"} else None
    raw_sort_dir = request.args.get("sort_dir")
    sort_dir = (
        (raw_sort_dir if raw_sort_dir in {"asc", "desc"} else "asc")
        if sort_by is not None
        else None
    )
    return sort_by, sort_dir


def _parse_page_param() -> int:
    """Parse the requested page number from the query string, defaulting to 1."""
    try:
        page = int(request.args.get("page", 1))
    except (TypeError, ValueError):
        return 1
    return max(1, page)


def _render_task_table(tab: str, tasks_list: list):
    """Apply query-string sorting and render the task table partial."""
    sort_by, sort_dir = _get_sort_params()
    sorted_tasks = task.sort_tasks(tasks_list, sort_by, sort_dir)
    return render_template(
        "partials/task_table.html",
        tasks=sorted_tasks,
        tab=tab,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )


@app.route("/overdue", methods=["GET", "POST"])
@login_required
def overdue():
    if task_id := request.args.get("task_id"):
        task.mark_task_completed(task_id)
    overdue_tasks = task.task_list_overdue()
    return _render_task_table("overdue", overdue_tasks)


@app.route("/due-today", methods=["GET", "POST"])
@login_required
def due_today():
    """The tasks that have a due date of today."""
    if task_id := request.args.get("task_id"):
        task.mark_task_completed(task_id)
    today = datetime.now()
    timezone = pytz.timezone("America/New_York")
    today = timezone.localize(today)
    today_tasks = task.task_list_pending(today)
    return _render_task_table("due-today", today_tasks)


@app.route("/due-this-month", methods=["GET", "POST"])
@login_required
def due_this_month():
    if task_id := request.args.get("task_id"):
        task.mark_task_completed(task_id)
    today = datetime.now(pytz.timezone("America/New_York"))
    month_start, next_month_start = month_bounds(today)
    month_tasks = task.task_list_pending(month_start, next_month_start)
    return _render_task_table("due-this-month", month_tasks)


@app.route("/all-incomplete", methods=["GET", "POST"])
@login_required
def all_incomplete():
    if task_id := request.args.get("task_id"):
        task.mark_task_completed(task_id)
    all_incomplete_tasks = task.task_list_pending(None)
    return _render_task_table("all-incomplete", all_incomplete_tasks)


@app.route("/completed", methods=["GET", "POST"])
@login_required
def completed():
    if task_id := request.args.get("task_id"):
        task.mark_task_incomplete(task_id)
    sort_by, sort_dir = _get_sort_params()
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
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, threaded=False)
