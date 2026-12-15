from __future__ import annotations

from abc import ABC, abstractmethod

from core.models import (
    ChatMessage,
    EvaluationRecord,
    KnowledgeChunk,
    LearningSession,
    ReportSubmission,
    Unit,
)


class BaseRepository(ABC):
    """Abstract storage interface supporting both Firebase/GCP Firestore and local SQLite."""

    # --- Units (Phase 0) ---
    @abstractmethod
    def list_units(self) -> list[Unit]:
        raise NotImplementedError

    @abstractmethod
    def get_unit(self, unit_id: str) -> Unit | None:
        raise NotImplementedError

    @abstractmethod
    def save_unit(self, unit: Unit) -> None:
        raise NotImplementedError

    @abstractmethod
    def delete_unit(self, unit_id: str) -> bool:
        raise NotImplementedError

    # --- Learning Sessions ---
    @abstractmethod
    def get_or_create_session(
        self, student_id: str, unit_id: str, student_name: str = ""
    ) -> LearningSession:
        raise NotImplementedError

    @abstractmethod
    def update_session(self, session: LearningSession) -> None:
        raise NotImplementedError

    @abstractmethod
    def list_sessions(self, unit_id: str | None = None) -> list[LearningSession]:
        raise NotImplementedError

    # --- Chat Logs (Phases 1, 5, 6) ---
    @abstractmethod
    def add_chat_message(self, message: ChatMessage) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_chat_logs(
        self, student_id: str, unit_id: str, phase: str | None = None
    ) -> list[ChatMessage]:
        raise NotImplementedError

    # --- Per-Student RAG Knowledge Chunks (Phase 2) ---
    @abstractmethod
    def replace_knowledge_chunks(
        self,
        student_id: str,
        unit_id: str,
        attempt_no: int,
        chunks: list[KnowledgeChunk],
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_knowledge_chunks(
        self, student_id: str, unit_id: str, attempt_no: int | None = None
    ) -> list[KnowledgeChunk]:
        raise NotImplementedError

    @abstractmethod
    def vector_search_chunks(
        self,
        student_id: str,
        unit_id: str,
        query_embedding: list[float],
        top_k: int = 5,
        attempt_no: int | None = None,
    ) -> list[tuple[KnowledgeChunk, float]]:
        raise NotImplementedError

    # --- Evaluations (Phases 3 & 4) ---
    @abstractmethod
    def save_evaluation(self, record: EvaluationRecord) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_evaluations(self, student_id: str, unit_id: str) -> list[EvaluationRecord]:
        raise NotImplementedError

    @abstractmethod
    def get_latest_evaluation(
        self, student_id: str, unit_id: str
    ) -> EvaluationRecord | None:
        raise NotImplementedError

    @abstractmethod
    def list_all_latest_evaluations(
        self, unit_id: str | None = None
    ) -> list[EvaluationRecord]:
        raise NotImplementedError

    # --- Reports (Phase 6) ---
    @abstractmethod
    def save_report(self, report: ReportSubmission) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_latest_report(
        self, student_id: str, unit_id: str
    ) -> ReportSubmission | None:
        raise NotImplementedError

    @abstractmethod
    def list_reports(self, unit_id: str | None = None) -> list[ReportSubmission]:
        raise NotImplementedError

    # --- Runtime AI Settings (Teacher Console) ---
    @abstractmethod
    def get_ai_config(self) -> dict | None:
        raise NotImplementedError

    @abstractmethod
    def save_ai_config(self, config_dict: dict) -> None:
        raise NotImplementedError

    @abstractmethod
    def delete_ai_config(self) -> None:
        raise NotImplementedError
