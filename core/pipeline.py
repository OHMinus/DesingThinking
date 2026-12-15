from __future__ import annotations

import uuid
from typing import Any

from core.ai.base import BaseAIService
from core.models import (
    ChatMessage,
    EvaluationRecord,
    KnowledgeChunk,
    LearningSession,
    ProxyExamAnswer,
    ReportSubmission,
    Unit,
)
from core.rag.student_rag import StudentRAGManager
from core.storage.base import BaseRepository


class LearningPipeline:
    """Orchestrates Phases 1–6 from Proto type.md with strict per-student RAG isolation."""

    def __init__(
        self,
        repo: BaseRepository,
        ai_service: BaseAIService,
        rag_manager: StudentRAGManager,
    ) -> None:
        self.repo = repo
        self.ai = ai_service
        self.rag = rag_manager

    def _require_unit(self, unit_id: str) -> Unit:
        unit = self.repo.get_unit(unit_id)
        if not unit:
            raise ValueError(f"Unit not found: {unit_id}")
        return unit

    # --- Phase 1: Teaching Dialogue ---
    def teach_turn(
        self, student_id: str, unit_id: str, student_message: str, student_name: str = ""
    ) -> dict[str, Any]:
        unit = self._require_unit(unit_id)
        session = self.repo.get_or_create_session(student_id, unit_id, student_name)

        user_msg = ChatMessage(
            id=f"msg_{uuid.uuid4().hex[:10]}",
            student_id=student_id,
            unit_id=unit_id,
            phase="teach",
            role="student",
            content=student_message.strip(),
        )
        self.repo.add_chat_message(user_msg)

        teach_history = self.repo.get_chat_logs(student_id, unit_id, phase="teach")
        reply_text = self.ai.student_persona_reply(unit, teach_history)

        ai_msg = ChatMessage(
            id=f"msg_{uuid.uuid4().hex[:10]}",
            student_id=student_id,
            unit_id=unit_id,
            phase="teach",
            role="ai",
            content=reply_text,
        )
        self.repo.add_chat_message(ai_msg)

        if session.current_phase == "teach":
            self.repo.update_session(session)

        return {
            "student_message": user_msg.to_dict(),
            "ai_message": ai_msg.to_dict(),
            "turn_count": len([m for m in teach_history if m.role == "student"]),
        }

    # --- Phase 2 & Phase 3: Knowledge Extraction -> Per-Student RAG -> Proxy Exam -> Failsafe Double-Check ---
    @staticmethod
    def reconcile_evaluations(
        unit: Unit,
        grader_result: dict[str, Any],
        auditor_result: dict[str, Any],
    ) -> dict[str, Any]:
        """Solution ⑤: Reconcile Solution ④-A (Proxy Answer Grader) and Solution ④-B (Failsafe Log Auditor)."""
        grader_map = {
            str(item.get("question_id")): item
            for item in grader_result.get("question_scores", [])
        }
        auditor_map = {
            str(item.get("question_id")): item
            for item in auditor_result.get("question_audits", [])
        }

        per_question: list[dict[str, Any]] = []
        discrepancy_alerts: list[dict[str, Any]] = []
        missing_concepts_set: list[str] = []
        misconceptions_set: list[str] = []
        confirmed_total = 0
        max_total = 0

        # Short-circuit when Solution ④-B was skipped (cost-saving smart/off mode)
        if auditor_result.get("skipped"):
            for q in unit.questions:
                max_total += q.max_score
                g = grader_map.get(q.id, {})
                score_a = max(0, min(q.max_score, int(g.get("score", 0))))
                confirmed_total += score_a

                q_missing = list(dict.fromkeys(list(g.get("missing_concepts", []))))
                if score_a >= q.max_score:
                    q_missing = []
                for mc in q_missing:
                    if mc and mc not in missing_concepts_set:
                        missing_concepts_set.append(mc)

                q_mis = list(dict.fromkeys(list(g.get("misconceptions", []))))
                for mis in q_mis:
                    if mis and mis not in misconceptions_set:
                        misconceptions_set.append(mis)

                per_question.append(
                    {
                        "question_id": q.id,
                        "confirmed_score": score_a,
                        "score_grader_a": score_a,
                        "score_auditor_b": None,
                        "max_score": q.max_score,
                        "missing_concepts": q_missing,
                        "misconceptions": q_mis,
                        "grader_comment": g.get("comment", ""),
                        "auditor_comment": auditor_result.get("skip_reason", "スマート監査により省略"),
                    }
                )
            return {
                "per_question": per_question,
                "confirmed_score": confirmed_total,
                "max_score": max_total,
                "missing_concepts": missing_concepts_set,
                "misconceptions": misconceptions_set,
                "discrepancy_alerts": [],
                "audit_skipped": True,
                "audit_skip_reason": auditor_result.get("skip_reason", ""),
                "summary": (
                    f"確定理解度スコア: {confirmed_total}/{max_total}点 "
                    f"（ログ監査④-B省略: {auditor_result.get('skip_reason', '')}）"
                ),
            }

        for q in unit.questions:
            max_total += q.max_score
            g = grader_map.get(q.id, {})
            a = auditor_map.get(q.id, {})

            score_a = int(g.get("score", 0))
            score_b = int(a.get("score", 0))
            diff = abs(score_a - score_b)
            threshold = max(2, int(round(q.max_score * 0.3)))

            omissions = list(a.get("extraction_omissions", []))
            false_pos = list(a.get("false_positives", []))

            if diff >= threshold or omissions or false_pos:
                if score_b > score_a or omissions:
                    reason = "抽出漏れまたは受験AIの参照不足の可能性（元の対話ログの方が高評価）"
                elif score_a > score_b or false_pos:
                    reason = "偽陽性・AIによる過剰補完の疑い（元の対話ログでの根拠が不十分）"
                else:
                    reason = "答案採点(④-A)とログ監査(④-B)のスコア乖離"

                discrepancy_alerts.append(
                    {
                        "question_id": q.id,
                        "question_prompt": q.prompt,
                        "score_grader_a": score_a,
                        "score_auditor_b": score_b,
                        "max_score": q.max_score,
                        "reason": reason,
                        "extraction_omissions": omissions,
                        "false_positives": false_pos,
                    }
                )

            # Conservative confirmed score: weighted reconciliation favoring raw log audit if omission occurred,
            # or capping against auditor if false positive suspected.
            if score_a > score_b and diff >= threshold:
                confirmed_q = round((score_a + score_b * 2) / 3)
            elif score_b > score_a and omissions:
                confirmed_q = round((score_a + score_b) / 2)
            else:
                confirmed_q = round((score_a + score_b) / 2)
            confirmed_q = max(0, min(q.max_score, confirmed_q))
            confirmed_total += confirmed_q

            q_missing = list(
                dict.fromkeys(
                    list(g.get("missing_concepts", []))
                    + list(a.get("missing_concepts", []))
                )
            )
            # Keep concepts still missing in auditor or grader when score isn't full
            if confirmed_q >= q.max_score:
                q_missing = []
            for mc in q_missing:
                if mc and mc not in missing_concepts_set:
                    missing_concepts_set.append(mc)

            q_mis = list(
                dict.fromkeys(
                    list(g.get("misconceptions", []))
                    + list(a.get("misconceptions", []))
                )
            )
            for mis in q_mis:
                if mis and mis not in misconceptions_set:
                    misconceptions_set.append(mis)

            per_question.append(
                {
                    "question_id": q.id,
                    "confirmed_score": confirmed_q,
                    "score_grader_a": score_a,
                    "score_auditor_b": score_b,
                    "max_score": q.max_score,
                    "missing_concepts": q_missing,
                    "misconceptions": q_mis,
                    "grader_comment": g.get("comment", ""),
                    "auditor_comment": a.get("comment", ""),
                }
            )

        return {
            "per_question": per_question,
            "confirmed_score": confirmed_total,
            "max_score": max_total,
            "missing_concepts": missing_concepts_set,
            "misconceptions": misconceptions_set,
            "discrepancy_alerts": discrepancy_alerts,
            "summary": (
                f"確定理解度スコア: {confirmed_total}/{max_total}点 "
                f"（差異アラート: {len(discrepancy_alerts)}件）"
            ),
        }

    def _should_run_failsafe_audit(
        self,
        unit: Unit,
        learning_logs: list[ChatMessage],
        grader_result: dict[str, Any],
    ) -> tuple[bool, str]:
        mode = getattr(self.ai.runtime_config, "failsafe_audit_mode", "smart")
        if mode == "always":
            return True, "常時二重監査モード"
        if mode == "off":
            return False, "監査オフ（最安モード）"

        # Smart mode: trigger ④-B only when anomaly signals suggest false positive, omission, or misconception
        student_msgs = [m for m in learning_logs if m.role == "student"]
        total_chars = sum(len(m.content.strip()) for m in student_msgs)
        max_total = max(1, sum(q.max_score for q in unit.questions))
        score_a = int(grader_result.get("total_score", 0))
        ratio_a = score_a / max_total

        if ratio_a >= 0.7 and (total_chars < 40 or len(student_msgs) < 2):
            return True, "スマート監査発動: 発言量が少ないにもかかわらず高得点（偽陽性の疑い）"
        if ratio_a <= 0.4 and total_chars >= 120:
            return True, "スマート監査発動: 十分な説明量があるにもかかわらず低得点（抽出漏れの疑い）"

        has_misconception = any(
            item.get("misconceptions")
            for item in grader_result.get("question_scores", [])
        )
        if has_misconception:
            return True, "スマート監査発動: 誤概念の検知に伴うログ照合"

        return False, "スマート監査: ④-A採点結果と対話量に異常乖離なしのため④-B省略"

    def run_proxy_exam_and_evaluation(
        self, student_id: str, unit_id: str, student_name: str = ""
    ) -> dict[str, Any]:
        unit = self._require_unit(unit_id)
        session = self.repo.get_or_create_session(student_id, unit_id, student_name)
        attempt_no = session.attempt_count + 1

        # Include both Phase 1 (teach) and Phase 5 (socrates) student explanations
        all_logs = self.repo.get_chat_logs(student_id, unit_id)
        learning_logs = [m for m in all_logs if m.phase in {"teach", "socrates"}]

        # Solution ②: Extract facts strictly taught by this student
        extracted_facts = self.ai.extract_knowledge(unit, learning_logs)

        # Build isolated per-student RAG vector store for this attempt
        chunks = self.rag.build_student_knowledge_base(
            student_id=student_id,
            unit_id=unit_id,
            attempt_no=attempt_no,
            extracted_facts=extracted_facts,
        )

        # Batch-embed all question queries once, then search strictly inside THIS student's RAG
        query_map = {
            q.id: f"{q.prompt} {' '.join(q.key_concepts)}"
            for q in unit.questions
        }
        retrieved_map = self.rag.retrieve_batch(
            student_id=student_id,
            unit_id=unit_id,
            queries=query_map,
            top_k=5,
            attempt_no=attempt_no,
        )
        retrieval_debug: dict[str, list[dict[str, Any]]] = {
            q.id: [
                {
                    "chunk_id": c.id,
                    "fact_text": c.fact_text,
                    "concept_tag": c.concept_tag,
                    "similarity": round(score, 4),
                }
                for c, score in retrieved_map.get(q.id, [])
            ]
            for q in unit.questions
        }

        # Solution ③: Proxy exam AI answers strictly from THIS student's RAG (batched when enabled)
        exam_answers = self.ai.answer_exam_questions_batch(unit.questions, retrieved_map)

        # Solution ④-A (always) & Solution ④-B (controlled by failsafe_audit_mode)
        grader_result = self.ai.grade_proxy_answers(unit, exam_answers)
        run_audit, audit_reason = self._should_run_failsafe_audit(
            unit, learning_logs, grader_result
        )
        if run_audit:
            auditor_result = self.ai.audit_chat_logs(unit, learning_logs)
            auditor_result["skipped"] = False
            auditor_result["trigger_reason"] = audit_reason
        else:
            self.ai.usage_tracker.record_auditor_skip()
            auditor_result = {
                "skipped": True,
                "skip_reason": audit_reason,
                "question_audits": [],
                "total_score": None,
                "max_score": sum(q.max_score for q in unit.questions),
                "audit_summary": f"省略 ({audit_reason})",
            }

        # Solution ⑤: Reconcile
        merged_result = self.reconcile_evaluations(unit, grader_result, auditor_result)
        rt_cfg = self.ai.runtime_config
        merged_result["ai_config_snapshot"] = {
            "model_student_persona": rt_cfg.model_student_persona,
            "model_proxy_exam": rt_cfg.model_proxy_exam,
            "model_grader": rt_cfg.model_grader,
            "model_auditor": rt_cfg.model_auditor,
            "student_knowledge_level": rt_cfg.student_knowledge_level,
            "grader_knowledge_level": rt_cfg.grader_knowledge_level,
            "failsafe_audit_mode": rt_cfg.failsafe_audit_mode,
        }

        record = EvaluationRecord(
            attempt_no=attempt_no,
            student_id=student_id,
            unit_id=unit_id,
            exam_answers=exam_answers,
            grader_result=grader_result,
            auditor_result=auditor_result,
            merged_result=merged_result,
            confirmed_score=merged_result["confirmed_score"],
            max_score=merged_result["max_score"],
            missing_concepts=merged_result["missing_concepts"],
            misconceptions=merged_result["misconceptions"],
            discrepancy_alerts=merged_result["discrepancy_alerts"],
        )
        self.repo.save_evaluation(record)

        session.attempt_count = attempt_no
        session.current_phase = "socrates" if merged_result["missing_concepts"] else "report"
        self.repo.update_session(session)

        return {
            "attempt_no": attempt_no,
            "knowledge_chunks": [c.to_dict(include_embedding=False) for c in chunks],
            "retrieval_debug": retrieval_debug,
            "evaluation": record.to_dict(),
        }

    # --- Phase 5: Socratic Follow-up ---
    def socrates_turn(
        self,
        student_id: str,
        unit_id: str,
        student_message: str | None = None,
        start: bool = False,
    ) -> dict[str, Any]:
        unit = self._require_unit(unit_id)
        session = self.repo.get_or_create_session(student_id, unit_id)
        latest_eval = self.repo.get_latest_evaluation(student_id, unit_id)

        missing_concepts = latest_eval.missing_concepts if latest_eval else []
        misconceptions = latest_eval.misconceptions if latest_eval else []

        user_msg_dict = None
        if student_message and student_message.strip():
            user_msg = ChatMessage(
                id=f"msg_{uuid.uuid4().hex[:10]}",
                student_id=student_id,
                unit_id=unit_id,
                phase="socrates",
                role="student",
                content=student_message.strip(),
            )
            self.repo.add_chat_message(user_msg)
            user_msg_dict = user_msg.to_dict()

        socrates_history = self.repo.get_chat_logs(
            student_id, unit_id, phase="socrates"
        )
        if start and socrates_history and not student_message:
            return {
                "student_message": None,
                "ai_message": socrates_history[-1].to_dict(),
                "history": [m.to_dict() for m in socrates_history],
            }

        all_logs = self.repo.get_chat_logs(student_id, unit_id)
        reply = self.ai.socrates_reply(
            unit=unit,
            missing_concepts=missing_concepts,
            misconceptions=misconceptions,
            socrates_history=socrates_history,
            all_chat_logs=all_logs,
        )
        ai_msg = ChatMessage(
            id=f"msg_{uuid.uuid4().hex[:10]}",
            student_id=student_id,
            unit_id=unit_id,
            phase="socrates",
            role="ai",
            content=reply,
        )
        self.repo.add_chat_message(ai_msg)

        session.current_phase = "socrates"
        self.repo.update_session(session)

        return {
            "student_message": user_msg_dict,
            "ai_message": ai_msg.to_dict(),
            "missing_concepts": missing_concepts,
            "misconceptions": misconceptions,
        }

    # --- Phase 6: Controlled Final Report ---
    def report_coach_turn(
        self,
        student_id: str,
        unit_id: str,
        student_message: str,
        current_draft: str = "",
    ) -> dict[str, Any]:
        unit = self._require_unit(unit_id)
        session = self.repo.get_or_create_session(student_id, unit_id)

        user_msg = ChatMessage(
            id=f"msg_{uuid.uuid4().hex[:10]}",
            student_id=student_id,
            unit_id=unit_id,
            phase="report",
            role="student",
            content=student_message.strip(),
        )
        self.repo.add_chat_message(user_msg)

        retrieved = self.rag.retrieve(
            student_id=student_id,
            unit_id=unit_id,
            query_text=f"{student_message} {current_draft[:200]}",
            top_k=5,
        )
        report_history = self.repo.get_chat_logs(student_id, unit_id, phase="report")
        all_logs = self.repo.get_chat_logs(student_id, unit_id)

        reply = self.ai.report_coach_reply(
            unit=unit,
            current_draft=current_draft,
            report_history=report_history,
            retrieved_chunks=retrieved,
            chat_logs=all_logs,
        )
        ai_msg = ChatMessage(
            id=f"msg_{uuid.uuid4().hex[:10]}",
            student_id=student_id,
            unit_id=unit_id,
            phase="report",
            role="ai",
            content=reply,
        )
        self.repo.add_chat_message(ai_msg)

        if current_draft is not None:
            session.report_draft = current_draft
            session.current_phase = "report"
            self.repo.update_session(session)

        return {
            "student_message": user_msg.to_dict(),
            "ai_message": ai_msg.to_dict(),
            "referenced_chunks": [
                {
                    "chunk_id": c.id,
                    "fact_text": c.fact_text,
                    "concept_tag": c.concept_tag,
                    "similarity": round(score, 4),
                }
                for c, score in retrieved
            ],
        }

    def save_report_draft(
        self,
        student_id: str,
        unit_id: str,
        content: str,
        process_telemetry: dict[str, Any],
    ) -> LearningSession:
        session = self.repo.get_or_create_session(student_id, unit_id)
        session.report_draft = content
        session.report_telemetry = process_telemetry
        self.repo.update_session(session)
        return session

    def submit_and_evaluate_report(
        self,
        student_id: str,
        unit_id: str,
        content: str,
        process_telemetry: dict[str, Any],
    ) -> ReportSubmission:
        unit = self._require_unit(unit_id)
        session = self.repo.get_or_create_session(student_id, unit_id)
        all_logs = self.repo.get_chat_logs(student_id, unit_id)
        chunks = self.repo.get_knowledge_chunks(student_id, unit_id)

        eval_result = self.ai.evaluate_report(
            unit=unit,
            report_content=content,
            process_telemetry=process_telemetry,
            chat_logs=all_logs,
            knowledge_chunks=chunks,
        )

        report = ReportSubmission(
            id=f"rep_{uuid.uuid4().hex[:10]}",
            student_id=student_id,
            unit_id=unit_id,
            content=content,
            process_telemetry=process_telemetry,
            evaluation=eval_result,
        )
        self.repo.save_report(report)

        session.report_draft = content
        session.report_telemetry = process_telemetry
        session.current_phase = "completed"
        self.repo.update_session(session)

        return report
