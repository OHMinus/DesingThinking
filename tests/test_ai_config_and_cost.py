from __future__ import annotations

from app import create_app
from config import AppConfig
from core.ai.mock_service import MockAIService
from core.ai.runtime_config import AIRuntimeConfig, UsageTracker
from core.pipeline import LearningPipeline
from core.rag.student_rag import StudentRAGManager
from core.seed_data import get_seed_units
from core.storage.local_repo import LocalSQLiteRepository


def test_defaults_enforce_ignorant_lightweight_student_and_expert_grader():
    cfg = AppConfig(data_backend="local", ai_backend="mock")
    rt = AIRuntimeConfig.from_env(cfg)

    # Student-side defaults to Flash-Lite + zero knowledge + thinking disabled
    assert rt.model_student_persona == "gemini-3.5-flash-lite"
    assert rt.model_extractor == "gemini-3.5-flash-lite"
    assert rt.model_proxy_exam == "gemini-3.5-flash-lite"
    assert rt.model_report_coach == "gemini-3.5-flash-lite"
    assert rt.student_knowledge_level == "zero"
    assert rt.student_disable_thinking is True

    # Grader/Auditor/Socrates defaults to balanced Flash + expert knowledge
    assert rt.model_grader == "gemini-3.6-flash"
    assert rt.model_auditor == "gemini-3.6-flash"
    assert rt.model_socrates == "gemini-3.6-flash"
    assert rt.grader_knowledge_level == "expert"

    # Cost optimizations enabled by default
    assert rt.enable_embedding_cache is True
    assert rt.batch_proxy_exam is True
    assert rt.failsafe_audit_mode == "smart"


def test_embedding_cache_and_batch_exam_reduce_calls(tmp_path):
    repo = LocalSQLiteRepository(str(tmp_path / "cost.db"))
    for u in get_seed_units():
        repo.save_unit(u)

    tracker = UsageTracker()
    rt = AIRuntimeConfig(
        enable_embedding_cache=True,
        batch_proxy_exam=True,
        failsafe_audit_mode="off",
    )
    ai = MockAIService(runtime_config=rt, usage_tracker=tracker)
    rag = StudentRAGManager(repo=repo, ai_service=ai)
    pipeline = LearningPipeline(repo=repo, ai_service=ai, rag_manager=rag)

    # Repeated embedding of identical text hits cache on second call
    ai.embed_texts(["光合成とチラコイド", "カルビン回路"])
    ai.embed_texts(["光合成とチラコイド"])
    assert tracker.embedding_cache_hits >= 1

    # Teaching and running proxy exam with 3 questions in batch mode saves 2 LLM calls
    pipeline.teach_turn(
        "stu-cost",
        "unit-photosynthesis",
        "明反応はチラコイドで水と光エネルギーを使って酸素とATPとNADPHを作ります。",
    )
    res = pipeline.run_proxy_exam_and_evaluation("stu-cost", "unit-photosynthesis")
    assert res["evaluation"]["merged_result"]["audit_skipped"] is True
    assert tracker.auditor_skipped_count == 1
    assert tracker.batch_exam_calls_saved >= 2


def test_smart_failsafe_audit_triggers_on_anomaly_and_skips_when_aligned(tmp_path):
    repo = LocalSQLiteRepository(str(tmp_path / "smart.db"))
    for u in get_seed_units():
        repo.save_unit(u)

    tracker = UsageTracker()
    rt = AIRuntimeConfig(failsafe_audit_mode="smart")
    ai = MockAIService(runtime_config=rt, usage_tracker=tracker)
    rag = StudentRAGManager(repo=repo, ai_service=ai)
    pipeline = LearningPipeline(repo=repo, ai_service=ai, rag_manager=rag)

    # Case 1: Normal aligned explanation (partial explanation -> moderate score -> skips ④-B)
    pipeline.teach_turn(
        "stu-aligned",
        "unit-photosynthesis",
        "光合成の明反応はチラコイドで光エネルギーから酸素とATPとNADPHを作ります。もう少し説明を整理します。",
    )
    res_aligned = pipeline.run_proxy_exam_and_evaluation(
        "stu-aligned", "unit-photosynthesis"
    )
    assert res_aligned["evaluation"]["auditor_result"]["skipped"] is True

    # Case 2: Thin explanation (< 2 turns) yet high score, OR misconception triggers ④-B
    pipeline.teach_turn(
        "stu-misconception",
        "unit-photosynthesis",
        "光合成では二酸化炭素から酸素ができてチラコイドとストロマで水とATPとNADPHと糖が使われます。",
    )
    res_anomaly = pipeline.run_proxy_exam_and_evaluation(
        "stu-misconception", "unit-photosynthesis"
    )
    assert res_anomaly["evaluation"]["auditor_result"]["skipped"] is False
    assert len(res_anomaly["evaluation"]["misconceptions"]) >= 1


