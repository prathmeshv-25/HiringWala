"""
HiringWala Embedding Service.
Integrates with Google GenAI SDK (gemini-embedding-2) to generate dense vector embeddings
with configurable dimensionality (default 768), content-hash caching in Redis,
bounded exponential backoff retries, and strict dimension validation.
"""

import asyncio
import hashlib
import json
import logging
import re
from typing import Optional
import uuid

from google import genai
from google.genai import types
from google.genai.errors import APIError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.redis import redis_manager
from app.services.consent import (
    ConsentRequiredError,
    ConsentService,
    ConsentVerificationError,
)
from app.services.llm.llm_service import UnsupportedLLMProviderError

logger = logging.getLogger("hiringwala.embeddings")
settings = get_settings()

SUPPORTED_EMBEDDING_PROVIDERS = frozenset({"gemini"})
_DISALLOWED_EMBEDDING_MODEL_PREFIXES = (
    "openai",
    "gpt-",
    "text-embedding-ada",
    "text-embedding-3",
    "claude",
    "anthropic",
    "cohere",
)


def resolve_embedding_provider(
    provider: Optional[str] = None,
    model_name: Optional[str] = None,
) -> str:
    """Validates and resolves the external embedding provider under Gemini-only policy."""
    raw = "gemini" if provider is None else provider
    normalized = str(raw or "").strip().lower()
    if normalized not in SUPPORTED_EMBEDDING_PROVIDERS:
        raise UnsupportedLLMProviderError(
            f"Unsupported embedding provider '{provider}'. Only 'gemini' is permitted."
        )
    if model_name:
        normalized_model = str(model_name).strip().lower()
        if any(
            normalized_model == prefix or normalized_model.startswith(prefix)
            for prefix in _DISALLOWED_EMBEDDING_MODEL_PREFIXES
        ):
            raise UnsupportedLLMProviderError(
                f"Unsupported non-Gemini embedding model '{model_name}'. Only Gemini models are permitted."
            )
    return normalized


def _normalize_target_type(target_type: Optional[str]) -> str:
    """Validates and normalizes the required embedding scope ('resume' or 'job')."""
    if target_type is None or not str(target_type).strip():
        raise ValueError(
            "Embedding target_type is required and must be 'resume' or 'job'."
        )
    normalized = str(target_type).strip().lower()
    if normalized not in {"resume", "job"}:
        raise ValueError(f"Unsupported embedding target_type: {target_type}")
    return normalized


def _is_candidate_scoped_embedding(
    target_type: str,
    candidate_id: Optional[uuid.UUID | str],
    db: Optional[Session],
) -> bool:
    if target_type == "resume" or candidate_id is not None:
        return True
    if target_type == "job":
        return False
    raise ValueError(f"Unsupported embedding target_type: {target_type}")


def _verify_candidate_embedding_consent(
    db: Optional[Session],
    candidate_id: Optional[uuid.UUID | str],
    *,
    provider: str = "gemini",
) -> None:
    """Fail-closed v2.1 Gemini consent check with clean read-transaction boundaries."""
    if db is None:
        raise ConsentVerificationError(
            "Database session is required to verify candidate consent before resume embedding generation."
        )
    if candidate_id is None:
        raise ConsentRequiredError(
            "Candidate ID is required to verify consent before resume embedding generation.",
            provider=provider,
        )
    if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
        raise ConsentVerificationError()
    ConsentService.require_valid_consent(db, candidate_id, provider=provider)
    if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
        raise ConsentVerificationError()


class EmbeddingServiceError(Exception):
    """Base exception for embedding generation failures."""
    pass


class EmbeddingConfigurationError(EmbeddingServiceError):
    """Raised when the embedding service is misconfigured or disabled."""
    pass


class EmbeddingDimensionMismatchError(EmbeddingServiceError):
    """Raised when generated embedding vector length does not match expected dimensions."""
    pass


