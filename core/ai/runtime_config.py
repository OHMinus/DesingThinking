from __future__ import annotations

import threading
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from config import AppConfig


MODEL_CATALOG: list[dict[str, Any]] = [
    {
        "id": "gemini-3.5-flash-lite",
        "label": "Gemini 3.5 Flash-Lite（最安・軽量 / 無知生徒デフォルト）",
        "tier": "economy",
        "input_usd_per_1m": 0.10,
        "output_usd_per_1m": 0.40,
        "knowledge_profile": "軽量で事前知識の主張が弱く、知識ゼロの生徒役・RAG限定解答に最適",
        "recommended_for": ["student_persona", "extractor", "proxy_exam", "report_coach"],
    },
    {
        "id": "gemini-3.1-flash-lite",
        "label": "Gemini 3.1 Flash-Lite（超低価格・最小構成）",
        "tier": "economy",
        "input_usd_per_1m": 0.075,
        "output_usd_per_1m": 0.30,
        "knowledge_profile": "極限までコストを抑えた超軽量モデル",
        "recommended_for": ["student_persona", "extractor", "proxy_exam", "report_coach"],
    },
    {
        "id": "gemini-3.6-flash",
        "label": "Gemini 3.6 Flash（バランス / 採点・監査デフォルト）",
        "tier": "balanced",
        "input_usd_per_1m": 0.30,
        "output_usd_per_1m": 2.50,
        "knowledge_profile": "論理推論・構造化JSON出力に優れ、採点・ログ監査・ソクラテス指導に最適",
        "recommended_for": ["grader", "auditor", "socrates", "report_eval"],
    },
    {
        "id": "gemini-3.8-flash-lite-tts",
        "label": "Gemini 3.8 Flash-Lite TTS（軽量・音声対応）",
        "tier": "economy",
        "input_usd_per_1m": 0.12,
        "output_usd_per_1m": 0.45,
        "knowledge_profile": "TTS対応の軽量モデル",
        "recommended_for": ["student_persona"],
    },
    {
        "id": "gemini-3.8-flash-tts",
        "label": "Gemini 3.8 Flash TTS（標準・音声対応）",
        "tier": "balanced",
        "input_usd_per_1m": 0.35,
        "output_usd_per_1m": 2.60,
        "knowledge_profile": "TTS対応の標準モデル",
        "recommended_for": ["student_persona", "socrates"],
    },
    {
        "id": "gemini-3.8-live-extended-thinking",
        "label": "Gemini 3.8 Live Extended Thinking（拡張思考・深い監査）",
        "tier": "pro",
        "input_usd_per_1m": 0.80,
        "output_usd_per_1m": 6.00,
        "knowledge_profile": "拡張思考により複雑な誤概念や論理飛躍の監査に強い",
        "recommended_for": ["grader", "auditor", "report_eval"],
    },
    {
        "id": "gemini-4-carbon",
        "label": "Gemini 4 Carbon（次世代・高効率推論）",
        "tier": "balanced",
        "input_usd_per_1m": 0.50,
        "output_usd_per_1m": 3.50,
        "knowledge_profile": "次世代の高速・高効率モデル",
        "recommended_for": ["grader", "auditor", "socrates", "report_eval"],
    },
    {
        "id": "gemini-4-hydrogen",
        "label": "Gemini 4 Hydrogen（次世代・バランス上位）",
        "tier": "pro",
        "input_usd_per_1m": 1.00,
        "output_usd_per_1m": 7.50,
        "knowledge_profile": "高い推論精度と柔軟な指導力を両立",
        "recommended_for": ["grader", "auditor", "socrates", "report_eval"],
    },
    {
        "id": "gemini-4-neon",
        "label": "Gemini 4 Neon（最高精度・大学専門採点向け）",
        "tier": "pro",
        "input_usd_per_1m": 1.50,
        "output_usd_per_1m": 12.00,
        "knowledge_profile": "最高峰の専門推論が可能。高難度単元の厳密採点・監査向け",
        "recommended_for": ["grader", "auditor", "report_eval"],
    },
]

