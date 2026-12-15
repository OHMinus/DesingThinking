from __future__ import annotations

import uuid
from typing import Any

from core.models import KnowledgeChunk
from core.storage.base import BaseRepository


class StudentRAGManager:
    """Builds and queries a strictly per-student, per-unit RAG knowledge store."""

    def __init__(self, repo: BaseRepository, ai_service: Any) -> None:
        self.repo = repo
        self.ai_service = ai_service

    def build_student_knowledge_base(
        self,
        student_id: str,
        unit_id: str,
        attempt_no: int,
        extracted_facts: list[dict[str, Any]],
    ) -> list[KnowledgeChunk]:
        """Embed extracted student-taught facts and store them isolated under (student_id, unit_id, attempt_no)."""
        cleaned = [
            f for f in extracted_facts if str(f.get("fact_text", "")).strip()
        ]
        if not cleaned:
            self.repo.replace_knowledge_chunks(student_id, unit_id, attempt_no, [])
            return []

        texts = [str(f["fact_text"]).strip() for f in cleaned]
        embeddings = self.ai_service.embed_texts(texts)

        chunks: list[KnowledgeChunk] = []
        for idx, fact in enumerate(cleaned):
            emb = embeddings[idx] if idx < len(embeddings) else []
            chunks.append(
                KnowledgeChunk(
                    id=f"chk_{attempt_no}_{idx+1}_{uuid.uuid4().hex[:8]}",
                    student_id=student_id,
                    unit_id=unit_id,
                    attempt_no=attempt_no,
                    fact_text=str(fact["fact_text"]).strip(),
                    concept_tag=str(fact.get("concept_tag", "一般")).strip() or "一般",
                    source_turn_ids=[str(t) for t in fact.get("source_turn_ids", [])],
                    embedding=emb,
                )
            )

        self.repo.replace_knowledge_chunks(student_id, unit_id, attempt_no, chunks)
        return chunks

    def retrieve(
        self,
        student_id: str,
        unit_id: str,
        query_text: str,
        top_k: int = 5,
        attempt_no: int | None = None,
    ) -> list[tuple[KnowledgeChunk, float]]:
        """Retrieve relevant knowledge chunks exclusively from the specified student's RAG."""
        if not query_text.strip():
            return []
        query_vectors = self.ai_service.embed_texts([query_text])
        if not query_vectors:
            return []
        return self.repo.vector_search_chunks(
            student_id=student_id,
            unit_id=unit_id,
            query_embedding=query_vectors[0],
            top_k=top_k,
            attempt_no=attempt_no,
        )

    def retrieve_batch(
        self,
        student_id: str,
        unit_id: str,
        queries: dict[str, str],
        top_k: int = 5,
        attempt_no: int | None = None,
    ) -> dict[str, list[tuple[KnowledgeChunk, float]]]:
        """Embed multiple queries in one batch call, then search strictly inside this student's RAG."""
        keys = [k for k, q in queries.items() if q and q.strip()]
        if not keys:
            return {k: [] for k in queries}
        vectors = self.ai_service.embed_texts([queries[k] for k in keys])
        results: dict[str, list[tuple[KnowledgeChunk, float]]] = {k: [] for k in queries}
        for idx, key in enumerate(keys):
            vec = vectors[idx] if idx < len(vectors) else []
            if vec:
                results[key] = self.repo.vector_search_chunks(
                    student_id=student_id,
                    unit_id=unit_id,
                    query_embedding=vec,
                    top_k=top_k,
                    attempt_no=attempt_no,
                )
        return results