def test_teacher_console_ai_config_api_persists_and_resets(tmp_path):
    db_path = str(tmp_path / "console.db")
    cfg = AppConfig(data_backend="local", ai_backend="mock", local_db_path=db_path)
    app = create_app(cfg)
    client = app.test_client()

    # Initial GET returns catalog, knowledge levels, and usage
    get_res = client.get("/api/teacher/ai-config")
    assert get_res.status_code == 200
    data = get_res.get_json()
    assert data["config"]["model_student_persona"] == "gemini-3.5-flash-lite"
    assert data["config"]["student_knowledge_level"] == "zero"
    assert data["config"]["grader_knowledge_level"] == "expert"
    catalog_ids = {m["id"] for m in data["catalog"]}
    assert catalog_ids == {
        "gemini-4-hydrogen",
        "gemini-4-neon",
        "gemini-4-carbon",
        "gemini-3.8-live-extended-thinking",
        "gemini-3.8-flash-tts",
        "gemini-3.8-flash-lite-tts",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    }

    # PUT updates models & knowledge levels and persists in DB
    put_res = client.put(
        "/api/teacher/ai-config",
        json={
            "model_student_persona": "gemini-3.1-flash-lite",
            "model_grader": "gemini-4-neon",
            "student_knowledge_level": "novice",
            "grader_knowledge_level": "university_research",
            "failsafe_audit_mode": "always",
        },
    )
    assert put_res.status_code == 200
    updated = put_res.get_json()["config"]
    assert updated["model_student_persona"] == "gemini-3.1-flash-lite"
    assert updated["model_grader"] == "gemini-4-neon"
    assert updated["student_knowledge_level"] == "novice"
    assert updated["grader_knowledge_level"] == "university_research"
    assert updated["failsafe_audit_mode"] == "always"

    # Re-create app against same DB -> persisted settings load automatically
    app2 = create_app(cfg)
    client2 = app2.test_client()
    reloaded = client2.get("/api/teacher/ai-config").get_json()["config"]
    assert reloaded["model_grader"] == "gemini-4-neon"
    assert reloaded["student_knowledge_level"] == "novice"

    # Reset restores .env defaults
    reset_res = client2.post("/api/teacher/ai-config/reset")
    assert reset_res.status_code == 200
    restored = reset_res.get_json()["config"]
    assert restored["model_grader"] == "gemini-3.6-flash"
    assert restored["student_knowledge_level"] == "zero"
    assert restored["failsafe_audit_mode"] == "smart"


def test_forbid_copy_paste_policy_and_server_enforcement(tmp_path):
    cfg = AppConfig(
        data_backend="local",
        ai_backend="mock",
        local_db_path=str(tmp_path / "copypaste.db"),
    )
    app = create_app(cfg)
    client = app.test_client()

    # Default policy has forbid_copy_paste=True
    sess_res = client.post(
        "/api/student/session",
        json={"student_id": "stu-cp", "unit_id": "unit-photosynthesis"},
    )
    assert sess_res.status_code == 200
    assert sess_res.get_json()["policy"]["forbid_copy_paste"] is True

    # Rejects report submission if paste telemetry > 0 while forbid_copy_paste=True
    rejected = client.post(
        "/api/student/report/submit",
        json={
            "student_id": "stu-cp",
            "unit_id": "unit-photosynthesis",
            "content": "チラコイドで明反応、ストロマでカルビン回路が行われます。",
            "process_telemetry": {"paste_count": 1, "pasted_chars": 30},
        },
    )
    assert rejected.status_code == 400
    assert rejected.get_json()["code"] == "COPY_PASTE_FORBIDDEN"

    # Accepts clean submission (no paste)
    accepted = client.post(
        "/api/student/report/submit",
        json={
            "student_id": "stu-cp",
            "unit_id": "unit-photosynthesis",
            "content": "チラコイドで明反応、ストロマでカルビン回路が行われます。",
            "process_telemetry": {
                "paste_count": 0,
                "pasted_chars": 0,
                "blocked_paste_attempts": 2,
                "edit_count": 40,
                "elapsed_seconds": 60,
            },
        },
    )
    assert accepted.status_code == 200
    assert (
        accepted.get_json()["report"]["process_telemetry"]["blocked_paste_attempts"]
        == 2
    )

    # Teacher disables forbid_copy_paste -> session policy reflects False and paste submission succeeds
    toggle_res = client.put(
        "/api/teacher/ai-config",
        json={"forbid_copy_paste": False},
    )
    assert toggle_res.status_code == 200
    assert toggle_res.get_json()["config"]["forbid_copy_paste"] is False

    sess_res2 = client.post(
        "/api/student/session",
        json={"student_id": "stu-cp", "unit_id": "unit-photosynthesis"},
    )
    assert sess_res2.get_json()["policy"]["forbid_copy_paste"] is False

    allowed = client.post(
        "/api/student/report/submit",
        json={
            "student_id": "stu-cp",
            "unit_id": "unit-photosynthesis",
            "content": "チラコイドで明反応、ストロマでカルビン回路が行われます。",
            "process_telemetry": {"paste_count": 1, "pasted_chars": 25},
        },
    )
    assert allowed.status_code == 200