VALID_MODEL_IDS = {m["id"] for m in MODEL_CATALOG}

MODEL_PRICING: dict[str, tuple[float, float]] = {
    m["id"]: (float(m["input_usd_per_1m"]), float(m["output_usd_per_1m"]))
    for m in MODEL_CATALOG
}

STUDENT_KNOWLEDGE_LEVELS: dict[str, dict[str, str]] = {
    "zero": {
        "label": "完全無知（デフォルト）",
        "description": "専門用語・背景知識ともにゼロ。教わっていないことは一切推測せず『分からない』と答えます。",
    },
    "novice": {
        "label": "日常常識のみ（初学者）",
        "description": "日常会話レベルの一般常識はありますが、単元の専門知識はゼロとして振る舞います。",
    },
    "basic": {
        "label": "基礎用語のみ認知",
        "description": "基礎的な単語は聞き覚えがあるものの、因果関係や仕組みは未理解として問い返します。",
    },
}

GRADER_KNOWLEDGE_LEVELS: dict[str, dict[str, str]] = {
    "expert": {
        "label": "専門教員レベル（デフォルト）",
        "description": "単元の学術的背景知識を使い、生徒の言い換え表現の正当性や隠れた誤概念まで的確に評価します。",
    },
    "strict_rubric": {
        "label": "ルーブリック厳格一致",
        "description": "事前知識での好意的補完を最小限にし、ルーブリック記載事項との直接一致を厳格に採点します。",
    },
    "university_research": {
        "label": "大学専門・批判的検証",
        "description": "論理の飛躍・前提条件の抜け・反例の可能性まで高い専門基準で検証します。",
    },
}

FAILSAFE_AUDIT_MODES: dict[str, dict[str, str]] = {
    "smart": {
        "label": "スマート監査（異常検知時のみ④-B実行・推奨）",
        "description": "通常時は④-Aのみを使用し、発言量と点数の乖離や誤概念検知時だけ④-Bを実行してコストを削減します。",
    },
    "always": {
        "label": "常時フル二重監査（毎回④-B実行）",
        "description": "すべての受験で④-Aと④-Bの両方を実行します（高精度・高コスト）。",
    },
    "off": {
        "label": "監査オフ（④-B省略・最安）",
        "description": "ログ監査AI（④-B）をスキップし、答案採点（④-A）のみで確定します。",
    },
}

STUDENT_SIDE_ROLES = {"student_persona", "extractor", "proxy_exam", "report_coach"}


