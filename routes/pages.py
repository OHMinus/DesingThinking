from __future__ import annotations

from flask import Blueprint, current_app, render_template, request

pages_bp = Blueprint("pages", __name__)


@pages_bp.route("/")
def index():
    repo = current_app.extensions["repo"]
    units = repo.list_units()
    return render_template("index.html", units=units)


@pages_bp.route("/student")
def student_workspace():
    repo = current_app.extensions["repo"]
    units = repo.list_units()
    student_id = request.args.get("student_id", "student-001").strip() or "student-001"
    student_name = request.args.get("student_name", "田中 太郎").strip() or student_id
    unit_id = request.args.get("unit_id", "").strip()
    if not unit_id and units:
        unit_id = units[0].id
    return render_template(
        "student.html",
        units=units,
        student_id=student_id,
        student_name=student_name,
        selected_unit_id=unit_id,
    )


@pages_bp.route("/teacher")
def teacher_dashboard():
    repo = current_app.extensions["repo"]
    units = repo.list_units()
    return render_template("teacher.html", units=units)
