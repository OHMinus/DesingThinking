from __future__ import annotations

import uuid
from typing import Any

from flask import Blueprint, current_app, jsonify, request

from core.ai.runtime_config import (
    AIRuntimeConfig,
    FAILSAFE_AUDIT_MODES,
    GRADER_KNOWLEDGE_LEVELS,
    MODEL_CATALOG,
    STUDENT_KNOWLEDGE_LEVELS,
)
from core.models import TestQuestion, Unit

teacher_api_bp = Blueprint("teacher_api", __name__, url_prefix="/api/teacher")


def _parse_questions(raw_questions: list[dict[str, Any]]) -> list[TestQuestion]:
    questions: list[TestQuestion] = []
    for idx, q in enumerate(raw_questions, start=1):
        concepts = q.get("key_concepts", [])
        if isinstance(concepts, str):
            concepts = [c.strip() for c in concepts.split(",") if c.strip()]
        questions.append(
            TestQuestion(
                id=str(q.get("id") or f"q{idx}"),
                prompt=str(q.get("prompt", "")).strip(),
                rubric=str(q.get("rubric", "")).strip(),
                key_concepts=[str(c).strip() for c in concepts if str(c).strip()],
                max_score=int(q.get("max_score", 10)),
            )
        )
    return questions


@teacher_api_bp.route("/units", methods=["GET"])
def list_units():
    repo = current_app.extensions["repo"]
    units = repo.list_units()
    return jsonify({"units": [u.to_dict() for u in units]})


@teacher_api_bp.route("/units", methods=["POST"])
def create_unit():
    repo = current_app.extensions["repo"]
    payload = request.get_json(silent=True) or {}
    title = str(payload.get("title", "")).strip()
    if not title:
        return jsonify({"error": "単元タイトルは必須です"}), 400

    unit_id = str(payload.get("id") or f"unit-{uuid.uuid4().hex[:8]}").strip()
    questions = _parse_questions(payload.get("questions", []))
    unit = Unit(
        id=unit_id,
        title=title,
        theme=str(payload.get("theme", "")).strip(),
        description=str(payload.get("description", "")).strip(),
        questions=questions,
        report_prompt=str(payload.get("report_prompt", "")).strip(),
        report_rubric=str(payload.get("report_rubric", "")).strip(),
    )
    repo.save_unit(unit)
    return jsonify({"unit": unit.to_dict()}), 201


@teacher_api_bp.route("/units/<unit_id>", methods=["PUT"])
def update_unit(unit_id: str):
    repo = current_app.extensions["repo"]
    existing = repo.get_unit(unit_id)
    if not existing:
        return jsonify({"error": "単元が見つかりません"}), 404

    payload = request.get_json(silent=True) or {}
    existing.title = str(payload.get("title", existing.title)).strip()
    existing.theme = str(payload.get("theme", existing.theme)).strip()
    existing.description = str(payload.get("description", existing.description)).strip()
    if "questions" in payload:
        existing.questions = _parse_questions(payload["questions"])
    if "report_prompt" in payload:
        existing.report_prompt = str(payload["report_prompt"]).strip()
    if "report_rubric" in payload:
        existing.report_rubric = str(payload["report_rubric"]).strip()

    repo.save_unit(existing)
    return jsonify({"unit": existing.to_dict()})


@teacher_api_bp.route("/units/<unit_id>", methods=["DELETE"])
def delete_unit(unit_id: str):
    repo = current_app.extensions["repo"]
    deleted = repo.delete_unit(unit_id)
    if not deleted:
        return jsonify({"error": "単元が見つかりません"}), 404
    return jsonify({"deleted": True, "unit_id": unit_id})


