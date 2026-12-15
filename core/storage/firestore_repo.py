from __future__ import annotations

import logging
from typing import Any

import firebase_admin
from firebase_admin import credentials, firestore as admin_firestore
from google.api_core.exceptions import FailedPrecondition
from google.cloud.firestore_v1.base_vector_query import DistanceMeasure
from google.cloud.firestore_v1.vector import Vector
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

logger = logging.getLogger(__name__)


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


class FirestoreRepository(BaseRepository):
    """Firebase / GCP Firestore repository with per-student subcollection isolation and Vector Search."""

    def __init__(
        self,
        credentials_path: str = "",
        project_id: str = "",
    ) -> None:
        if not firebase_admin._apps:
            options: dict[str, Any] = {}
            if project_id:
                options["projectId"] = project_id
            if credentials_path:
                cred = credentials.Certificate(credentials_path)
                firebase_admin.initialize_app(cred, options or None)
            else:
                firebase_admin.initialize_app(options=options or None)
        self.db = admin_firestore.client()

    @staticmethod
    def _session_doc_id(student_id: str, unit_id: str) -> str:
        safe_student = student_id.replace("/", "_")
        safe_unit = unit_id.replace("/", "_")
        return f"{safe_student}__{safe_unit}"

    def _session_ref(self, student_id: str, unit_id: str):
        return self.db.collection("sessions").document(
            self._session_doc_id(student_id, unit_id)
        )

    # --- Units ---
    def list_units(self) -> list[Unit]:
        docs = self.db.collection("units").order_by("created_at").stream()
        return [Unit.from_dict(doc.to_dict()) for doc in docs if doc.to_dict()]

    def get_unit(self, unit_id: str) -> Unit | None:
        doc = self.db.collection("units").document(unit_id).get()
        if not doc.exists:
            return None
        return Unit.from_dict(doc.to_dict())

    def save_unit(self, unit: Unit) -> None:
        self.db.collection("units").document(unit.id).set(unit.to_dict())

    def delete_unit(self, unit_id: str) -> bool:
        ref = self.db.collection("units").document(unit_id)
        if not ref.get().exists:
            return False
        ref.delete()
        return True

    # --- Sessions ---
    def get_or_create_session(
        self, student_id: str, unit_id: str, student_name: str = ""
    ) -> LearningSession:
        ref = self._session_ref(student_id, unit_id)
        snap = ref.get()
        if snap.exists:
            session = LearningSession.from_dict(snap.to_dict())
            if student_name and session.student_name != student_name:
                session.student_name = student_name
                session.updated_at = utc_now_iso()
                ref.set(session.to_dict())
            return session

        session = LearningSession(
            student_id=student_id,
            student_name=student_name or student_id,
            unit_id=unit_id,
        )
        ref.set(session.to_dict())
        return session

    def update_session(self, session: LearningSession) -> None:
        session.updated_at = utc_now_iso()
        self._session_ref(session.student_id, session.unit_id).set(session.to_dict())

    def list_sessions(self, unit_id: str | None = None) -> list[LearningSession]:
        query = self.db.collection("sessions")
        if unit_id:
            query = query.where("unit_id", "==", unit_id)
        sessions = [
            LearningSession.from_dict(doc.to_dict())
            for doc in query.stream()
            if doc.to_dict()
        ]
        sessions.sort(key=lambda s: s.updated_at, reverse=True)
        return sessions

    # --- Chat Logs ---
    def add_chat_message(self, message: ChatMessage) -> None:
        (
            self._session_ref(message.student_id, message.unit_id)
            .collection("chat_logs")
            .document(message.id)
            .set(message.to_dict())
        )

    def get_chat_logs(
        self, student_id: str, unit_id: str, phase: str | None = None
    ) -> list[ChatMessage]:
        col = self._session_ref(student_id, unit_id).collection("chat_logs")
        if phase:
            col = col.where("phase", "==", phase)
        msgs = [ChatMessage.from_dict(d.to_dict()) for d in col.stream() if d.to_dict()]
        msgs.sort(key=lambda m: m.created_at)
        return msgs

    # --- Per-Student RAG Knowledge Chunks ---
    def replace_knowledge_chunks(
        self,
        student_id: str,
        unit_id: str,
        attempt_no: int,
        chunks: list[KnowledgeChunk],
    ) -> None:
        col = self._session_ref(student_id, unit_id).collection("knowledge_chunks")
        existing = list(col.where("attempt_no", "==", attempt_no).stream())
        batch = self.db.batch()
        for doc in existing:
            batch.delete(doc.reference)
        for chunk in chunks:
            payload = chunk.to_dict(include_embedding=False)
            payload["embedding"] = Vector(chunk.embedding)
            batch.set(col.document(chunk.id), payload)
        batch.commit()

    def _resolve_latest_attempt(self, student_id: str, unit_id: str) -> int | None:
        col = self._session_ref(student_id, unit_id).collection("knowledge_chunks")
        attempts = [
            int(doc.to_dict().get("attempt_no", 0))
            for doc in col.stream()
            if doc.to_dict()
        ]
        return max(attempts) if attempts else None

    def get_knowledge_chunks(
        self, student_id: str, unit_id: str, attempt_no: int | None = None
    ) -> list[KnowledgeChunk]:
        target_attempt = (
            attempt_no
            if attempt_no is not None
            else self._resolve_latest_attempt(student_id, unit_id)
        )
        if target_attempt is None:
            return []
        col = (
            self._session_ref(student_id, unit_id)
            .collection("knowledge_chunks")
            .where("attempt_no", "==", target_attempt)
        )
        chunks = [
            KnowledgeChunk.from_dict(d.to_dict()) for d in col.stream() if d.to_dict()
        ]
        chunks.sort(key=lambda c: c.created_at)
        return chunks

    def vector_search_chunks(
        self,
        student_id: str,
        unit_id: str,
        query_embedding: list[float],
        top_k: int = 5,
        attempt_no: int | None = None,
    ) -> list[tuple[KnowledgeChunk, float]]:
        target_attempt = (
            attempt_no
            if attempt_no is not None
            else self._resolve_latest_attempt(student_id, unit_id)
        )
        if target_attempt is None:
            return []

        base_query = (
            self._session_ref(student_id, unit_id)
            .collection("knowledge_chunks")
            .where("attempt_no", "==", target_attempt)
        )

        try:
            vector_query = base_query.find_nearest(
                vector_field="embedding",
                query_vector=Vector(query_embedding),
                distance_measure=DistanceMeasure.COSINE,
                limit=top_k,
                distance_result_field="vector_distance",
            )
            results: list[tuple[KnowledgeChunk, float]] = []
            for doc in vector_query.stream():
                data = doc.to_dict() or {}
                dist = float(data.pop("vector_distance", 1.0))
                similarity = max(0.0, 1.0 - dist)
                results.append((KnowledgeChunk.from_dict(data), similarity))
            return results
        except FailedPrecondition as exc:
            logger.warning(
                "Firestore vector index not ready (%s). Falling back to per-student in-memory cosine similarity.",
                exc,
            )
            chunks = self.get_knowledge_chunks(
                student_id, unit_id, attempt_no=target_attempt
            )
            scored = [
                (chunk, _cosine_similarity(query_embedding, chunk.embedding))
                for chunk in chunks
            ]
            scored.sort(key=lambda item: item[1], reverse=True)
            return scored[:top_k]

    # --- Evaluations ---
    def save_evaluation(self, record: EvaluationRecord) -> None:
        (
            self._session_ref(record.student_id, record.unit_id)
            .collection("evaluations")
            .document(str(record.attempt_no))
            .set(record.to_dict())
        )

    def get_evaluations(self, student_id: str, unit_id: str) -> list[EvaluationRecord]:
        col = self._session_ref(student_id, unit_id).collection("evaluations")
        records = [
            EvaluationRecord.from_dict(d.to_dict()) for d in col.stream() if d.to_dict()
        ]
        records.sort(key=lambda r: r.attempt_no)
        return records

    def get_latest_evaluation(
        self, student_id: str, unit_id: str
    ) -> EvaluationRecord | None:
        records = self.get_evaluations(student_id, unit_id)
        return records[-1] if records else None

    def list_all_latest_evaluations(
        self, unit_id: str | None = None
    ) -> list[EvaluationRecord]:
        sessions = self.list_sessions(unit_id=unit_id)
        out: list[EvaluationRecord] = []
        for s in sessions:
            ev = self.get_latest_evaluation(s.student_id, s.unit_id)
            if ev is not None:
                out.append(ev)
        return out

    # --- Reports ---
    def save_report(self, report: ReportSubmission) -> None:
        (
            self._session_ref(report.student_id, report.unit_id)
            .collection("reports")
            .document(report.id)
            .set(report.to_dict())
        )

    def get_latest_report(
        self, student_id: str, unit_id: str
    ) -> ReportSubmission | None:
        col = self._session_ref(student_id, unit_id).collection("reports")
        reports = [
            ReportSubmission.from_dict(d.to_dict()) for d in col.stream() if d.to_dict()
        ]
        if not reports:
            return None
        reports.sort(key=lambda r: r.submitted_at, reverse=True)
        return reports[0]

    def list_reports(self, unit_id: str | None = None) -> list[ReportSubmission]:
        sessions = self.list_sessions(unit_id=unit_id)
        out: list[ReportSubmission] = []
        for s in sessions:
            col = self._session_ref(s.student_id, s.unit_id).collection("reports")
            for doc in col.stream():
                if doc.to_dict():
                    out.append(ReportSubmission.from_dict(doc.to_dict()))
        out.sort(key=lambda r: r.submitted_at, reverse=True)
        return out

    # --- Runtime AI Settings ---
    def get_ai_config(self) -> dict[str, Any] | None:
        doc = self.db.collection("settings").document("ai_runtime_config").get()
        if not doc.exists:
            return None
        return doc.to_dict()

    def save_ai_config(self, config_dict: dict[str, Any]) -> None:
        self.db.collection("settings").document("ai_runtime_config").set(config_dict)

    def delete_ai_config(self) -> None:
        self.db.collection("settings").document("ai_runtime_config").delete()
