from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

from google import genai
from google.genai import types

from core.ai.base import BaseAIService
from core.ai.prompts import (
    AUDITOR_PROMPT,
    BATCH_PROXY_EXAM_PROMPT,
    EXTRACTOR_PROMPT,
    GRADER_KNOWLEDGE_DIRECTIVES,
    GRADER_PROMPT,
    PROXY_EXAM_PROMPT,
    REPORT_COACH_PROMPT,
    REPORT_EVAL_PROMPT,
    SOCRATES_PROMPT,
    STUDENT_KNOWLEDGE_DIRECTIVES,
    STUDENT_PERSONA_PROMPT,
)
from core.ai.runtime_config import AIRuntimeConfig, STUDENT_SIDE_ROLES, UsageTracker
from core.models import ChatMessage, KnowledgeChunk, ProxyExamAnswer, TestQuestion, Unit

logger = logging.getLogger(__name__)


def _parse_json_response(raw_text: str, fallback: dict[str, Any]) -> dict[str, Any]:
    text = (raw_text or "").strip()
    if not text:
        return fallback
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        brace_match = re.search(r"\{.*\}", text, re.DOTALL)
        if brace_match:
            try:
                parsed = json.loads(brace_match.group(0))
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
    logger.warning("Failed to parse JSON from Gemini response: %s", text[:300])
    return fallback


