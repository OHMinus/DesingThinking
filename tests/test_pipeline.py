from __future__ import annotations

from core.ai.mock_service import MockAIService
from core.pipeline import LearningPipeline
from core.rag.student_rag import StudentRAGManager
from core.seed_data import get_seed_units
from core.storage.local_repo import LocalSQLiteRepository


def _setup_pipeline(tmp_path):
    repo = LocalSQLiteRepository(str(tmp_path / "pipeline.db"))
    for u in get_seed_units():
        repo.save_unit(u)
    ai = MockAIService()
    rag = StudentRAGManager(repo=repo, ai_service=ai)
    pipeline = LearningPipeline(repo=repo, ai_service=ai, rag_manager=rag)
    return repo, pipeline


def test_full_7_phase_lifecycle_and_retest_improvement(tmp_path):
    repo, pipeline = _setup_pipeline(tmp_path)
    student_id = "stu-lifecycle"
    unit_id = "unit-photosynthesis"

    # Phase 1: Partial teaching (only light reaction, missing Calvin cycle & water/CO2 roles)
    t1 = pipeline.teach_turn(
        student_id,
        unit_id,
        "光合成の明反応はチラコイドで光エネルギーを使って水を分解し、酸素とATPとNADPHを作ります。",
        student_name="検証 太郎",
    )
    assert t1["turn_count"] == 1
    assert t1["ai_message"]["content"]

    # Phase 2 & 3: Attempt #1
    res1 = pipeline.run_proxy_exam_and_evaluation(student_id, unit_id)
    assert res1["attempt_no"] == 1
    assert len(res1["knowledge_chunks"]) >= 1
    ev1 = res1["evaluation"]
    score1 = ev1["confirmed_score"]
    assert score1 < ev1["max_score"]
    assert len(ev1["missing_concepts"]) > 0

    # Phase 5: Socratic opening + student reflection filling missing Calvin cycle concepts
    soc_start = pipeline.socrates_turn(student_id, unit_id, start=True)
    assert soc_start["ai_message"]["content"]

    pipeline.socrates_turn(
        student_id,
        unit_id,
        student_message=(
            "カルビン回路はストロマで行われ、二酸化炭素を取り込んで炭素固定を行い、"
            "ATPとNADPHを使って糖を作ります。水は電子を供給して酸素を出し、二酸化炭素は糖の材料になります。"
        ),
    )

    # Re-test (Attempt #2) incorporates Socratic reflection into per-student RAG
    res2 = pipeline.run_proxy_exam_and_evaluation(student_id, unit_id)
    assert res2["attempt_no"] == 2
    ev2 = res2["evaluation"]
    assert ev2["confirmed_score"] > score1

    # Phase 6: Report coach + submit with authentic vs high-paste comparison
    coach = pipeline.report_coach_turn(
        student_id,
        unit_id,
        "明反応とカルビン回路のつながりをどうまとめればいいですか？",
        current_draft="明反応ではチラコイドでATPとNADPHが作られ、",
    )
    assert coach["ai_message"]["content"]
    assert len(coach["referenced_chunks"]) >= 1

    authentic_report = pipeline.submit_and_evaluate_report(
        student_id,
        unit_id,
        content=(
            "光合成ではチラコイドでの明反応が光エネルギーで水を分解し酸素・ATP・NADPHを生み、"
            "ストロマのカルビン回路が二酸化炭素から糖を合成する2段階の分業になっている。"
        ),
        process_telemetry={
            "elapsed_seconds": 180,
            "edit_count": 120,
            "paste_count": 0,
            "pasted_chars": 0,
        },
    )
    pasted_report = pipeline.submit_and_evaluate_report(
        student_id,
        unit_id,
        content="光合成はチラコイドとストロマで行われる反応である。" * 5,
        process_telemetry={
            "elapsed_seconds": 3,
            "edit_count": 1,
            "paste_count": 3,
            "pasted_chars": 120,
        },
    )
    assert (
        authentic_report.evaluation["process_score"]
        > pasted_report.evaluation["process_score"]
    )


def test_reconcile_evaluations_triggers_discrepancy_alert():
    unit = get_seed_units()[0]
    grader = {
        "question_scores": [
            {"question_id": "q1", "score": 9, "max_score": 10, "missing_concepts": []},
            {"question_id": "q2", "score": 5, "max_score": 10, "missing_concepts": ["糖"]},
            {"question_id": "q3", "score": 5, "max_score": 10, "missing_concepts": []},
        ]
    }
    auditor = {
        "question_audits": [
            {
                "question_id": "q1",
                "score": 2,
                "max_score": 10,
                "false_positives": ["対話ログでの根拠不足"],
                "missing_concepts": ["ATP", "NADPH"],
            },
            {
                "question_id": "q2",
                "score": 5,
                "max_score": 10,
                "missing_concepts": ["糖"],
            },
            {
                "question_id": "q3",
                "score": 9,
                "max_score": 10,
                "extraction_omissions": ["電子の記述がRAG抽出から漏れた"],
                "missing_concepts": [],
            },
        ]
    }
    merged = LearningPipeline.reconcile_evaluations(unit, grader, auditor)
    alerts = merged["discrepancy_alerts"]
    assert len(alerts) == 2
    q_ids = {a["question_id"] for a in alerts}
    assert q_ids == {"q1", "q3"}