@dataclass
class AIRuntimeConfig:
    """Dynamic AI model, knowledge-level, and cost-optimization configuration."""

    # Student-side models (default to lightweight minimal-knowledge Flash-Lite)
    model_student_persona: str = "gemini-3.5-flash-lite"
    model_extractor: str = "gemini-3.5-flash-lite"
    model_proxy_exam: str = "gemini-3.5-flash-lite"
    model_report_coach: str = "gemini-3.5-flash-lite"

    # Grading / Auditing / Socratic models (default to balanced Flash)
    model_grader: str = "gemini-3.6-flash"
    model_auditor: str = "gemini-3.6-flash"
    model_socrates: str = "gemini-3.6-flash"
    model_report_eval: str = "gemini-3.6-flash"

    embedding_model: str = "gemini-embedding-001"

    # Distinct background knowledge levels
    student_knowledge_level: str = "zero"
    grader_knowledge_level: str = "expert"

    # Cost-reduction controls
    student_disable_thinking: bool = True
    max_history_turns: int = 12
    enable_embedding_cache: bool = True
    batch_proxy_exam: bool = True
    failsafe_audit_mode: str = "smart"
    max_output_tokens_student: int = 300
    max_output_tokens_grader: int = 1200

    # Academic integrity / controlled environment
    forbid_copy_paste: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_env(cls, cfg: AppConfig) -> AIRuntimeConfig:
        return cls(
            model_student_persona=cfg.model_student_persona,
            model_extractor=cfg.model_extractor,
            model_proxy_exam=cfg.model_proxy_exam,
            model_report_coach=cfg.model_report_coach,
            model_grader=cfg.model_grader,
            model_auditor=cfg.model_auditor,
            model_socrates=cfg.model_socrates,
            model_report_eval=cfg.model_report_eval,
            embedding_model=cfg.gemini_embedding_model,
            student_knowledge_level=cfg.student_knowledge_level,
            grader_knowledge_level=cfg.grader_knowledge_level,
            student_disable_thinking=cfg.student_disable_thinking,
            max_history_turns=cfg.max_history_turns,
            enable_embedding_cache=cfg.enable_embedding_cache,
            batch_proxy_exam=cfg.batch_proxy_exam,
            failsafe_audit_mode=cfg.failsafe_audit_mode,
            max_output_tokens_student=cfg.max_output_tokens_student,
            max_output_tokens_grader=cfg.max_output_tokens_grader,
            forbid_copy_paste=cfg.forbid_copy_paste,
        ).validated()

    @classmethod
    def from_dict(
        cls, data: dict[str, Any], base: AIRuntimeConfig | None = None
    ) -> AIRuntimeConfig:
        seed = base.to_dict() if base else cls().to_dict()
        merged = {**seed, **{k: v for k, v in (data or {}).items() if k in seed}}
        return cls(
            model_student_persona=str(merged["model_student_persona"]),
            model_extractor=str(merged["model_extractor"]),
            model_proxy_exam=str(merged["model_proxy_exam"]),
            model_report_coach=str(merged["model_report_coach"]),
            model_grader=str(merged["model_grader"]),
            model_auditor=str(merged["model_auditor"]),
            model_socrates=str(merged["model_socrates"]),
            model_report_eval=str(merged["model_report_eval"]),
            embedding_model=str(merged["embedding_model"]),
            student_knowledge_level=str(merged["student_knowledge_level"]),
            grader_knowledge_level=str(merged["grader_knowledge_level"]),
            student_disable_thinking=bool(merged["student_disable_thinking"]),
            max_history_turns=int(merged["max_history_turns"]),
            enable_embedding_cache=bool(merged["enable_embedding_cache"]),
            batch_proxy_exam=bool(merged["batch_proxy_exam"]),
            failsafe_audit_mode=str(merged["failsafe_audit_mode"]),
            max_output_tokens_student=int(merged["max_output_tokens_student"]),
            max_output_tokens_grader=int(merged["max_output_tokens_grader"]),
            forbid_copy_paste=bool(merged["forbid_copy_paste"]),
        ).validated()

    def validated(self) -> AIRuntimeConfig:
        for attr, default_val in (
            ("model_student_persona", "gemini-3.5-flash-lite"),
            ("model_extractor", "gemini-3.5-flash-lite"),
            ("model_proxy_exam", "gemini-3.5-flash-lite"),
            ("model_report_coach", "gemini-3.5-flash-lite"),
            ("model_grader", "gemini-3.6-flash"),
            ("model_auditor", "gemini-3.6-flash"),
            ("model_socrates", "gemini-3.6-flash"),
            ("model_report_eval", "gemini-3.6-flash"),
        ):
            val = getattr(self, attr, "").strip()
            if val not in VALID_MODEL_IDS:
                setattr(self, attr, default_val)

        if self.student_knowledge_level not in STUDENT_KNOWLEDGE_LEVELS:
            self.student_knowledge_level = "zero"
        if self.grader_knowledge_level not in GRADER_KNOWLEDGE_LEVELS:
            self.grader_knowledge_level = "expert"
        if self.failsafe_audit_mode not in FAILSAFE_AUDIT_MODES:
            self.failsafe_audit_mode = "smart"

        self.max_history_turns = max(2, min(50, int(self.max_history_turns)))
        self.max_output_tokens_student = max(
            80, min(2048, int(self.max_output_tokens_student))
        )
        self.max_output_tokens_grader = max(
            256, min(8192, int(self.max_output_tokens_grader))
        )
        return self

    def model_for_role(self, role: str) -> str:
        mapping = {
            "student_persona": self.model_student_persona,
            "extractor": self.model_extractor,
            "proxy_exam": self.model_proxy_exam,
            "report_coach": self.model_report_coach,
            "grader": self.model_grader,
            "auditor": self.model_auditor,
            "socrates": self.model_socrates,
            "report_eval": self.model_report_eval,
        }
        return mapping.get(role, self.model_grader)


