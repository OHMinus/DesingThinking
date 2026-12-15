from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class TestQuestion:
    id: str
    prompt: str
    rubric: str
    key_concepts: list[str] = field(default_factory=list)
    max_score: int = 10

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TestQuestion:
        return cls(
            id=str(data["id"]),
            prompt=str(data["prompt"]),
            rubric=str(data["rubric"]),
            key_concepts=list(data.get("key_concepts", [])),
            max_score=int(data.get("max_score", 10)),
        )


@dataclass
class Unit:
    id: str
    title: str
    theme: str
    description: str
    questions: list[TestQuestion] = field(default_factory=list)
    report_prompt: str = ""
    report_rubric: str = ""
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "theme": self.theme,
            "description": self.description,
            "questions": [q.to_dict() for q in self.questions],
            "report_prompt": self.report_prompt,
            "report_rubric": self.report_rubric,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Unit:
        return cls(
            id=str(data["id"]),
            title=str(data["title"]),
            theme=str(data.get("theme", "")),
            description=str(data.get("description", "")),
            questions=[TestQuestion.from_dict(q) for q in data.get("questions", [])],
            report_prompt=str(data.get("report_prompt", "")),
            report_rubric=str(data.get("report_rubric", "")),
            created_at=str(data.get("created_at", utc_now_iso())),
        )


@dataclass
class ChatMessage:
    id: str
    student_id: str
    unit_id: str
    phase: str  # "teach" | "socrates" | "report"
    role: str   # "student" | "ai"
    content: str
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChatMessage:
        return cls(
            id=str(data["id"]),
            student_id=str(data["student_id"]),
            unit_id=str(data["unit_id"]),
            phase=str(data["phase"]),
            role=str(data["role"]),
            content=str(data["content"]),
            created_at=str(data.get("created_at", utc_now_iso())),
        )


@dataclass
class KnowledgeChunk:
    id: str
    student_id: str
    unit_id: str
    attempt_no: int
    fact_text: str
    concept_tag: str
    source_turn_ids: list[str] = field(default_factory=list)
    embedding: list[float] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self, include_embedding: bool = True) -> dict[str, Any]:
        d = asdict(self)
        if not include_embedding:
            d.pop("embedding", None)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> KnowledgeChunk:
        raw_emb = data.get("embedding", [])
        if hasattr(raw_emb, "to_map_value"):
            raw_emb = list(raw_emb)
        elif raw_emb is not None and not isinstance(raw_emb, list):
            raw_emb = list(raw_emb)
        return cls(
            id=str(data["id"]),
            student_id=str(data["student_id"]),
            unit_id=str(data["unit_id"]),
            attempt_no=int(data.get("attempt_no", 1)),
            fact_text=str(data["fact_text"]),
            concept_tag=str(data.get("concept_tag", "一般")),
            source_turn_ids=list(data.get("source_turn_ids", [])),
            embedding=[float(x) for x in (raw_emb or [])],
            created_at=str(data.get("created_at", utc_now_iso())),
        )


@dataclass
class ProxyExamAnswer:
    question_id: str
    answer_text: str
    cited_chunk_ids: list[str] = field(default_factory=list)
    cited_facts: list[str] = field(default_factory=list)
    knew_answer: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProxyExamAnswer:
        return cls(
            question_id=str(data["question_id"]),
            answer_text=str(data["answer_text"]),
            cited_chunk_ids=list(data.get("cited_chunk_ids", [])),
            cited_facts=list(data.get("cited_facts", [])),
            knew_answer=bool(data.get("knew_answer", False)),
        )


@dataclass
class EvaluationRecord:
    attempt_no: int
    student_id: str
    unit_id: str
    exam_answers: list[ProxyExamAnswer] = field(default_factory=list)
    grader_result: dict[str, Any] = field(default_factory=dict)
    auditor_result: dict[str, Any] = field(default_factory=dict)
    merged_result: dict[str, Any] = field(default_factory=dict)
    confirmed_score: int = 0
    max_score: int = 0
    missing_concepts: list[str] = field(default_factory=list)
    misconceptions: list[str] = field(default_factory=list)
    discrepancy_alerts: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "attempt_no": self.attempt_no,
            "student_id": self.student_id,
            "unit_id": self.unit_id,
            "exam_answers": [a.to_dict() for a in self.exam_answers],
            "grader_result": self.grader_result,
            "auditor_result": self.auditor_result,
            "merged_result": self.merged_result,
            "confirmed_score": self.confirmed_score,
            "max_score": self.max_score,
            "missing_concepts": self.missing_concepts,
            "misconceptions": self.misconceptions,
            "discrepancy_alerts": self.discrepancy_alerts,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvaluationRecord:
        return cls(
            attempt_no=int(data["attempt_no"]),
            student_id=str(data["student_id"]),
            unit_id=str(data["unit_id"]),
            exam_answers=[ProxyExamAnswer.from_dict(a) for a in data.get("exam_answers", [])],
            grader_result=dict(data.get("grader_result", {})),
            auditor_result=dict(data.get("auditor_result", {})),
            merged_result=dict(data.get("merged_result", {})),
            confirmed_score=int(data.get("confirmed_score", 0)),
            max_score=int(data.get("max_score", 0)),
            missing_concepts=list(data.get("missing_concepts", [])),
            misconceptions=list(data.get("misconceptions", [])),
            discrepancy_alerts=list(data.get("discrepancy_alerts", [])),
            created_at=str(data.get("created_at", utc_now_iso())),
        )


@dataclass
class ReportSubmission:
    id: str
    student_id: str
    unit_id: str
    content: str
    process_telemetry: dict[str, Any] = field(default_factory=dict)
    evaluation: dict[str, Any] = field(default_factory=dict)
    submitted_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReportSubmission:
        return cls(
            id=str(data["id"]),
            student_id=str(data["student_id"]),
            unit_id=str(data["unit_id"]),
            content=str(data["content"]),
            process_telemetry=dict(data.get("process_telemetry", {})),
            evaluation=dict(data.get("evaluation", {})),
            submitted_at=str(data.get("submitted_at", utc_now_iso())),
        )


@dataclass
class LearningSession:
    student_id: str
    student_name: str
    unit_id: str
    current_phase: str = "teach"  # "teach" | "exam" | "socrates" | "report" | "completed"
    attempt_count: int = 0
    report_draft: str = ""
    report_telemetry: dict[str, Any] = field(default_factory=dict)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LearningSession:
        return cls(
            student_id=str(data["student_id"]),
            student_name=str(data.get("student_name", data["student_id"])),
            unit_id=str(data["unit_id"]),
            current_phase=str(data.get("current_phase", "teach")),
            attempt_count=int(data.get("attempt_count", 0)),
            report_draft=str(data.get("report_draft", "")),
            report_telemetry=dict(data.get("report_telemetry", {})),
            updated_at=str(data.get("updated_at", utc_now_iso())),
        )