@teacher_api_bp.route("/dashboard", methods=["GET"])
def dashboard():
    repo = current_app.extensions["repo"]
    unit_id = request.args.get("unit_id", "").strip() or None

    units = {u.id: u for u in repo.list_units()}
    sessions = repo.list_sessions(unit_id=unit_id)

    students_summary: list[dict[str, Any]] = []
    alerts: list[dict[str, Any]] = []

    for s in sessions:
        latest_eval = repo.get_latest_evaluation(s.student_id, s.unit_id)
        latest_report = repo.get_latest_report(s.student_id, s.unit_id)
        chunks = repo.get_knowledge_chunks(s.student_id, s.unit_id)
        chat_logs = repo.get_chat_logs(s.student_id, s.unit_id)
        unit_obj = units.get(s.unit_id)

        eval_alerts = latest_eval.discrepancy_alerts if latest_eval else []
        for al in eval_alerts:
            alerts.append(
                {
                    "student_id": s.student_id,
                    "student_name": s.student_name,
                    "unit_id": s.unit_id,
                    "unit_title": unit_obj.title if unit_obj else s.unit_id,
                    "attempt_no": latest_eval.attempt_no if latest_eval else 0,
                    **al,
                }
            )

        students_summary.append(
            {
                "student_id": s.student_id,
                "student_name": s.student_name,
                "unit_id": s.unit_id,
                "unit_title": unit_obj.title if unit_obj else s.unit_id,
                "current_phase": s.current_phase,
                "attempt_count": s.attempt_count,
                "teach_turns": len(
                    [m for m in chat_logs if m.phase == "teach" and m.role == "student"]
                ),
                "socrates_turns": len(
                    [m for m in chat_logs if m.phase == "socrates" and m.role == "student"]
                ),
                "rag_chunk_count": len(chunks),
                "confirmed_score": latest_eval.confirmed_score if latest_eval else None,
                "max_score": latest_eval.max_score if latest_eval else None,
                "missing_concepts": latest_eval.missing_concepts if latest_eval else [],
                "misconceptions": latest_eval.misconceptions if latest_eval else [],
                "discrepancy_count": len(eval_alerts),
                "report_score": (
                    latest_report.evaluation.get("total_score")
                    if latest_report
                    else None
                ),
                "report_process_score": (
                    latest_report.evaluation.get("process_score")
                    if latest_report
                    else None
                ),
                "updated_at": s.updated_at,
            }
        )

    return jsonify(
        {
            "students": students_summary,
            "discrepancy_alerts": alerts,
            "stats": {
                "total_sessions": len(students_summary),
                "evaluated_count": len(
                    [x for x in students_summary if x["confirmed_score"] is not None]
                ),
                "alert_count": len(alerts),
                "report_submitted_count": len(
                    [x for x in students_summary if x["report_score"] is not None]
                ),
            },
        }
    )


@teacher_api_bp.route("/students/<student_id>/units/<unit_id>/inspect", methods=["GET"])
def inspect_student(student_id: str, unit_id: str):
    repo = current_app.extensions["repo"]
    unit = repo.get_unit(unit_id)
    if not unit:
        return jsonify({"error": "単元が見つかりません"}), 404

    session = repo.get_or_create_session(student_id, unit_id)
    chat_logs = repo.get_chat_logs(student_id, unit_id)
    chunks = repo.get_knowledge_chunks(student_id, unit_id)
    evaluations = repo.get_evaluations(student_id, unit_id)
    latest_report = repo.get_latest_report(student_id, unit_id)

    return jsonify(
        {
            "unit": unit.to_dict(),
            "session": session.to_dict(),
            "chat_logs": [m.to_dict() for m in chat_logs],
            "knowledge_chunks": [c.to_dict(include_embedding=False) for c in chunks],
            "evaluations": [e.to_dict() for e in evaluations],
            "latest_report": latest_report.to_dict() if latest_report else None,
        }
    )


@teacher_api_bp.route("/ai-config", methods=["GET"])
def get_ai_config():
    ai_service = current_app.extensions["ai_service"]
    env_defaults = current_app.extensions["env_default_ai_config"]
    tracker = current_app.extensions["usage_tracker"]
    return jsonify(
        {
            "config": ai_service.runtime_config.to_dict(),
            "env_defaults": env_defaults.to_dict(),
            "catalog": MODEL_CATALOG,
            "student_knowledge_levels": STUDENT_KNOWLEDGE_LEVELS,
            "grader_knowledge_levels": GRADER_KNOWLEDGE_LEVELS,
            "failsafe_modes": FAILSAFE_AUDIT_MODES,
            "usage": tracker.to_dict(),
        }
    )


@teacher_api_bp.route("/ai-config", methods=["PUT"])
def update_ai_config():
    repo = current_app.extensions["repo"]
    ai_service = current_app.extensions["ai_service"]
    tracker = current_app.extensions["usage_tracker"]
    payload = request.get_json(silent=True) or {}

    new_cfg = AIRuntimeConfig.from_dict(payload, base=ai_service.runtime_config)
    repo.save_ai_config(new_cfg.to_dict())
    ai_service.update_runtime_config(new_cfg)
    current_app.extensions["ai_runtime_config"] = new_cfg

    return jsonify(
        {
            "saved": True,
            "config": new_cfg.to_dict(),
            "usage": tracker.to_dict(),
        }
    )


@teacher_api_bp.route("/ai-config/reset", methods=["POST"])
def reset_ai_config():
    repo = current_app.extensions["repo"]
    ai_service = current_app.extensions["ai_service"]
    env_defaults = current_app.extensions["env_default_ai_config"]
    tracker = current_app.extensions["usage_tracker"]

    repo.delete_ai_config()
    restored = AIRuntimeConfig.from_dict(env_defaults.to_dict())
    ai_service.update_runtime_config(restored)
    current_app.extensions["ai_runtime_config"] = restored

    return jsonify(
        {
            "reset": True,
            "config": restored.to_dict(),
            "usage": tracker.to_dict(),
        }
    )


@teacher_api_bp.route("/ai-config/usage/reset", methods=["POST"])
def reset_ai_usage():
    tracker = current_app.extensions["usage_tracker"]
    tracker.reset()
    return jsonify({"usage": tracker.to_dict()})