@dataclass
class UsageTracker:
    """Thread-safe token, cache, and estimated-cost tracker across AI roles."""

    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    total_calls: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    embedding_calls: int = 0
    embedding_cache_hits: int = 0
    auditor_skipped_count: int = 0
    batch_exam_calls_saved: int = 0
    estimated_cost_usd: float = 0.0
    by_role: dict[str, dict[str, Any]] = field(default_factory=dict)

    def record_llm_call(
        self, role: str, model: str, prompt_tokens: int, output_tokens: int
    ) -> None:
        in_rate, out_rate = MODEL_PRICING.get(model, (0.30, 2.50))
        cost = (prompt_tokens / 1_000_000.0) * in_rate + (
            output_tokens / 1_000_000.0
        ) * out_rate
        with self._lock:
            self.total_calls += 1
            self.prompt_tokens += max(0, int(prompt_tokens))
            self.output_tokens += max(0, int(output_tokens))
            self.estimated_cost_usd += cost

            entry = self.by_role.setdefault(
                role,
                {
                    "model": model,
                    "calls": 0,
                    "prompt_tokens": 0,
                    "output_tokens": 0,
                    "cost_usd": 0.0,
                },
            )
            entry["model"] = model
            entry["calls"] += 1
            entry["prompt_tokens"] += max(0, int(prompt_tokens))
            entry["output_tokens"] += max(0, int(output_tokens))
            entry["cost_usd"] += cost

    def record_embedding(self, api_texts_count: int, cache_hits: int) -> None:
        with self._lock:
            if api_texts_count > 0:
                self.embedding_calls += 1
            self.embedding_cache_hits += max(0, int(cache_hits))

    def record_auditor_skip(self) -> None:
        with self._lock:
            self.auditor_skipped_count += 1

    def record_batch_saved(self, saved_calls: int) -> None:
        if saved_calls > 0:
            with self._lock:
                self.batch_exam_calls_saved += int(saved_calls)

    def reset(self) -> None:
        with self._lock:
            self.total_calls = 0
            self.prompt_tokens = 0
            self.output_tokens = 0
            self.embedding_calls = 0
            self.embedding_cache_hits = 0
            self.auditor_skipped_count = 0
            self.batch_exam_calls_saved = 0
            self.estimated_cost_usd = 0.0
            self.by_role.clear()

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            return {
                "total_calls": self.total_calls,
                "prompt_tokens": self.prompt_tokens,
                "output_tokens": self.output_tokens,
                "embedding_calls": self.embedding_calls,
                "embedding_cache_hits": self.embedding_cache_hits,
                "auditor_skipped_count": self.auditor_skipped_count,
                "batch_exam_calls_saved": self.batch_exam_calls_saved,
                "estimated_cost_usd": round(self.estimated_cost_usd, 6),
                "estimated_cost_jpy": round(self.estimated_cost_usd * 150.0, 3),
                "by_role": {
                    k: {**v, "cost_usd": round(v["cost_usd"], 6)}
                    for k, v in self.by_role.items()
                },
            }
