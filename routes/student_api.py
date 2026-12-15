from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

student_api_bp = Blueprint("student_api", __name__, url_prefix="/api/student")


@student_api_bp.route("/session", methods=["POST"])
def get_or_init_session():
    repo = current_app.extensions["repo"]
    payload = request.get_json(silent=True) or {}
    student_id = str(payload.get("student_id", "")).strip()
    unit_id = str(payload.get("unit_id", "")).strip()
    student_name = str(payload.get("student_name", "")).strip()

    if not student_id or not unit_id:
        return jsonify({"error": "student_id と unit_id が必要です"}), 400

    unit = repo.get_unit(unit_id)
    if not unit:
        return jsonify({"error": f"Unit not found: {unit_id}"}), 404

    session = repo.get_or_create_session(student_id, unit_id, student_name)
    chat_logs = repo.get_chat_logs(student_id, unit_id)
    chunks = repo.get_knowledge_chunks(student_id, unit_id)
    evaluations = repo.get_evaluations(student_id, unit_id)
    latest_report = repo.get_latest_report(student_id, unit_id)
    ai_service = current_app.extensions["ai_service"]

    return jsonify(
        {
            "unit": unit.to_dict(),
            "session": session.to_dict(),
            "chat_logs": [m.to_dict() for m in chat_logs],
            "knowledge_chunks": [c.to_dict(include_embedding=False) for c in chunks],
            "evaluations": [e.to_dict() for e in evaluations],
            "latest_report": latest_report.to_dict() if latest_report else None,
            "policy": {
                "forbid_copy_paste": bool(ai_service.runtime_config.forbid_copy_paste),
            },
        }
    )


@student_api_bp.route("/teach", methods=["POST"])
def teach_turn():
    pipeline = current_app.extensions["pipeline"]
    payload = request.get_json(silent=True) or {}
    student_id = str(payload.get("student_id", "")).strip()
    unit_id = str(payload.get("unit_id", "")).strip()
    student_name = str(payload.get("student_name", "")).strip()
    message = str(payload.get("message", "")).strip()

    if not student_id or not unit_id or not message:
        return jsonify({"error": "student_id, unit_id, message は必須です"}), 400

    try:
        res = pipeline.teach_turn(student_id, unit_id, message, student_name)
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@student_api_bp.route("/exam", methods=["POST"])
def run_proxy_exam():
    pipeline = current_app.extensions["pipeline"]
    payload = request.get_json(silent=True) or {}
    student_id = str(payload.get("student_id", "")).strip()
    unit_id = str(payload.get("unit_id", "")).strip()
    student_name = str(payload.get("student_name", "")).strip()

    if not student_id or not unit_id:
        return jsonify({"error": "student_id と unit_id が必要です"}), 400

    try:
        res = pipeline.run_proxy_exam_and_evaluation(student_id, unit_id, student_name)
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@student_api_bp.route("/rag/search", methods=["GET"])
def search_student_rag():
    rag = current_app.extensions["rag"]
    student_id = request.args.get("student_id", "").strip()
    unit_id = request.args.get("unit_id", "").strip()
    query = request.args.get("q", "").strip()
    top_k = int(request.args.get("top_k", 5))

    if not student_id or not unit_id or not query:
        return jsonify({"error": "student_id, unit_id, q が必要です"}), 400

    hits = rag.retrieve(student_id, unit_id, query, top_k=top_k)
    return jsonify(
        {
            "student_id": student_id,
            "unit_id": unit_id,
            "query": query,
            "results": [
                {
                    **chunk.to_dict(include_embedding=False),
                    "similarity": round(score, 4),
                }
                for chunk, score in hits
            ],
        }
    )


@student_api_bp.route("/socrates", methods=["POST"])
def socrates_turn():
    pipeline = current_app.extensions["pipeline"]
    payload = request.get_json(silent=True) or {}
    student_id = str(payload.get("student_id", "")).strip()
    unit_id = str(payload.get("unit_id", "")).strip()
    message = payload.get("message")
    start = bool(payload.get("start", False))

    if not student_id or not unit_id:
        return jsonify({"error": "student_id と unit_id が必要です"}), 400

    try:
        res = pipeline.socrates_turn(
            student_id=student_id,
            unit_id=unit_id,
            student_message=str(message) if message else None,
            start=start,
        )
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@student_api_bp.route("/report/chat", methods=["POST"])
def report_coach_chat():
    pipeline = current_app.extensions["pipeline"]
    payload = request.get_json(silent=True) or {}
    student_id = str(payload.get("student_id", "")).strip()
    unit_id = str(payload.get("unit_id", "")).strip()
    message = str(payload.get("message", "")).strip()
    current_draft = str(payload.get("draft", ""))

    if not student_id or not unit_id or not message:
        return jsonify({"error": "student_id, unit_id, message は必須です"}), 400

    try:
        res = pipeline.report_coach_turn(student_id, unit_id, message, current_draft)
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@student_api_bp.route("/report/draft", methods=["POST"])
def save_report_draft():
    pipeline = current_app.extensions["pipeline"]
    payload = request.get_json(silent=True) or {}
    student_id = str(payload.get("student_id", "")).strip()
    unit_id = str(payload.get("unit_id", "")).strip()
    content = str(payload.get("content", ""))
    telemetry = payload.get("process_telemetry", {})

    if not student_id or not unit_id:
        return jsonify({"error": "student_id と unit_id が必要です"}), 400

    session = pipeline.save_report_draft(student_id, unit_id, content, telemetry)
    return jsonify({"session": session.to_dict()})


@student_api_bp.route("/report/submit", methods=["POST"])
def submit_report():
    pipeline = current_app.extensions["pipeline"]
    ai_service = current_app.extensions["ai_service"]
    payload = request.get_json(silent=True) or {}
    student_id = str(payload.get("student_id", "")).strip()
    unit_id = str(payload.get("unit_id", "")).strip()
    content = str(payload.get("content", "")).strip()
    telemetry = payload.get("process_telemetry") or {}

    if not student_id or not unit_id or not content:
        return jsonify({"error": "student_id, unit_id, content は必須です"}), 400

    if ai_service.runtime_config.forbid_copy_paste:
        paste_count = int(telemetry.get("paste_count", 0) or 0)
        pasted_chars = int(telemetry.get("pasted_chars", 0) or 0)
        if paste_count > 0 or pasted_chars > 0:
            return (
                jsonify(
                    {
                        "error": "コピペ禁止モードが有効なため、貼り付けが検出されたレポートは提出できません。",
                        "code": "COPY_PASTE_FORBIDDEN",
                    }
                ),
                400,
            )

    try:
        report = pipeline.submit_and_evaluate_report(
            student_id, unit_id, content, telemetry
        )
        return jsonify({"report": report.to_dict()})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404
