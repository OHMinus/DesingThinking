from __future__ import annotations

from core.ai.mock_service import MockAIService
from core.rag.student_rag import StudentRAGManager
from core.seed_data import get_seed_units
from core.storage.local_repo import LocalSQLiteRepository


def test_per_student_rag_strict_isolation(tmp_path):
    db_file = tmp_path / "test_rag.db"
    repo = LocalSQLiteRepository(str(db_file))
    for u in get_seed_units():
        repo.save_unit(u)

    ai = MockAIService()
    rag = StudentRAGManager(repo=repo, ai_service=ai)

    # Student A builds a knowledge base about photosynthesis
    rag.build_student_knowledge_base(
        student_id="student-A",
        unit_id="unit-photosynthesis",
        attempt_no=1,
        extracted_facts=[
            {
                "fact_text": "明反応は葉緑体のチラコイドで行われ、光エネルギーで水を分解して酸素とATPとNADPHを作る。",
                "concept_tag": "チラコイド",
                "source_turn_ids": ["t1"],
            },
            {
                "fact_text": "カルビン回路はストロマで行われ、二酸化炭素を固定して糖を合成する。",
                "concept_tag": "カルビン回路",
                "source_turn_ids": ["t2"],
            },
        ],
    )

    # Student B has NOT taught anything yet -> zero results, zero cross-student leakage
    b_hits = rag.retrieve(
        student_id="student-B",
        unit_id="unit-photosynthesis",
        query_text="チラコイドと酸素について教えてください",
        top_k=5,
    )
    assert b_hits == []

    # Student A retrieves relevant chunk first by cosine similarity
    a_hits = rag.retrieve(
        student_id="student-A",
        unit_id="unit-photosynthesis",
        query_text="チラコイドで水から酸素ができる反応",
        top_k=2,
    )
    assert len(a_hits) == 2
    top_chunk, top_score = a_hits[0]
    assert top_chunk.student_id == "student-A"
    assert "チラコイド" in top_chunk.fact_text
    assert top_score > a_hits[1][1]

    # Different unit under Student A is also isolated
    other_unit_hits = rag.retrieve(
        student_id="student-A",
        unit_id="unit-overfitting",
        query_text="チラコイド",
        top_k=5,
    )
    assert other_unit_hits == []
