"""
HiringWala Semantic Matching Service.
Calculates cosine similarity between compatible resume and job section embeddings.
Performs relevance-filtered section comparisons (skills, experience, projects, education, certifications),
generates explainable section scores and evidence summaries, and caches results in Redis.
"""

import hashlib
import json
import logging
import math
import uuid
from typing import Any, Optional
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.redis import redis_manager
from app.db.models.embedding import ResumeSectionEmbedding, JobSectionEmbedding, EmbeddingJob
from app.db.models.resume import Resume
from app.services.cache_service import cache_service
from app.services.consent import ConsentService

logger = logging.getLogger("hiringwala.semantic_matching")
settings = get_settings()


class SemanticMatchingError(Exception):
    """Base exception for semantic matching failures."""
    pass


class IncompatibleEmbeddingModelError(SemanticMatchingError):
    """Raised when comparing embeddings from different models or dimensions."""
    pass


def compute_vector_cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Calculates cosine similarity between two dense float vectors.
    Returns a float in range [-1.0, 1.0].
    """
    if not vec_a or not vec_b:
        return 0.0
    if len(vec_a) != len(vec_b):
        raise IncompatibleEmbeddingModelError(
            f"Cannot calculate cosine similarity: vector dimension mismatch ({len(vec_a)} vs {len(vec_b)})."
        )

    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))

    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0

    sim = dot / (norm_a * norm_b)
    return max(-1.0, min(1.0, sim))


def rescale_cosine_to_score(raw_cosine: float) -> float:
    """Calibrates raw cosine similarity [0.25, 0.85] into a human-readable 0-100 score.
    Raw Gemini embeddings typically show high discriminative spread in the 0.35-0.85 band.
    """
    # Clamp below baseline
    if raw_cosine <= 0.20:
        return round(max(0.0, raw_cosine * 100), 1)

    # Linear normalization over discriminative band [0.20, 0.85] -> [20.0, 98.0]
    normalized = max(0.0, min(1.0, (raw_cosine - 0.20) / (0.85 - 0.20)))
    scaled = 20.0 + (normalized * 78.0)
    return round(scaled, 1)


class SemanticMatchingService:
    """Service to evaluate section-level semantic compatibility between resumes and jobs."""

    def __init__(self):
        self._settings = get_settings()

    async def _get_cached_match(self, cache_key: str) -> Optional[dict[str, Any]]:
        """Retrieves cached semantic match from Redis."""
        client = redis_manager.get_client()
        if client is None or not redis_manager.is_connected:
            return None
        try:
            raw = await client.get(cache_key)
            if raw:
                return json.loads(raw)
        except Exception as exc:
            logger.debug("Redis cache lookup failed: %s", type(exc).__name__)
        return None

    async def _cache_match(self, cache_key: str, data: dict[str, Any], ttl: int = 86400) -> None:
        """Stores semantic match in Redis with 24-hour TTL."""
        client = redis_manager.get_client()
        if client is None or not redis_manager.is_connected:
            return
        try:
            await client.set(cache_key, json.dumps(data), ex=ttl)
        except Exception as exc:
            logger.debug("Redis cache store failed: %s", type(exc).__name__)

    async def invalidate_resume_cache(self, resume_id: uuid.UUID) -> None:
        """Invalidates all cached semantic matches for a resume."""
        await cache_service.delete_pattern_with_status(f"sem_match:{resume_id}:*")

    async def invalidate_job_cache(self, job_id: uuid.UUID) -> None:
        """Invalidates all cached semantic matches for a job."""
        await cache_service.delete_pattern_with_status(f"sem_match:*:{job_id}:*")

    def _get_embedding_status(self, db: Session, target_type: str, target_id: uuid.UUID) -> str:
        """Checks the durable status of embeddings for a target."""
        job = (
            db.query(EmbeddingJob)
            .filter(EmbeddingJob.target_type == target_type, EmbeddingJob.target_id == target_id)
            .order_by(EmbeddingJob.updated_at.desc(), EmbeddingJob.created_at.desc())
            .populate_existing()
            .first()
        )
        if not job:
            return "unavailable"
        return job.job_status

    async def match_resume_to_job(
        self,
        db: Session,
        resume_id: uuid.UUID,
        job_id: uuid.UUID,
        model_name: Optional[str] = None,
        dimensions: Optional[int] = None,
    ) -> dict[str, Any]:
        """Calculates explainable section-level semantic match between a resume and a job.
        Enforces active candidate v2.1 Gemini consent before reading DB embeddings or Redis cache.
        Comparisons performed:
        - Skills: resume['skills'] <-> job['required_skills']
        - Experience: resume['experience'] <-> job['responsibilities']
        - Projects: resume['projects'] <-> job['responsibilities']
        - Education: resume['education'] <-> job['education']
        - Certifications: resume['certifications'] <-> job['preferred_skills']
        """
        model = model_name or self._settings.embedding_model
        dim = dimensions or self._settings.embedding_dimensions

        # 0. Verify resume existence and active candidate v2.1 Gemini consent BEFORE any vector or cache read
        resume = db.query(Resume).filter(Resume.id == resume_id).populate_existing().first()
        if not resume:
            return {
                "semantic_score": 0.0,
                "raw_cosine_similarity": 0.0,
                "section_scores": {},
                "evidence_sections": [],
                "embedding_status": "unavailable",
                "model_name": model,
                "dimensions": dim,
                "explanation": "Semantic matching unavailable: Resume embeddings (0), Job embeddings (0).",
            }

        consent_ok, _ = ConsentService.check_consent_with_reason(
            db,
            resume.candidate_id,
            provider="gemini",
        )
        if not consent_ok:
            return {
                "semantic_score": 0.0,
                "raw_cosine_similarity": 0.0,
                "section_scores": {},
                "evidence_sections": [],
                "embedding_status": "unavailable",
                "model_name": model,
                "dimensions": dim,
                "explanation": "Semantic matching unavailable: Candidate third-party AI consent is not active.",
            }

        # 1. Fetch section embeddings
        resume_embs = (
            db.query(ResumeSectionEmbedding)
            .filter(
                ResumeSectionEmbedding.resume_id == resume_id,
                ResumeSectionEmbedding.model_name == model,
                ResumeSectionEmbedding.dimensions == dim,
            )
            .populate_existing()
            .all()
        )

        job_embs = (
            db.query(JobSectionEmbedding)
            .filter(
                JobSectionEmbedding.job_id == job_id,
                JobSectionEmbedding.model_name == model,
                JobSectionEmbedding.dimensions == dim,
            )
            .populate_existing()
            .all()
        )

        # Check statuses
        resume_status = self._get_embedding_status(db, "resume", resume_id)
        job_status = self._get_embedding_status(db, "job", job_id)

        if not resume_embs or not job_embs:
            overall_status = "pending" if (resume_status == "processing" or job_status == "processing") else "unavailable"
            return {
                "semantic_score": 0.0,
                "raw_cosine_similarity": 0.0,
                "section_scores": {},
                "evidence_sections": [],
                "embedding_status": overall_status,
                "model_name": model,
                "dimensions": dim,
                "explanation": f"Semantic matching unavailable: Resume embeddings ({len(resume_embs)}), Job embeddings ({len(job_embs)}).",
            }

        # 2. Check cache using combined content hashes
        r_hash_sum = hashlib.sha256("".join(sorted(e.content_hash for e in resume_embs)).encode()).hexdigest()[:16]
        j_hash_sum = hashlib.sha256("".join(sorted(e.content_hash for e in job_embs)).encode()).hexdigest()[:16]
        cache_key = f"sem_match:{resume_id}:{job_id}:{r_hash_sum}:{j_hash_sum}:{model}:{dim}"

        cached_result = await self._get_cached_match(cache_key)
        if cached_result is not None:
            return cached_result

        # Group embeddings by section
        resume_by_sec: dict[str, list[list[float]]] = {}
        for re_item in resume_embs:
            resume_by_sec.setdefault(re_item.section_type, []).append(re_item.embedding)

        job_by_sec: dict[str, list[list[float]]] = {}
        for je_item in job_embs:
            job_by_sec.setdefault(je_item.section_type, []).append(je_item.embedding)

        # Helper to compute max similarity across chunk combinations
        def max_sim(r_sec_name: str, j_sec_name: str) -> Optional[float]:
            r_vecs = resume_by_sec.get(r_sec_name)
            j_vecs = job_by_sec.get(j_sec_name)
            if not r_vecs or not j_vecs:
                return None
            best = -1.0
            for rv in r_vecs:
                for jv in j_vecs:
                    sim = compute_vector_cosine_similarity(rv, jv)
                    if sim > best:
                        best = sim
            return best if best >= -1.0 else None

        # 3. Section comparisons with defined target weights
        # Base weights: Skills (35%), Experience (35%), Projects (15%), Education (10%), Certs (5%)
        section_weights = {
            "skills": {"r": "skills", "j": "required_skills", "weight": 0.35, "label": "Required Skills Alignment"},
            "experience": {"r": "experience", "j": "responsibilities", "weight": 0.35, "label": "Work Experience vs Responsibilities"},
            "projects": {"r": "projects", "j": "responsibilities", "weight": 0.15, "label": "Technical Projects Relevance"},
            "education": {"r": "education", "j": "education", "weight": 0.10, "label": "Educational Background Fit"},
            "certifications": {"r": "certifications", "j": "preferred_skills", "weight": 0.05, "label": "Certifications & Preferred Skills"},
        }

        section_scores: dict[str, float] = {}
        section_raw_sims: dict[str, float] = {}
        evidence_sections: list[dict[str, Any]] = []

        active_weight_sum = 0.0
        weighted_score_sum = 0.0
        weighted_raw_sim_sum = 0.0

        for sec_key, conf in section_weights.items():
            sim = max_sim(conf["r"], conf["j"])
            if sim is not None:
                sec_score = rescale_cosine_to_score(sim)
                section_scores[sec_key] = sec_score
                section_raw_sims[sec_key] = round(sim, 3)

                w = conf["weight"]
                active_weight_sum += w
                weighted_score_sum += sec_score * w
                weighted_raw_sim_sum += sim * w

                evidence_sections.append({
                    "section": sec_key,
                    "label": conf["label"],
                    "score": sec_score,
                    "raw_similarity": round(sim, 3),
                    "weight_applied": w,
                    "alignment": "Strong" if sec_score >= 75 else ("Moderate" if sec_score >= 50 else "Limited"),
                })

        # If summary fallback was used
        if not section_scores and "summary" in resume_by_sec and "responsibilities" in job_by_sec:
            fallback_sim = max_sim("summary", "responsibilities")
            if fallback_sim is not None:
                f_score = rescale_cosine_to_score(fallback_sim)
                section_scores["summary"] = f_score
                section_raw_sims["summary"] = round(fallback_sim, 3)
                active_weight_sum = 1.0
                weighted_score_sum = f_score
                weighted_raw_sim_sum = fallback_sim
                evidence_sections.append({
                    "section": "summary",
                    "label": "Document Text Summary vs Scope",
                    "score": f_score,
                    "raw_similarity": round(fallback_sim, 3),
                    "weight_applied": 1.0,
                    "alignment": "Moderate",
                })

        # Calculate final composite score
        if active_weight_sum > 0:
            final_semantic_score = round(weighted_score_sum / active_weight_sum, 1)
            final_raw_sim = round(weighted_raw_sim_sum / active_weight_sum, 3)
        else:
            final_semantic_score = 50.0
            final_raw_sim = 0.40

        # Construct explanation
        top_sections = sorted(evidence_sections, key=lambda x: x["score"], reverse=True)
        top_strengths = [s["label"] for s in top_sections if s["score"] >= 70][:2]
        explanation = (
            f"Semantic embedding alignment: {final_semantic_score}% (Cosine fit: {final_raw_sim}). "
            f"Top contextual alignments: {', '.join(top_strengths) if top_strengths else 'Consistent cross-section baseline'}."
        )

        result = {
            "semantic_score": final_semantic_score,
            "raw_cosine_similarity": final_raw_sim,
            "section_scores": section_scores,
            "section_raw_similarities": section_raw_sims,
            "evidence_sections": evidence_sections,
            "embedding_status": "completed",
            "model_name": model,
            "dimensions": dim,
            "explanation": explanation,
        }

        # Cache in Redis
        await self._cache_match(cache_key, result)

        return result


# Global singleton instance
semantic_matching_service = SemanticMatchingService()
