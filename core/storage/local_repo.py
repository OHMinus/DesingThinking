from __future__ import annotations

import json
import os
import sqlite3
from typing import Any

import numpy as np

from core.models import (
    ChatMessage,
    EvaluationRecord,
    KnowledgeChunk,
    LearningSession,
    ReportSubmission,
    Unit,
    utc_now_iso,
)
from core.storage.base import BaseRepository


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    va = np.asarray(a, dtype=np.float32)
    vb = np.asarray(b, dtype=np.float32)
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(va, vb) / (na * nb))


class LocalSQLiteRepository(BaseRepository):
    """Zero-config local SQLite repository with per-student vector search."""

    def __init__(self, db_path: str = "instance/prototype.db") -> None:
        self.db_path = db_path
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS units (
                    id TEXT PRIMARY KEY,
                    data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    student_id TEXT NOT NULL,
                    unit_id TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (student_id, unit_id)
                );

                CREATE TABLE IF NOT EXISTS chat_logs (
                    id TEXT PRIMARY KEY,
                    student_id TEXT NOT NULL,
                    unit_id TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chat_student_unit
                    ON chat_logs (student_id, unit_id, created_at);

                CREATE TABLE IF NOT EXISTS knowledge_chunks (
                    id TEXT PRIMARY KEY,
                    student_id TEXT NOT NULL,
                    unit_id TEXT NOT NULL,
                    attempt_no INTEGER NOT NULL,
                    fact_text TEXT NOT NULL,
                    concept_tag TEXT NOT NULL,
                    source_turn_ids_json TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chunks_student_unit_attempt
                    ON knowledge_chunks (student_id, unit_id, attempt_no);

                CREATE TABLE IF NOT EXISTS evaluations (
                    student_id TEXT NOT NULL,
                    unit_id TEXT NOT NULL,
                    attempt_no INTEGER NOT NULL,
                    data_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (student_id, unit_id, attempt_no)
                );

                CREATE TABLE IF NOT EXISTS reports (
                    id TEXT PRIMARY KEY,
                    student_id TEXT NOT NULL,
                    unit_id TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    submitted_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_reports_student_unit
                    ON reports (student_id, unit_id, submitted_at);

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    # --- Units ---
    def list_units(self) -> list[Unit]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT data_json FROM units ORDER BY created_at ASC"
            ).fetchall()
        return [Unit.from_dict(json.loads(r["data_json"])) for r in rows]

    def get_unit(self, unit_id: str) -> Unit | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM units WHERE id = ?", (unit_id,)
            ).fetchone()
        return Unit.from_dict(json.loads(row["data_json"])) if row else None

    def save_unit(self, unit: Unit) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO units (id, data_json, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET data_json = excluded.data_json
                """,
                (unit.id, json.dumps(unit.to_dict(), ensure_ascii=False), unit.created_at),
            )

    def delete_unit(self, unit_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM units WHERE id = ?", (unit_id,))
            return cur.rowcount > 0

    # --- Sessions ---
    def get_or_create_session(
        self, student_id: str, unit_id: str, student_name: str = ""
    ) -> LearningSession:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM sessions WHERE student_id = ? AND unit_id = ?",
                (student_id, unit_id),
            ).fetchone()
            if row:
                session = LearningSession.from_dict(json.loads(row["data_json"]))
                if student_name and session.student_name != student_name:
                    session.student_name = student_name
                    session.updated_at = utc_now_iso()
                    conn.execute(
                        "UPDATE sessions SET data_json = ?, updated_at = ? WHERE student_id = ? AND unit_id = ?",
                        (
                            json.dumps(session.to_dict(), ensure_ascii=False),
                            session.updated_at,
                            student_id,
                            unit_id,
                        ),
                    )
                return session

            session = LearningSession(
                student_id=student_id,
                student_name=student_name or student_id,
                unit_id=unit_id,
            )
            conn.execute(
                "INSERT INTO sessions (student_id, unit_id, data_json, updated_at) VALUES (?, ?, ?, ?)",
                (
                    student_id,
                    unit_id,
                    json.dumps(session.to_dict(), ensure_ascii=False),
                    session.updated_at,
                ),
            )
            return session

    def update_session(self, session: LearningSession) -> None:
        session.updated_at = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (student_id, unit_id, data_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(student_id, unit_id) DO UPDATE SET
                    data_json = excluded.data_json,
                    updated_at = excluded.updated_at
                """,
                (
                    session.student_id,
                    session.unit_id,
                    json.dumps(session.to_dict(), ensure_ascii=False),
                    session.updated_at,
                ),
            )

    def list_sessions(self, unit_id: str | None = None) -> list[LearningSession]:
        with self._connect() as conn:
            if unit_id:
                rows = conn.execute(
                    "SELECT data_json FROM sessions WHERE unit_id = ? ORDER BY updated_at DESC",
                    (unit_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT data_json FROM sessions ORDER BY updated_at DESC"
                ).fetchall()
        return [LearningSession.from_dict(json.loads(r["data_json"])) for r in rows]

    # --- Chat Logs ---
    def add_chat_message(self, message: ChatMessage) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_logs (id, student_id, unit_id, phase, role, content, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message.id,
                    message.student_id,
                    message.unit_id,
                    message.phase,
                    message.role,
                    message.content,
                    message.created_at,
                ),
            )

    def get_chat_logs(
        self, student_id: str, unit_id: str, phase: str | None = None
    ) -> list[ChatMessage]:
        with self._connect() as conn:
            if phase:
                rows = conn.execute(
                    """
                    SELECT * FROM chat_logs
                    WHERE student_id = ? AND unit_id = ? AND phase = ?
                    ORDER BY created_at ASC, rowid ASC
                    """,
                    (student_id, unit_id, phase),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM chat_logs
                    WHERE student_id = ? AND unit_id = ?
                    ORDER BY created_at ASC, rowid ASC
                    """,
                    (student_id, unit_id),
                ).fetchall()
        return [
            ChatMessage(
                id=r["id"],
                student_id=r["student_id"],
                unit_id=r["unit_id"],
                phase=r["phase"],
                role=r["role"],
                content=r["content"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    # --- Per-Student RAG Knowledge Chunks ---
    def replace_knowledge_chunks(
        self,
        student_id: str,
        unit_id: str,
        attempt_no: int,
        chunks: list[KnowledgeChunk],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM knowledge_chunks WHERE student_id = ? AND unit_id = ? AND attempt_no = ?",
                (student_id, unit_id, attempt_no),
            )
            for chunk in chunks:
                conn.execute(
                    """
                    INSERT INTO knowledge_chunks (
                        id, student_id, unit_id, attempt_no,
                        fact_text, concept_tag, source_turn_ids_json, embedding_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chunk.id,
                        student_id,
                        unit_id,
                        attempt_no,
                        chunk.fact_text,
                        chunk.concept_tag,
                        json.dumps(chunk.source_turn_ids, ensure_ascii=False),
                        json.dumps(chunk.embedding),
                        chunk.created_at,
                    ),
                )

    def _row_to_chunk(self, row: sqlite3.Row) -> KnowledgeChunk:
        return KnowledgeChunk(
            id=row["id"],
            student_id=row["student_id"],
            unit_id=row["unit_id"],
            attempt_no=row["attempt_no"],
            fact_text=row["fact_text"],
            concept_tag=row["concept_tag"],
            source_turn_ids=json.loads(row["source_turn_ids_json"]),
            embedding=json.loads(row["embedding_json"]),
            created_at=row["created_at"],
        )

    def _resolve_latest_attempt(self, student_id: str, unit_id: str) -> int | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT MAX(attempt_no) AS max_a FROM knowledge_chunks WHERE student_id = ? AND unit_id = ?",
                (student_id, unit_id),
            ).fetchone()
        if not row or row["max_a"] is None:
            return None
        return int(row["max_a"])

    def get_knowledge_chunks(
        self, student_id: str, unit_id: str, attempt_no: int | None = None
    ) -> list[KnowledgeChunk]:
        target_attempt = (
            attempt_no if attempt_no is not None else self._resolve_latest_attempt(student_id, unit_id)
        )
        if target_attempt is None:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM knowledge_chunks
                WHERE student_id = ? AND unit_id = ? AND attempt_no = ?
                ORDER BY created_at ASC, rowid ASC
                """,
                (student_id, unit_id, target_attempt),
            ).fetchall()
        return [self._row_to_chunk(r) for r in rows]

    def vector_search_chunks(
        self,
        student_id: str,
        unit_id: str,
        query_embedding: list[float],
        top_k: int = 5,
        attempt_no: int | None = None,
    ) -> list[tuple[KnowledgeChunk, float]]:
        chunks = self.get_knowledge_chunks(student_id, unit_id, attempt_no=attempt_no)
        scored: list[tuple[KnowledgeChunk, float]] = []
        for chunk in chunks:
            sim = _cosine_similarity(query_embedding, chunk.embedding)
            scored.append((chunk, sim))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]

    # --- Evaluations ---
    def save_evaluation(self, record: EvaluationRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO evaluations (student_id, unit_id, attempt_no, data_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(student_id, unit_id, attempt_no) DO UPDATE SET
                    data_json = excluded.data_json,
                    created_at = excluded.created_at
                """,
                (
                    record.student_id,
                    record.unit_id,
                    record.attempt_no,
                    json.dumps(record.to_dict(), ensure_ascii=False),
                    record.created_at,
                ),
            )

    def get_evaluations(self, student_id: str, unit_id: str) -> list[EvaluationRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT data_json FROM evaluations
                WHERE student_id = ? AND unit_id = ?
                ORDER BY attempt_no ASC
                """,
                (student_id, unit_id),
            ).fetchall()
        return [EvaluationRecord.from_dict(json.loads(r["data_json"])) for r in rows]

    def get_latest_evaluation(
        self, student_id: str, unit_id: str
    ) -> EvaluationRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT data_json FROM evaluations
                WHERE student_id = ? AND unit_id = ?
                ORDER BY attempt_no DESC LIMIT 1
                """,
                (student_id, unit_id),
            ).fetchone()
        return EvaluationRecord.from_dict(json.loads(row["data_json"])) if row else None

    def list_all_latest_evaluations(
        self, unit_id: str | None = None
    ) -> list[EvaluationRecord]:
        sessions = self.list_sessions(unit_id=unit_id)
        results: list[EvaluationRecord] = []
        for s in sessions:
            ev = self.get_latest_evaluation(s.student_id, s.unit_id)
            if ev is not None:
                results.append(ev)
        return results

    # --- Reports ---
    def save_report(self, report: ReportSubmission) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reports (id, student_id, unit_id, data_json, submitted_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    data_json = excluded.data_json,
                    submitted_at = excluded.submitted_at
                """,
                (
                    report.id,
                    report.student_id,
                    report.unit_id,
                    json.dumps(report.to_dict(), ensure_ascii=False),
                    report.submitted_at,
                ),
            )

    def get_latest_report(
        self, student_id: str, unit_id: str
    ) -> ReportSubmission | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT data_json FROM reports
                WHERE student_id = ? AND unit_id = ?
                ORDER BY submitted_at DESC, rowid DESC LIMIT 1
                """,
                (student_id, unit_id),
            ).fetchone()
        return ReportSubmission.from_dict(json.loads(row["data_json"])) if row else None

    def list_reports(self, unit_id: str | None = None) -> list[ReportSubmission]:
        with self._connect() as conn:
            if unit_id:
                rows = conn.execute(
                    "SELECT data_json FROM reports WHERE unit_id = ? ORDER BY submitted_at DESC",
                    (unit_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT data_json FROM reports ORDER BY submitted_at DESC"
                ).fetchall()
        return [ReportSubmission.from_dict(json.loads(r["data_json"])) for r in rows]

    # --- Runtime AI Settings ---
    def get_ai_config(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE key = ?", ("ai_runtime_config",)
            ).fetchone()
        return json.loads(row["value_json"]) if row else None

    def save_ai_config(self, config_dict: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (
                    "ai_runtime_config",
                    json.dumps(config_dict, ensure_ascii=False),
                    utc_now_iso(),
                ),
            )

    def delete_ai_config(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM settings WHERE key = ?", ("ai_runtime_config",))
