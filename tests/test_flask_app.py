from __future__ import annotations

from app import create_app
from config import AppConfig


def test_flask_pages_and_end_to_end_apis(tmp_path):
    cfg = AppConfig(
        data_backend="local",
        ai_backend="mock",
        local_db_path=str(tmp_path / "flask_test.db"),
    )
    app = create_app(cfg)
    client = app.test_client()

    # Pages return 200
    assert client.get("/").status_code == 200
    assert client.get("/student?student_id=s1&unit_id=unit-photosynthesis").status_code == 200
    assert client.get("/teacher").status_code == 200
    health = client.get("/healthz").get_json()
    assert health["status"] == "ok"

    # Teacher creates a new unit (Phase 0)
    create_res = client.post(
        "/api/teacher/units",
        json={
            "title": "テスト単元：電気回路",
            "theme": "物理",
            "description": "オームの法則を教える",
            "questions": [
                {
                    "id": "q1",
                    "prompt": "電圧・電流・抵抗の関係は？",
                    "rubric": "V=IRを説明できる",
                    "key_concepts": ["電圧", "電流", "抵抗"],
                    "max_score": 10,
                }
            ],
        },
    )
    assert create_res.status_code == 201
    unit_id = create_res.get_json()["unit"]["id"]

    # Student initializes session and teaches
    sess_res = client.post(
        "/api/student/session",
        json={"student_id": "stu-api-1", "student_name": "APIテスト", "unit_id": unit_id},
    )
    assert sess_res.status_code == 200

    teach_res = client.post(
        "/api/student/teach",
        json={
            "student_id": "stu-api-1",
            "unit_id": unit_id,
            "message": "電圧は電流と抵抗の積で決まります。",
        },
    )
    assert teach_res.status_code == 200

    # Student runs proxy exam + per-student RAG build
    exam_res = client.post(
        "/api/student/exam",
        json={"student_id": "stu-api-1", "unit_id": unit_id},
    )
    assert exam_res.status_code == 200
    assert exam_res.get_json()["evaluation"]["confirmed_score"] == 10

    # Student searches personal RAG
    rag_res = client.get(
        f"/api/student/rag/search?student_id=stu-api-1&unit_id={unit_id}&q=抵抗"
    )
    assert rag_res.status_code == 200
    assert len(rag_res.get_json()["results"]) >= 1

    # Teacher dashboard and inspect endpoints
    dash_res = client.get(f"/api/teacher/dashboard?unit_id={unit_id}")
    assert dash_res.status_code == 200
    assert dash_res.get_json()["stats"]["evaluated_count"] == 1

    inspect_res = client.get(
        f"/api/teacher/students/stu-api-1/units/{unit_id}/inspect"
    )
    assert inspect_res.status_code == 200
    assert len(inspect_res.get_json()["knowledge_chunks"]) >= 1