class GeminiAIService(BaseAIService):
    """Google Gemini AI service with per-role model routing, knowledge-level control, and cost optimizations."""

    def __init__(
        self,
        api_key: str = "",
        use_vertexai: bool = False,
        gcp_project: str = "",
        gcp_location: str = "asia-northeast1",
        embedding_dim: int = 768,
        runtime_config: AIRuntimeConfig | None = None,
        usage_tracker: UsageTracker | None = None,
    ) -> None:
        if use_vertexai:
            self.client = genai.Client(
                vertexai=True,
                project=gcp_project or None,
                location=gcp_location or "asia-northeast1",
            )
        else:
            self.client = genai.Client(api_key=api_key or None)
        self.embedding_dim = embedding_dim
        self.runtime_config = (runtime_config or AIRuntimeConfig()).validated()
        self.usage_tracker = usage_tracker or UsageTracker()
        self._embedding_cache: dict[str, list[float]] = {}

    def _build_config(
        self,
        role: str,
        model_name: str,
        system_prompt: str,
        temperature: float,
        json_mode: bool = False,
    ) -> types.GenerateContentConfig:
        is_student_side = role in STUDENT_SIDE_ROLES
        max_tokens = (
            self.runtime_config.max_output_tokens_student
            if is_student_side
            else self.runtime_config.max_output_tokens_grader
        )
        kwargs: dict[str, Any] = {
            "system_instruction": system_prompt,
            "temperature": temperature,
            "max_output_tokens": max_tokens,
        }
        if json_mode:
            kwargs["response_mime_type"] = "application/json"

        # Disable thinking tokens on student-side models:
        # cuts cost significantly AND suppresses pretrained knowledge recall.
        if (
            is_student_side
            and self.runtime_config.student_disable_thinking
            and "tts" not in model_name
        ):
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)

        return types.GenerateContentConfig(**kwargs)

    def _record_usage(self, role: str, model_name: str, response: Any) -> None:
        meta = getattr(response, "usage_metadata", None)
        p_tok = int(getattr(meta, "prompt_token_count", 0) or 0)
        o_tok = int(getattr(meta, "candidates_token_count", 0) or 0)
        self.usage_tracker.record_llm_call(role, model_name, p_tok, o_tok)

    def _generate_text(
        self, role: str, system_prompt: str, user_prompt: str, temperature: float = 0.4
    ) -> str:
        model_name = self.runtime_config.model_for_role(role)
        config = self._build_config(
            role=role,
            model_name=model_name,
            system_prompt=system_prompt,
            temperature=temperature,
            json_mode=False,
        )
        response = self.client.models.generate_content(
            model=model_name,
            contents=user_prompt,
            config=config,
        )
        self._record_usage(role, model_name, response)
        return (response.text or "").strip()

    def _generate_json(
        self,
        role: str,
        system_prompt: str,
        user_prompt: str,
        fallback: dict[str, Any],
    ) -> dict[str, Any]:
        model_name = self.runtime_config.model_for_role(role)
        config = self._build_config(
            role=role,
            model_name=model_name,
            system_prompt=system_prompt,
            temperature=0.15 if role in STUDENT_SIDE_ROLES else 0.2,
            json_mode=True,
        )
        response = self.client.models.generate_content(
            model=model_name,
            contents=user_prompt,
            config=config,
        )
        self._record_usage(role, model_name, response)
        return _parse_json_response(response.text or "", fallback)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        emb_model = self.runtime_config.embedding_model
        use_cache = self.runtime_config.enable_embedding_cache

        results: list[list[float] | None] = [None] * len(texts)
        missing_indices: list[int] = []
        missing_texts: list[str] = []
        cache_hits = 0

        for idx, text in enumerate(texts):
            key = hashlib.sha256(f"{emb_model}:{self.embedding_dim}:{text}".encode("utf-8")).hexdigest()
            if use_cache and key in self._embedding_cache:
                results[idx] = self._embedding_cache[key]
                cache_hits += 1
            else:
                missing_indices.append(idx)
                missing_texts.append(text)

        if missing_texts:
            response = self.client.models.embed_content(
                model=emb_model,
                contents=missing_texts,
                config=types.EmbedContentConfig(output_dimensionality=self.embedding_dim),
            )
            embeddings = getattr(response, "embeddings", None) or []
            for local_i, orig_i in enumerate(missing_indices):
                vec = list(embeddings[local_i].values) if local_i < len(embeddings) else []
                results[orig_i] = vec
                if use_cache and vec:
                    key = hashlib.sha256(
                        f"{emb_model}:{self.embedding_dim}:{texts[orig_i]}".encode("utf-8")
                    ).hexdigest()
                    self._embedding_cache[key] = vec

        self.usage_tracker.record_embedding(len(missing_texts), cache_hits)
        return [r if r is not None else [] for r in results]

    def _format_chat_logs(
        self, chat_logs: list[ChatMessage], limit: int | None = None
    ) -> str:
        target = chat_logs[-limit:] if limit and len(chat_logs) > limit else chat_logs
        lines = []
        for msg in target:
            speaker = "生徒(先生役)" if msg.role == "student" else f"AI({msg.phase})"
            lines.append(f"[{msg.id} | {msg.phase} | {speaker}]: {msg.content}")
        return "\n".join(lines) if lines else "(対話ログなし)"

    def _student_directive(self) -> str:
        return STUDENT_KNOWLEDGE_DIRECTIVES.get(
            self.runtime_config.student_knowledge_level,
            STUDENT_KNOWLEDGE_DIRECTIVES["zero"],
        )

    def _grader_directive(self) -> str:
        return GRADER_KNOWLEDGE_DIRECTIVES.get(
            self.runtime_config.grader_knowledge_level,
            GRADER_KNOWLEDGE_DIRECTIVES["expert"],
        )

    def student_persona_reply(
        self, unit: Unit, chat_history: list[ChatMessage]
    ) -> str:
        sys_prompt = STUDENT_PERSONA_PROMPT.format(
            unit_title=unit.title,
            unit_theme=unit.theme,
            unit_description=unit.description,
            student_knowledge_directive=self._student_directive(),
        )
        history_text = self._format_chat_logs(
            chat_history, limit=self.runtime_config.max_history_turns
        )
        user_prompt = (
            f"直近の会話履歴:\n{history_text}\n\n"
            "直近の生徒の説明を受けて、指定された背景知識レベルの範囲内で素朴な疑問を返してください。"
        )
        return self._generate_text("student_persona", sys_prompt, user_prompt)

    def extract_knowledge(
        self, unit: Unit, chat_logs: list[ChatMessage]
    ) -> list[dict[str, Any]]:
        student_only = [m for m in chat_logs if m.role == "student"]
        if not student_only:
            return []
        logs_text = self._format_chat_logs(chat_logs)
        user_prompt = (
            f"単元: {unit.title}\n\n対話ログ:\n{logs_text}\n\n"
            "studentの発言から生徒が教えた事実のみを抽出してください。"
        )
        data = self._generate_json("extractor", EXTRACTOR_PROMPT, user_prompt, {"facts": []})
        facts = data.get("facts", [])
        return facts if isinstance(facts, list) else []

    def answer_exam_question(
        self,
        question: TestQuestion,
        retrieved_chunks: list[tuple[KnowledgeChunk, float]],
    ) -> ProxyExamAnswer:
        if not retrieved_chunks:
            return ProxyExamAnswer(
                question_id=question.id,
                answer_text="知識ノートに教わった記録がまだ1件もないため分かりません。",
                cited_chunk_ids=[],
                cited_facts=[],
                knew_answer=False,
            )

        kb_text = "\n".join(
            f"- [ID: {chunk.id}] (タグ: {chunk.concept_tag}, 類似度: {score:.2f}): {chunk.fact_text}"
            for chunk, score in retrieved_chunks
        )
        sys_prompt = PROXY_EXAM_PROMPT.format(
            student_knowledge_directive=self._student_directive()
        )
        user_prompt = (
            f"テスト問題 ({question.id}): {question.prompt}\n\n"
            f"参照可能な「生徒専用 知識ノート」:\n{kb_text}\n\n"
            "知識ノートに書かれていることだけを使って解答してください。"
        )
        fallback = {
            "answer_text": "知識ノートから十分な根拠が見つかりませんでした。",
            "cited_chunk_ids": [],
            "cited_facts": [],
            "knew_answer": False,
        }
        data = self._generate_json("proxy_exam", sys_prompt, user_prompt, fallback)
        return ProxyExamAnswer(
            question_id=question.id,
            answer_text=str(data.get("answer_text", fallback["answer_text"])),
            cited_chunk_ids=[str(x) for x in data.get("cited_chunk_ids", [])],
            cited_facts=[str(x) for x in data.get("cited_facts", [])],
            knew_answer=bool(data.get("knew_answer", False)),
        )

    def answer_exam_questions_batch(
        self,
        questions: list[TestQuestion],
        retrieved_map: dict[str, list[tuple[KnowledgeChunk, float]]],
    ) -> list[ProxyExamAnswer]:
        if not self.runtime_config.batch_proxy_exam or len(questions) <= 1:
            return super().answer_exam_questions_batch(questions, retrieved_map)

        # Short-circuit questions that have zero chunks without spending tokens
        non_empty = [q for q in questions if retrieved_map.get(q.id)]
        if not non_empty:
            self.usage_tracker.record_batch_saved(len(questions))
            return [
                ProxyExamAnswer(
                    question_id=q.id,
                    answer_text="知識ノートに教わった記録がまだ1件もないため分かりません。",
                    cited_chunk_ids=[],
                    cited_facts=[],
                    knew_answer=False,
                )
                for q in questions
            ]

        blocks = []
        for q in non_empty:
            chunks = retrieved_map.get(q.id, [])
            kb_text = "\n".join(
                f"  - [ID: {c.id}] ({c.concept_tag}, 類似度 {s:.2f}): {c.fact_text}"
                for c, s in chunks
            )
            blocks.append(f"### 問題 {q.id}: {q.prompt}\n専用知識ノート:\n{kb_text}")

        sys_prompt = BATCH_PROXY_EXAM_PROMPT.format(
            student_knowledge_directive=self._student_directive()
        )
        user_prompt = "\n\n".join(blocks)
        data = self._generate_json("proxy_exam", sys_prompt, user_prompt, {"answers": []})
        self.usage_tracker.record_batch_saved(max(0, len(questions) - 1))

        ans_by_id = {
            str(a.get("question_id")): a
            for a in (data.get("answers", []) if isinstance(data.get("answers"), list) else [])
            if isinstance(a, dict)
        }

        out: list[ProxyExamAnswer] = []
        for q in questions:
            if not retrieved_map.get(q.id):
                out.append(
                    ProxyExamAnswer(
                        question_id=q.id,
                        answer_text="知識ノートに教わった記録がまだ1件もないため分かりません。",
                        cited_chunk_ids=[],
                        cited_facts=[],
                        knew_answer=False,
                    )
                )
                continue
            item = ans_by_id.get(q.id)
            if not item:
                out.append(
                    ProxyExamAnswer(
                        question_id=q.id,
                        answer_text="知識ノートから十分な根拠が見つかりませんでした。",
                        cited_chunk_ids=[],
                        cited_facts=[],
                        knew_answer=False,
                    )
                )
            else:
                out.append(
                    ProxyExamAnswer(
                        question_id=q.id,
                        answer_text=str(item.get("answer_text", "")),
                        cited_chunk_ids=[str(x) for x in item.get("cited_chunk_ids", [])],
                        cited_facts=[str(x) for x in item.get("cited_facts", [])],
                        knew_answer=bool(item.get("knew_answer", False)),
                    )
                )
        return out

    def grade_proxy_answers(
        self, unit: Unit, exam_answers: list[ProxyExamAnswer]
    ) -> dict[str, Any]:
        q_block = "\n".join(
            f"- {q.id} (満点:{q.max_score}): {q.prompt}\n  ルーブリック: {q.rubric}\n  重要概念: {', '.join(q.key_concepts)}"
            for q in unit.questions
        )
        a_block = "\n".join(
            f"- {a.question_id} (knew_answer={a.knew_answer}): {a.answer_text} [引用: {', '.join(a.cited_chunk_ids)}]"
            for a in exam_answers
        )
        sys_prompt = GRADER_PROMPT.format(
            grader_knowledge_directive=self._grader_directive()
        )
        user_prompt = f"問題とルーブリック:\n{q_block}\n\n受験AIの答案:\n{a_block}"
        fallback = {
            "question_scores": [],
            "total_score": 0,
            "max_score": sum(q.max_score for q in unit.questions),
            "summary": "採点結果の生成に失敗しました。",
        }
        return self._generate_json("grader", sys_prompt, user_prompt, fallback)

    def audit_chat_logs(
        self, unit: Unit, chat_logs: list[ChatMessage]
    ) -> dict[str, Any]:
        q_block = "\n".join(
            f"- {q.id} (満点:{q.max_score}): {q.prompt}\n  ルーブリック: {q.rubric}\n  重要概念: {', '.join(q.key_concepts)}"
            for q in unit.questions
        )
        logs_text = self._format_chat_logs(chat_logs)
        sys_prompt = AUDITOR_PROMPT.format(
            grader_knowledge_directive=self._grader_directive()
        )
        user_prompt = f"問題とルーブリック:\n{q_block}\n\n元の対話ログ:\n{logs_text}"
        fallback = {
            "question_audits": [],
            "total_score": 0,
            "max_score": sum(q.max_score for q in unit.questions),
            "audit_summary": "監査ログの生成に失敗しました。",
        }
        return self._generate_json("auditor", sys_prompt, user_prompt, fallback)

    def socrates_reply(
        self,
        unit: Unit,
        missing_concepts: list[str],
        misconceptions: list[str],
        socrates_history: list[ChatMessage],
        all_chat_logs: list[ChatMessage],
    ) -> str:
        sys_prompt = SOCRATES_PROMPT.format(
            unit_title=unit.title,
            missing_concepts=", ".join(missing_concepts) or "特になし",
            misconceptions=", ".join(misconceptions) or "特になし",
        )
        limit = self.runtime_config.max_history_turns
        user_prompt = (
            f"教え込み時の対話ログ(抜粋):\n{self._format_chat_logs(all_chat_logs, limit=limit)}\n\n"
            f"ソクラテス式対話の履歴:\n{self._format_chat_logs(socrates_history, limit=limit)}\n\n"
            "次の問いかけを返してください。"
        )
        return self._generate_text("socrates", sys_prompt, user_prompt)

    def report_coach_reply(
        self,
        unit: Unit,
        current_draft: str,
        report_history: list[ChatMessage],
        retrieved_chunks: list[tuple[KnowledgeChunk, float]],
        chat_logs: list[ChatMessage],
    ) -> str:
        kb_text = "\n".join(
            f"- [{c.concept_tag}] {c.fact_text}" for c, _ in retrieved_chunks
        ) or "(知識ノートなし)"
        limit = self.runtime_config.max_history_turns
        user_prompt = (
            f"単元: {unit.title}\nレポート課題: {unit.report_prompt}\n\n"
            f"生徒の個人知識ノート(RAG抜粋):\n{kb_text}\n\n"
            f"過去の対話ログ抜粋:\n{self._format_chat_logs(chat_logs, limit=min(8, limit))}\n\n"
            f"現在のレポート下書き:\n{current_draft or '(未記入)'}\n\n"
            f"レポート壁打ち履歴:\n{self._format_chat_logs(report_history, limit=limit)}\n\n"
            "代筆はせず、生徒自身の思考を深める助言や問いかけを返してください。"
        )
        return self._generate_text("report_coach", REPORT_COACH_PROMPT, user_prompt)

    def evaluate_report(
        self,
        unit: Unit,
        report_content: str,
        process_telemetry: dict[str, Any],
        chat_logs: list[ChatMessage],
        knowledge_chunks: list[KnowledgeChunk],
    ) -> dict[str, Any]:
        kb_text = "\n".join(
            f"- [{c.concept_tag}] {c.fact_text}" for c in knowledge_chunks
        ) or "(知識ノートなし)"
        sys_prompt = REPORT_EVAL_PROMPT.format(
            grader_knowledge_directive=self._grader_directive()
        )
        user_prompt = (
            f"単元: {unit.title}\nレポート課題: {unit.report_prompt}\n"
            f"レポート評価ルーブリック: {unit.report_rubric}\n\n"
            f"思考プロセステレメトリ: {json.dumps(process_telemetry, ensure_ascii=False)}\n"
            f"生徒の対話回数: {len([m for m in chat_logs if m.role == 'student'])}\n"
            f"生徒の知識ノート:\n{kb_text}\n\n"
            f"提出レポート本文:\n{report_content}"
        )
        fallback = {
            "content_score": 30,
            "process_score": 30,
            "total_score": 60,
            "strengths": ["レポートが提出されました。"],
            "improvements": ["詳細評価を再実行してください。"],
            "authenticity_note": "評価生成時にフォールバックを使用しました。",
            "overall_feedback": "提出ありがとうございます。",
        }
        return self._generate_json("report_eval", sys_prompt, user_prompt, fallback)