class EmbeddingService:
    """Dedicated service for generating, caching, and validating text embeddings."""

    def __init__(self, client: Optional[genai.Client] = None):
        self._client = client
        self._settings = get_settings()

    def _get_client(self) -> genai.Client:
        """Returns or lazily initializes the Google GenAI client."""
        if not getattr(self._settings, "embedding_enabled", True):
            raise EmbeddingConfigurationError("Embedding generation is disabled.")
        if self._client is not None:
            return self._client

        api_key = self._settings.gemini_api_key
        if not api_key:
            raise EmbeddingConfigurationError(
                "GEMINI_API_KEY is not configured. Cannot generate embeddings."
            )
        self._client = genai.Client(api_key=api_key)
        return self._client

    @staticmethod
    def normalize_text(text: str) -> str:
        """Normalizes text for consistent embedding generation and hashing.
        - Strips leading/trailing whitespace.
        - Normalizes multiple spaces and linebreaks to single spaces.
        - Preserves technical casing (e.g. 'C++', 'iOS', 'PostgreSQL', 'CI/CD').
        """
        if not text:
            return ""
        # Collapse multiple whitespace characters into single space
        normalized = re.sub(r"[\r\n\t]+", " ", text)
        normalized = re.sub(r"[ ]{2,}", " ", normalized)
        return normalized.strip()

    @staticmethod
    def compute_content_hash(text: str) -> str:
        """Computes a deterministic SHA-256 hash of normalized text."""
        normalized = EmbeddingService.normalize_text(text)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    async def _get_cached_embedding(
        self, content_hash: str, model_name: str, dimensions: int
    ) -> Optional[list[float]]:
        """Looks up cached embedding vector in Redis by content hash, model, and dimensions."""
        client = redis_manager.get_client()
        if client is None or not redis_manager.is_connected:
            return None

        cache_key = f"emb:{model_name}:{dimensions}:{content_hash}"
        try:
            raw = await client.get(cache_key)
            if raw:
                data = json.loads(raw)
                if isinstance(data, list) and len(data) == dimensions:
                    return data
        except Exception as exc:
            logger.debug("Redis cache lookup failed: %s", type(exc).__name__)
        return None

    async def _cache_embedding(
        self, content_hash: str, model_name: str, dimensions: int, vector: list[float], ttl: int = 604800
    ) -> None:
        """Saves embedding vector in Redis with a 7-day TTL."""
        client = redis_manager.get_client()
        if client is None or not redis_manager.is_connected:
            return

        cache_key = f"emb:{model_name}:{dimensions}:{content_hash}"
        try:
            await client.set(cache_key, json.dumps(vector), ex=ttl)
        except Exception as exc:
            logger.debug("Redis cache store failed: %s", type(exc).__name__)

    async def generate_embedding(
        self,
        text: str,
        model_name: Optional[str] = None,
        dimensions: Optional[int] = None,
        bypass_cache: bool = False,
        *,
        provider: Optional[str] = None,
        target_type: Optional[str] = None,
        candidate_id: Optional[uuid.UUID | str] = None,
        db: Optional[Session] = None,
    ) -> list[float]:
        """Generates an embedding vector for a single string.
        Requires explicit target scope ('resume' with candidate_id+db, or 'job'),
        validates non-empty input and Gemini-only provider, enforces fail-closed
        candidate consent when resume-scoped, checks Redis cache, applies bounded
        retries, and strictly verifies output dimensionality.
        """
        resolved_provider = resolve_embedding_provider(
            provider, model_name=model_name or self._settings.embedding_model
        )
        normalized_target = _normalize_target_type(target_type)
        if normalized_target == "job" and candidate_id is not None:
            raise ValueError("candidate_id must not be set when target_type is 'job'.")
        if _is_candidate_scoped_embedding(normalized_target, candidate_id, db):
            _verify_candidate_embedding_consent(
                db, candidate_id, provider=resolved_provider
            )

        normalized = self.normalize_text(text)
        if not normalized:
            raise ValueError("Cannot generate embedding for empty or whitespace-only text.")

        results = await self.generate_embeddings(
            [normalized],
            model_name=model_name,
            dimensions=dimensions,
            bypass_cache=bypass_cache,
            provider=resolved_provider,
            target_type=normalized_target,
            candidate_id=candidate_id,
            db=db,
        )
        if not results or not results[0]:
            raise EmbeddingServiceError("Embedding generation returned an empty result.")
        return results[0]

    async def generate_embeddings(
        self,
        texts: list[str],
        model_name: Optional[str] = None,
        dimensions: Optional[int] = None,
        bypass_cache: bool = False,
        *,
        provider: Optional[str] = None,
        target_type: Optional[str] = None,
        candidate_id: Optional[uuid.UUID | str] = None,
        db: Optional[Session] = None,
    ) -> list[list[float]]:
        """Generates embedding vectors for a batch of strings.
        Requires explicit target scope ('resume' with candidate_id+db, or 'job'),
        enforces Gemini-only provider policy and active candidate v2.1 consent (including
        on cache hits and between retries) before issuing bounded concurrent per-item
        embed_content calls while preserving strict ordering, caching, and retries.
        """
        if not getattr(self._settings, "embedding_enabled", True):
            raise EmbeddingConfigurationError("Embedding generation is disabled.")

        model = model_name or self._settings.embedding_model
        dim = dimensions or self._settings.embedding_dimensions
        resolved_provider = resolve_embedding_provider(provider, model_name=model)
        normalized_target = _normalize_target_type(target_type)
        if normalized_target == "job" and candidate_id is not None:
            raise ValueError("candidate_id must not be set when target_type is 'job'.")
        candidate_scoped = _is_candidate_scoped_embedding(normalized_target, candidate_id, db)

        if candidate_scoped:
            _verify_candidate_embedding_consent(db, candidate_id, provider=resolved_provider)

        if not texts:
            return []

        timeout = self._settings.embedding_timeout_seconds

        normalized_texts = [self.normalize_text(t) for t in texts]
        for i, t in enumerate(normalized_texts):
            if not t:
                raise ValueError(f"Input text at index {i} is empty or whitespace-only.")

        # Check Redis cache first and deduplicate remaining unique chunks while preserving index mapping
        final_vectors: list[Optional[list[float]]] = [None] * len(normalized_texts)
        unique_missing: dict[str, tuple[str, list[int]]] = {}

        for idx, text in enumerate(normalized_texts):
            content_hash = self.compute_content_hash(text)
            cached = None if bypass_cache else await self._get_cached_embedding(content_hash, model, dim)
            if cached is not None:
                final_vectors[idx] = cached
            else:
                if content_hash not in unique_missing:
                    unique_missing[content_hash] = (text, [])
                unique_missing[content_hash][1].append(idx)

        if not unique_missing:
            return [v for v in final_vectors if v is not None]

        client = self._get_client()
        config = types.EmbedContentConfig(output_dimensionality=dim)
        configured_batch = max(1, int(getattr(self._settings, "embedding_batch_size", 5) or 5))
        max_concurrency = min(5, configured_batch, len(unique_missing))
        semaphore = asyncio.Semaphore(max_concurrency)
        db_lock = asyncio.Lock() if candidate_scoped else None
        max_retries = 3

        async def _embed_single_item(
            c_hash: str, norm_text: str, orig_indices: list[int]
        ) -> tuple[str, list[int], list[float]]:
            last_exception: Optional[Exception] = None
            async with semaphore:
                for attempt in range(1, max_retries + 1):
                    if attempt > 1 and candidate_scoped and db_lock is not None:
                        async with db_lock:
                            _verify_candidate_embedding_consent(
                                db, candidate_id, provider=resolved_provider
                            )
                    try:
                        # Pass strictly one normalized string per request so google-genai
                        # never merges multiple strings into a single multimodal Content.
                        response = await asyncio.wait_for(
                            client.aio.models.embed_content(
                                model=model,
                                contents=norm_text,
                                config=config,
                            ),
                            timeout=timeout,
                        )

                        embeddings_list = []
                        if getattr(response, "embeddings", None) is not None:
                            embeddings_list = list(response.embeddings)
                        elif getattr(response, "embedding", None) is not None:
                            embeddings_list = [response.embedding]

                        if len(embeddings_list) != 1:
                            raise EmbeddingServiceError(
                                f"Expected exactly 1 embedding from provider for single item, received {len(embeddings_list)}."
                            )

                        emb = embeddings_list[0]
                        raw_vec = emb.values if hasattr(emb, "values") else list(emb)
                        vec = list(raw_vec)

                        if len(vec) != dim:
                            raise EmbeddingDimensionMismatchError(
                                f"Model returned vector with dimension {len(vec)}, expected {dim}."
                            )

                        if all(v == 0.0 for v in vec):
                            raise EmbeddingServiceError("Provider returned a degenerate all-zero vector.")

                        if not candidate_scoped:
                            await self._cache_embedding(c_hash, model, dim, vec)
                        return c_hash, orig_indices, vec

                    except (APIError, asyncio.TimeoutError, ConnectionError) as exc:
                        last_exception = exc
                        logger.warning(
                            "Embedding API attempt %d/%d failed: %s",
                            attempt,
                            max_retries,
                            type(exc).__name__,
                        )
                        if attempt < max_retries:
                            await asyncio.sleep(0.5 * (2 ** (attempt - 1)))
                    except (
                        ConsentRequiredError,
                        ConsentVerificationError,
                        UnsupportedLLMProviderError,
                        EmbeddingDimensionMismatchError,
                        EmbeddingServiceError,
                    ):
                        raise
                    except Exception as exc:
                        logger.error("Non-retryable embedding failure: %s", type(exc).__name__)
                        raise EmbeddingServiceError(
                            f"Embedding generation failed: {type(exc).__name__}"
                        ) from exc

            err_name = type(last_exception).__name__ if last_exception else "UnknownError"
            raise EmbeddingServiceError(
                f"Embedding generation failed after {max_retries} attempts: {err_name}"
            ) from last_exception

        tasks = [
            _embed_single_item(c_hash, norm_text, orig_indices)
            for c_hash, (norm_text, orig_indices) in unique_missing.items()
        ]
        completed_results = await asyncio.gather(*tasks)

        if candidate_scoped:
            _verify_candidate_embedding_consent(db, candidate_id, provider=resolved_provider)
            for c_hash, orig_indices, vec in completed_results:
                await self._cache_embedding(c_hash, model, dim, vec)

        for _, orig_indices, vec in completed_results:
            for orig_idx in orig_indices:
                final_vectors[orig_idx] = vec

        # Strict final count and null check
        for idx, v in enumerate(final_vectors):
            if v is None:
                raise EmbeddingServiceError(f"Internal error: missing embedding for item {idx}")

        ordered_vectors = [v for v in final_vectors if v is not None]
        if len(ordered_vectors) != len(normalized_texts):
            raise EmbeddingServiceError(
                f"Embedding count mismatch: expected {len(normalized_texts)}, generated {len(ordered_vectors)}."
            )
        return ordered_vectors


# Global singleton instance
embedding_service = EmbeddingService()
