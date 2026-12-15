from __future__ import annotations

import hashlib
import math
import re
from typing import Any

from core.ai.base import BaseAIService
from core.ai.runtime_config import AIRuntimeConfig, UsageTracker
from core.models import ChatMessage, KnowledgeChunk, ProxyExamAnswer, TestQuestion, Unit


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _extract_ngrams(text: str) -> list[str]:
    norm = re.sub(r"[\s、。,.!?！？「」『』()（）:：]+", "", _normalize_text(text))
    if not norm:
        return []
    tokens: list[str] = []
    for n in (1, 2, 3):
        if len(norm) >= n:
            for i in range(len(norm) - n + 1):
                tokens.append(norm[i : i + n])
    return tokens


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 3)


class MockAIService(BaseAIService):
    """Deterministic local AI service reflecting knowledge-level settings, embedding cache, and cost telemetry."""

    def __init__(
        self,
        embedding_dim: int = 768,
        runtime_config: AIRuntimeConfig | None = None,
        usage_tracker: UsageTracker | None = None,
    ) -> None:
        self.embedding_dim = embedding_dim
        self.runtime_config = (runtime_config or AIRuntimeConfig()).validated()
        self.usage_tracker = usage_tracker or UsageTracker()
        self._embedding_cache: dict[str, list[float]] = {}

    def _track(self, role: str, prompt_text: str, output_text: str) -> None:
        model = self.runtime_config.model_for_role(role)
        self.usage_tracker.record_llm_call(
            role=role,
            model=model,
            prompt_tokens=_approx_tokens(prompt_text),
            output_tokens=_approx_tokens(output_text),
        )

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        use_cache = self.runtime_config.enable_embedding_cache
        emb_model = self.runtime_config.embedding_model
        vectors: list[list[float]] = []
        uncached = 0
        cache_hits = 0

        for text in texts:
            key = hashlib.sha256(f"{emb_model}:{self.embedding_dim}:{text}".encode("utf-8")).hexdigest()
            if use_cache and key in self._embedding_cache:
                vectors.append(self._embedding_cache[key])
                cache_hits += 1
                continue

            uncached += 1
            vec = [0.0] * self.embedding_dim
            for tok in _extract_ngrams(text):
                digest = hashlib.sha256(tok.encode("utf-8")).digest()
                idx = int.from_bytes(digest[:4], "big") % self.embedding_dim
                sign = 1.0 if (digest[4] % 2 == 0) else -1.0
                weight = 1.0 + 0.5 * len(tok)
                vec[idx] += sign * weight
            norm = math.sqrt(sum(v * v for v in vec))
            if norm > 0:
                vec = [v / norm for v in vec]
            if use_cache:
                self._embedding_cache[key] = vec
            vectors.append(vec)

        self.usage_tracker.record_embedding(uncached, cache_hits)
        return vectors

    def student_persona_reply(
        self, unit: Unit, chat_history: list[ChatMessage]
    ) -> str:
        student_msgs = [m for m in chat_history if m.role == "student"]
        level = self.runtime_config.student_knowledge_level

        if not student_msgs:
            if level == "zero":
                reply = (
                    f"こんにちは！私は『{unit.title}』について用語も仕組みも本当に何も知らない状態（完全無知）です。"
                    "難しい言葉からではなく、一番最初の『何がどうなる話なのか』を私にも分かるように教えてもらえますか？"
                )
            elif level == "novice":
                reply = (
                    f"こんにちは！『{unit.title}』について日常常識レベルの知識しかなく、専門内容はゼロです。"
                    "まずは基礎の仕組みから教えてもらえますか？"
                )
            else:
                reply = (
                    f"こんにちは！『{unit.title}』の単語だけ少し聞いたことがありますが、仕組みや理由は分かっていません。"
                    "なぜそうなるのかから教えてもらえますか？"
                )
            self._track("student_persona", unit.title, reply)
            return reply

        last = student_msgs[-1].content
        all_text = " ".join(m.content for m in student_msgs)

        missing: list[str] = []
        for q in unit.questions:
            for concept in q.key_concepts:
                if concept.lower() not in all_text.lower() and concept not in missing:
                    missing.append(concept)

        turn_num = len(student_msgs)
        snippet = last[:36].replace("\n", " ")
        if len(last.strip()) < 25:
            reply = (
                f"「{snippet}」だけだと頭の中で映像が浮かばなくて…！"
                "『何が原因で』『どこで』『どう変化するのか』をもう少し噛み砕いて教えてくれますか？"
            )
        elif missing:
            target = missing[0]
            if level == "zero":
                reply = (
                    f"「{snippet}…」は少し分かりました！でも私は本当に知識ゼロなので、"
                    f"そもそも『{target}』という言葉や役割が分からず繋がりません。これは何をするものですか？"
                )
            else:
                prompts = [
                    f"なるほど、「{snippet}…」という流れはイメージできてきました！ちなみに『{target}』との関係や、なぜそれが必要になるのかも教えてください。",
                    f"少しずつ分かってきました。でも、『{target}』の役割がまだピンと来ていなくて…具体的にどう関わっていますか？",
                ]
                reply = prompts[turn_num % len(prompts)]
        else:
            reply = (
                f"おお、つながりが見えてきました！「{snippet}…」の全体像で一番大事な因果関係を一言でまとめるとどうなりますか？"
                "（十分教えたと感じたら『教え終わった』ボタンを押してみてください！）"
            )

        self._track("student_persona", last, reply)
        return reply

    def extract_knowledge(
        self, unit: Unit, chat_logs: list[ChatMessage]
    ) -> list[dict[str, Any]]:
        facts: list[dict[str, Any]] = []
        all_concepts: list[str] = []
        for q in unit.questions:
            for c in q.key_concepts:
                if c not in all_concepts:
                    all_concepts.append(c)

        student_text_len = 0
        for msg in chat_logs:
            if msg.role != "student":
                continue
            student_text_len += len(msg.content)
            parts = [
                p.strip()
                for p in re.split(r"[。\n!?！？]+", msg.content)
                if len(p.strip()) >= 6
            ]
            if not parts and msg.content.strip():
                parts = [msg.content.strip()]

            for part in parts:
                matched_tag = "一般理解"
                for concept in all_concepts:
                    if concept.lower() in part.lower():
                        matched_tag = concept
                        break
                facts.append(
                    {
                        "fact_text": part,
                        "concept_tag": matched_tag,
                        "source_turn_ids": [msg.id],
                    }
                )

        self._track("extractor", "x" * max(20, student_text_len), str(facts))
        return facts

    def _build_proxy_answer(
        self,
        question: TestQuestion,
        retrieved_chunks: list[tuple[KnowledgeChunk, float]],
    ) -> ProxyExamAnswer:
        if not retrieved_chunks:
            return ProxyExamAnswer(
                question_id=question.id,
                answer_text="知識ノートに教わった記録がまだないため分かりません。",
                cited_chunk_ids=[],
                cited_facts=[],
                knew_answer=False,
            )

        relevant: list[tuple[KnowledgeChunk, float]] = []
        q_concepts = [c.lower() for c in question.key_concepts]
        for chunk, sim in retrieved_chunks:
            txt_lower = chunk.fact_text.lower()
            concept_hit = any(c in txt_lower for c in q_concepts)
            if concept_hit or sim >= 0.16:
                relevant.append((chunk, sim))

        if not relevant:
            return ProxyExamAnswer(
                question_id=question.id,
                answer_text=(
                    f"知識ノートを検索しましたが、この問題（{', '.join(question.key_concepts[:3])}など）に"
                    "対応する内容をまだ教わっていないため分かりません。"
                ),
                cited_chunk_ids=[],
                cited_facts=[],
                knew_answer=False,
            )

        cited_ids = [c.id for c, _ in relevant]
        cited_facts = [c.fact_text for c, _ in relevant]
        answer_text = "生徒から教わった知識ノートによると、" + "。".join(cited_facts) + "。"
        return ProxyExamAnswer(
            question_id=question.id,
            answer_text=answer_text,
            cited_chunk_ids=cited_ids,
            cited_facts=cited_facts,
            knew_answer=True,
        )

    def answer_exam_question(
        self,
        question: TestQuestion,
        retrieved_chunks: list[tuple[KnowledgeChunk, float]],
    ) -> ProxyExamAnswer:
        ans = self._build_proxy_answer(question, retrieved_chunks)
        self._track("proxy_exam", question.prompt, ans.answer_text)
        return ans

    def answer_exam_questions_batch(
        self,
        questions: list[TestQuestion],
        retrieved_map: dict[str, list[tuple[KnowledgeChunk, float]]],
    ) -> list[ProxyExamAnswer]:
        if not self.runtime_config.batch_proxy_exam or len(questions) <= 1:
            return super().answer_exam_questions_batch(questions, retrieved_map)

        answers = [
            self._build_proxy_answer(q, retrieved_map.get(q.id, []))
            for q in questions
        ]
        # Track as a single batched LLM call when at least one question had chunks
        if any(retrieved_map.get(q.id) for q in questions):
            self._track(
                "proxy_exam",
                " ".join(q.prompt for q in questions),
                " ".join(a.answer_text for a in answers),
            )
            self.usage_tracker.record_batch_saved(len(questions) - 1)
        else:
            self.usage_tracker.record_batch_saved(len(questions))
        return answers

    @staticmethod
    def _score_text_against_question(
        text: str, question: TestQuestion
    ) -> tuple[int, list[str], list[str]]:
        lower = text.lower()
        concepts = question.key_concepts or []
        if not concepts:
            score = question.max_score if len(text.strip()) >= 20 else 0
            return score, [], []

        matched = [c for c in concepts if c.lower() in lower]
        missing = [c for c in concepts if c.lower() not in lower]
        ratio = len(matched) / len(concepts)
        score = min(question.max_score, round(question.max_score * ratio))

        misconceptions: list[str] = []
        if "酸素" in question.key_concepts and "二酸化炭素から酸素" in text:
            misconceptions.append("酸素は二酸化炭素ではなく水の分解から生じます")
        if "過学習" in question.prompt and "テスト誤差が小さく" in text:
            misconceptions.append("過学習では訓練誤差が小さくテスト誤差が大きくなります")

        return score, missing, misconceptions

    def grade_proxy_answers(
        self, unit: Unit, exam_answers: list[ProxyExamAnswer]
    ) -> dict[str, Any]:
        ans_map = {a.question_id: a for a in exam_answers}
        q_scores: list[dict[str, Any]] = []
        total = 0
        max_total = 0
        g_level = self.runtime_config.grader_knowledge_level

        for q in unit.questions:
            max_total += q.max_score
            ans = ans_map.get(q.id)
            if not ans or not ans.knew_answer:
                q_scores.append(
                    {
                        "question_id": q.id,
                        "score": 0,
                        "max_score": q.max_score,
                        "missing_concepts": list(q.key_concepts),
                        "misconceptions": [],
                        "comment": "受験AIが知識不足により解答できませんでした。",
                    }
                )
                continue

            score, missing, misconceptions = self._score_text_against_question(
                ans.answer_text, q
            )
            if g_level == "university_research" and missing and score > 0:
                score = max(0, score - 1)
            total += score
            q_scores.append(
                {
                    "question_id": q.id,
                    "score": score,
                    "max_score": q.max_score,
                    "missing_concepts": missing,
                    "misconceptions": misconceptions,
                    "comment": (
                        f"（{g_level}基準）教わった知識ノートから主要概念を引用して解答できました。"
                        if not missing
                        else f"（{g_level}基準）一部概念（{', '.join(missing)}）の言及が知識ノートから不足しています。"
                    ),
                }
            )

        res = {
            "question_scores": q_scores,
            "total_score": total,
            "max_score": max_total,
            "summary": f"受験AIの代理テスト採点結果({g_level}): {total}/{max_total}点",
        }
        self._track("grader", unit.title + " " + " ".join(a.answer_text for a in exam_answers), str(res))
        return res

    def audit_chat_logs(
        self, unit: Unit, chat_logs: list[ChatMessage]
    ) -> dict[str, Any]:
        student_msgs = [m for m in chat_logs if m.role == "student"]
        full_student_text = "\n".join(m.content for m in student_msgs)

        audits: list[dict[str, Any]] = []
        total = 0
        max_total = 0

        for q in unit.questions:
            max_total += q.max_score
            score, missing, misconceptions = self._score_text_against_question(
                full_student_text, q
            )
            total += score
            quotes = [
                m.content[:60]
                for m in student_msgs
                if any(c.lower() in m.content.lower() for c in q.key_concepts)
            ][:2]
            audits.append(
                {
                    "question_id": q.id,
                    "score": score,
                    "max_score": q.max_score,
                    "evidence_quotes": quotes,
                    "extraction_omissions": [],
                    "false_positives": [],
                    "missing_concepts": missing,
                    "misconceptions": misconceptions,
                    "comment": (
                        "元の対話ログ上でも説明が確認できました。"
                        if quotes
                        else "元の対話ログにこの設問の根拠説明がまだ見当たりません。"
                    ),
                }
            )

        res = {
            "question_audits": audits,
            "total_score": total,
            "max_score": max_total,
            "audit_summary": f"ログ直接監査スコア: {total}/{max_total}点",
        }
        self._track("auditor", full_student_text or unit.title, str(res))
        return res

    def socrates_reply(
        self,
        unit: Unit,
        missing_concepts: list[str],
        misconceptions: list[str],
        socrates_history: list[ChatMessage],
        all_chat_logs: list[ChatMessage],
    ) -> str:
        socrates_student_text = " ".join(
            m.content for m in socrates_history if m.role == "student"
        ).lower()
        remaining = [
            c for c in missing_concepts if c.lower() not in socrates_student_text
        ]

        if not socrates_history:
            if not missing_concepts and not misconceptions:
                reply = (
                    "素晴らしいです！前回の代理テストでは主要な概念がすべて網羅されていました。"
                    "さらに理解を深めるため、『一番核心となる因果関係』をあなた自身の言葉で一言に凝縮するとどう表現できますか？"
                )
            else:
                first_gap = missing_concepts[0] if missing_concepts else misconceptions[0]
                reply = (
                    f"先ほどの代理テストでは、あなたのAIが『{first_gap}』に関わる問いで立ち止まってしまいました。"
                    f"答えを覚える前に一緒に考えてみましょう。そもそも『{first_gap}』はこの単元の中でどんな役割を果たしていると思いますか？"
                )
        elif misconceptions and len(socrates_history) <= 2:
            reply = (
                f"なるほど、面白い視点ですね！ただ、先ほどの『{misconceptions[0]}』という点についてもう一度立ち止まってみると、"
                "前後の物質や原因と結果のつながりはどう説明できそうでしょうか？"
            )
        elif remaining:
            next_c = remaining[0]
            reply = (
                f"良い言語化ですね！その調子です。では、それと関連して『{next_c}』についてはどうでしょうか？"
                "もしそれが無かったとしたら、全体の仕組みはどう破綻してしまうと思いますか？"
            )
        else:
            reply = (
                "素晴らしいです！不足していた重要な視点を自分の言葉でしっかり補えましたね。"
                "右下の『補完内容を反映してAIに再テストを受けさせる』ボタンを押して、あなたのAIが今度はテストに合格できるか確かめてみましょう！"
            )

        self._track("socrates", unit.title + socrates_student_text, reply)
        return reply

    def report_coach_reply(
        self,
        unit: Unit,
        current_draft: str,
        report_history: list[ChatMessage],
        retrieved_chunks: list[tuple[KnowledgeChunk, float]],
        chat_logs: list[ChatMessage],
    ) -> str:
        last_q = ""
        for msg in reversed(report_history):
            if msg.role == "student":
                last_q = msg.content
                break

        if retrieved_chunks:
            top_fact = retrieved_chunks[0][0].fact_text[:50]
            anchor = f"あなたの知識ノートには「{top_fact}…」という記録が残っています。"
        else:
            anchor = "これまでの対話ログを踏まえて考えてみましょう。"

        draft_len = len((current_draft or "").strip())
        if draft_len < 60:
            reply = (
                f"{anchor}\n代筆はできませんが、構成のヒントとして『まず単元の全体像を述べ、次に自分の対話で気づいた難所（なぜそうなるか）を根拠にする』と"
                "あなたらしいレポートになります。いま書こうとしている主張の核を一文で言うと何ですか？"
            )
        else:
            reply = (
                f"「{last_q[:30]}…」という点についてですね。{anchor}\n"
                "現在の下書きの主張はとても良い方向ですが、『なぜその仕組みが必要なのか』という因果関係に、"
                "ソクラテス式問答であなたが言語化したポイントを1つ繋げてみるとさらに説得力が増しますよ。"
            )
        self._track("report_coach", last_q + current_draft[:120], reply)
        return reply

    def evaluate_report(
        self,
        unit: Unit,
        report_content: str,
        process_telemetry: dict[str, Any],
        chat_logs: list[ChatMessage],
        knowledge_chunks: list[KnowledgeChunk],
    ) -> dict[str, Any]:
        all_concepts: list[str] = []
        for q in unit.questions:
            for c in q.key_concepts:
                if c not in all_concepts:
                    all_concepts.append(c)

        lower = report_content.lower()
        hit_concepts = [c for c in all_concepts if c.lower() in lower]
        concept_ratio = len(hit_concepts) / max(1, len(all_concepts))
        length_bonus = min(1.0, len(report_content.strip()) / 250.0)
        content_score = min(50, round(50 * (0.7 * concept_ratio + 0.3 * length_bonus)))

        student_turns = len([m for m in chat_logs if m.role == "student"])
        paste_count = int(process_telemetry.get("paste_count", 0))
        pasted_chars = int(process_telemetry.get("pasted_chars", 0))
        total_chars = max(1, len(report_content))
        paste_ratio = min(1.0, pasted_chars / total_chars)
        elapsed_sec = int(process_telemetry.get("elapsed_seconds", 0))

        engagement_pts = min(30, student_turns * 6 + min(10, len(knowledge_chunks) * 2))
        typing_pts = max(0, round(20 * (1.0 - 0.8 * paste_ratio)))
        if elapsed_sec < 10 and len(report_content) > 200:
            typing_pts = max(0, typing_pts - 10)
        process_score = min(50, engagement_pts + typing_pts)

        total_score = content_score + process_score
        strengths = []
        if hit_concepts:
            strengths.append(f"主要概念（{', '.join(hit_concepts[:5])}）が論理に組み込まれています。")
        if student_turns >= 2:
            strengths.append(f"事前の教え込み・問答（計{student_turns}回の発言）からの思考の積み上げが確認できます。")

        improvements = []
        missing = [c for c in all_concepts if c not in hit_concepts]
        if missing:
            improvements.append(f"以下の視点を補強するとさらに良くなります: {', '.join(missing[:4])}")
        if paste_ratio > 0.4 or paste_count >= 3:
            improvements.append(
                f"外部からの貼り付け比率が高め（約{int(paste_ratio * 100)}%、{paste_count}回）です。自分の言葉での言い換えを増やしましょう。"
            )

        res = {
            "content_score": content_score,
            "process_score": process_score,
            "total_score": total_score,
            "strengths": strengths or ["自分の言葉でまとめようとする姿勢が見られます。"],
            "improvements": improvements or ["構成・プロセスともに非常に充実しています。"],
            "authenticity_note": (
                f"事前対話{student_turns}ターン・知識ノート{len(knowledge_chunks)}件・"
                f"貼り付け比率{int(paste_ratio * 100)}%をもとに思考プロセス整合性を評価しました。"
            ),
            "overall_feedback": (
                f"内容達成度 {content_score}/50点、思考プロセス真正性 {process_score}/50点（合計 {total_score}/100点）です。"
            ),
        }
        self._track("report_eval", report_content, str(res))
        return res
