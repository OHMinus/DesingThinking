from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from core.ai.runtime_config import AIRuntimeConfig, UsageTracker
from core.models import ChatMessage, KnowledgeChunk, ProxyExamAnswer, TestQuestion, Unit


class BaseAIService(ABC):
    """Abstract AI service covering Solutions ①–⑥ and Phase 6."""

    runtime_config: AIRuntimeConfig
    usage_tracker: UsageTracker

    def update_runtime_config(self, cfg: AIRuntimeConfig) -> None:
        self.runtime_config = cfg.validated()

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    @abstractmethod
    def student_persona_reply(
        self, unit: Unit, chat_history: list[ChatMessage]
    ) -> str:
        """Solution ①: Student-side AI persona asking naive clarifying questions."""
        raise NotImplementedError

    @abstractmethod
    def extract_knowledge(
        self, unit: Unit, chat_logs: list[ChatMessage]
    ) -> list[dict[str, Any]]:
        """Solution ②: Extract ONLY facts/explanations explicitly taught by the student."""
        raise NotImplementedError

    @abstractmethod
    def answer_exam_question(
        self,
        question: TestQuestion,
        retrieved_chunks: list[tuple[KnowledgeChunk, float]],
    ) -> ProxyExamAnswer:
        """Solution ③: Proxy exam AI answering ONLY from retrieved student RAG chunks."""
        raise NotImplementedError

    def answer_exam_questions_batch(
        self,
        questions: list[TestQuestion],
        retrieved_map: dict[str, list[tuple[KnowledgeChunk, float]]],
    ) -> list[ProxyExamAnswer]:
        """Answer all exam questions; subclasses can override for single-call batching."""
        return [
            self.answer_exam_question(q, retrieved_map.get(q.id, []))
            for q in questions
        ]

    @abstractmethod
    def grade_proxy_answers(
        self, unit: Unit, exam_answers: list[ProxyExamAnswer]
    ) -> dict[str, Any]:
        """Solution ④-A: Grade proxy AI's answers strictly against teacher rubrics."""
        raise NotImplementedError

    @abstractmethod
    def audit_chat_logs(
        self, unit: Unit, chat_logs: list[ChatMessage]
    ) -> dict[str, Any]:
        """Solution ④-B: Failsafe log auditor comparing raw chat logs directly with rubrics."""
        raise NotImplementedError

    @abstractmethod
    def socrates_reply(
        self,
        unit: Unit,
        missing_concepts: list[str],
        misconceptions: list[str],
        socrates_history: list[ChatMessage],
        all_chat_logs: list[ChatMessage],
    ) -> str:
        """Solution ⑥: Socratic tutor prompting self-discovery without giving answers."""
        raise NotImplementedError

    @abstractmethod
    def report_coach_reply(
        self,
        unit: Unit,
        current_draft: str,
        report_history: list[ChatMessage],
        retrieved_chunks: list[tuple[KnowledgeChunk, float]],
        chat_logs: list[ChatMessage],
    ) -> str:
        """Phase 6: Grounded AI co-thinker referencing student's own RAG & chat history."""
        raise NotImplementedError

    @abstractmethod
    def evaluate_report(
        self,
        unit: Unit,
        report_content: str,
        process_telemetry: dict[str, Any],
        chat_logs: list[ChatMessage],
        knowledge_chunks: list[KnowledgeChunk],
    ) -> dict[str, Any]:
        """Phase 6: Auto-evaluate final report for rubric mastery & process authenticity."""
        raise NotImplementedError
