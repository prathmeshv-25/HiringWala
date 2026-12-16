"""
Unit tests for HiringWala Embedding Service.
Validates normalization, deterministic content hashing, empty input rejection,
dimension enforcement, Redis caching, bounded exponential retries, and error handling.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock
from google.genai import _transformers as genai_transformers
from google.genai import types
from google.genai.errors import APIError

import pytest

from app.services.embedding_service import (
    EmbeddingService,
    EmbeddingServiceError,
    EmbeddingDimensionMismatchError,
    EmbeddingConfigurationError,
)
from tests_py.conftest import MockRedisClient
from app.core.redis import redis_manager


@pytest.fixture
def mock_genai_client():
    """Creates a mock google.genai.Client with aio.models.embed_content."""
    client = MagicMock()
    aio_models = MagicMock()
    client.aio.models = aio_models
    return client


def _make_mock_embed_response(vectors: list[list[float]]):
    """Helper to build a mock EmbedContentResponse structure."""
    resp = MagicMock()
    embeddings = []
    for vec in vectors:
        item = MagicMock()
        item.values = vec
        embeddings.append(item)
    resp.embeddings = embeddings
    resp.embedding = embeddings[0] if embeddings else None
    return resp


def test_text_normalization_and_content_hash_stability():
    """Verifies that normalization removes redundant whitespace while preserving
    technical terms and generating deterministic SHA-256 hashes.
    """
    svc = EmbeddingService()

    raw1 = "  Senior   Software Engineer \n\n with Python,   PostgreSQL, and CI/CD.  "
    raw2 = "Senior Software Engineer with Python, PostgreSQL, and CI/CD."
    raw3 = "Senior Software Engineer\twith\tPython, PostgreSQL, and CI/CD."

    norm1 = svc.normalize_text(raw1)
    norm2 = svc.normalize_text(raw2)
    norm3 = svc.normalize_text(raw3)

    assert norm1 == norm2 == norm3
    assert norm1 == "Senior Software Engineer with Python, PostgreSQL, and CI/CD."

    hash1 = svc.compute_content_hash(raw1)
    hash2 = svc.compute_content_hash(raw2)
    hash3 = svc.compute_content_hash(raw3)

    assert hash1 == hash2 == hash3
    assert len(hash1) == 64  # SHA-256 hex digest length


def test_empty_or_whitespace_text_rejected():
    """Verifies that empty strings or whitespace-only inputs are strictly rejected."""
    svc = EmbeddingService()

    with pytest.raises(ValueError, match="Cannot generate embedding for empty"):
        asyncio.run(svc.generate_embedding("", target_type="job"))

    with pytest.raises(ValueError, match="Cannot generate embedding for empty"):
        asyncio.run(svc.generate_embedding("   \n\t   ", target_type="job"))

    with pytest.raises(ValueError, match="empty or whitespace-only"):
        asyncio.run(svc.generate_embeddings(["Valid text", "   ", "Another text"], target_type="job"))


def test_unscoped_or_unknown_target_type_rejected(mock_genai_client):
    """M3 regression: unscoped, unknown, or job+candidate contradictory embedding calls fail closed before SDK/cache access."""
    svc = EmbeddingService(client=mock_genai_client)
    mock_genai_client.aio.models.embed_content = AsyncMock(return_value=_make_mock_embed_response([[0.1] * 768]))

    with pytest.raises(ValueError, match="target_type is required"):
        asyncio.run(svc.generate_embedding("Candidate resume text without scope"))
    with pytest.raises(ValueError, match="target_type is required"):
        asyncio.run(svc.generate_embeddings(["Candidate resume text without scope"]))
    with pytest.raises(ValueError, match="Unsupported embedding target_type"):
        asyncio.run(svc.generate_embedding("Text", target_type="candidate_profile"))
    with pytest.raises(ValueError, match="candidate_id must not be set"):
        asyncio.run(svc.generate_embedding("Text", target_type="job", candidate_id="some-id"))

    mock_genai_client.aio.models.embed_content.assert_not_awaited()


def test_successful_embedding_generation_and_dimension_validation(mock_genai_client):
    """Verifies successful vector generation and dimension matching."""
    dim = 768
    sample_vec = [0.01 * (i % 10 + 1) for i in range(dim)]

    mock_genai_client.aio.models.embed_content = AsyncMock(
        return_value=_make_mock_embed_response([sample_vec])
    )

    svc = EmbeddingService(client=mock_genai_client)
    res = asyncio.run(svc.generate_embedding("Expertise in FastAPI and distributed caching", dimensions=dim, target_type="job"))

    assert len(res) == dim
    assert res == sample_vec
    mock_genai_client.aio.models.embed_content.assert_awaited_once()


def test_dimension_mismatch_raises_error(mock_genai_client):
    """Verifies that if the provider returns a vector of incorrect dimensionality,
    it is strictly rejected with EmbeddingDimensionMismatchError.
    """
    wrong_dim_vec = [0.1] * 512  # Returned 512, but we expect 768

    mock_genai_client.aio.models.embed_content = AsyncMock(
        return_value=_make_mock_embed_response([wrong_dim_vec])
    )

    svc = EmbeddingService(client=mock_genai_client)
    with pytest.raises(EmbeddingDimensionMismatchError, match="expected 768"):
        asyncio.run(svc.generate_embedding("Test text", dimensions=768, target_type="job"))


def test_all_zero_vector_rejected(mock_genai_client):
    """Verifies that a degenerate all-zero vector is rejected."""
    zero_vec = [0.0] * 768

    mock_genai_client.aio.models.embed_content = AsyncMock(
        return_value=_make_mock_embed_response([zero_vec])
    )

    svc = EmbeddingService(client=mock_genai_client)
    with pytest.raises(EmbeddingServiceError, match="degenerate all-zero vector"):
        asyncio.run(svc.generate_embedding("Test text", dimensions=768, target_type="job"))


def test_redis_caching_prevents_redundant_provider_calls(mock_genai_client):
    """Verifies that once an embedding is generated, subsequent calls with the same
    content hash and model configuration read directly from Redis.
    """
    dim = 768
    sample_vec = [0.05] * dim

    mock_genai_client.aio.models.embed_content = AsyncMock(
        return_value=_make_mock_embed_response([sample_vec])
    )

    mock_redis = MockRedisClient()
    redis_manager.set_client(mock_redis)

    svc = EmbeddingService(client=mock_genai_client)
    text = "Machine Learning Infrastructure & Model Deployment"

    # Call 1: Misses cache, calls provider
    vec1 = asyncio.run(svc.generate_embedding(text, dimensions=dim, target_type="job"))
    assert vec1 == sample_vec
    assert mock_genai_client.aio.models.embed_content.await_count == 1

    # Call 2: Hits Redis cache, provider is NOT called again
    vec2 = asyncio.run(svc.generate_embedding(text, dimensions=dim, target_type="job"))
    assert vec2 == sample_vec
    assert mock_genai_client.aio.models.embed_content.await_count == 1


def test_batch_embeddings_generation_and_partial_cache(mock_genai_client):
    """Verifies batch embedding generation where some items are cached and uncached items use isolated per-item SDK calls."""
    dim = 768
    vec_a = [0.1] * dim
    vec_b = [0.2] * dim
    vec_c = [0.3] * dim

    mock_redis = MockRedisClient()
    redis_manager.set_client(mock_redis)

    svc = EmbeddingService(client=mock_genai_client)

    # Pre-cache item B
    content_b = "Known cached skill: Python"
    hash_b = svc.compute_content_hash(content_b)
    asyncio.run(svc._cache_embedding(hash_b, "gemini-embedding-2", dim, vec_b))

    expected_by_text = {
        "New skill: FastAPI": vec_a,
        "New skill: Docker": vec_c,
    }

    async def _per_item_embed(*, model, contents, config):
        assert model == "gemini-embedding-2"
        assert isinstance(contents, str)
        assert config.output_dimensionality == dim
        return types.EmbedContentResponse(
            embeddings=[types.ContentEmbedding(values=expected_by_text[contents])]
        )

    mock_genai_client.aio.models.embed_content = AsyncMock(side_effect=_per_item_embed)

    items = ["New skill: FastAPI", content_b, "New skill: Docker"]
    results = asyncio.run(svc.generate_embeddings(items, model_name="gemini-embedding-2", dimensions=dim, target_type="job"))

    assert len(results) == 3
    assert results[0] == vec_a
    assert results[1] == vec_b
    assert results[2] == vec_c
    assert mock_genai_client.aio.models.embed_content.await_count == 2


def test_transient_failure_retries_with_backoff(mock_genai_client):
    """Verifies that transient errors trigger retries up to max_retries before succeeding."""
    dim = 768
    success_vec = [0.7] * dim

    mock_genai_client.aio.models.embed_content = AsyncMock(
        side_effect=[ConnectionError("Temporary network reset"), _make_mock_embed_response([success_vec])]
    )

    svc = EmbeddingService(client=mock_genai_client)
    res = asyncio.run(svc.generate_embedding("Resilient retry test", dimensions=dim, target_type="job"))

    assert res == success_vec
    assert mock_genai_client.aio.models.embed_content.await_count == 2


def test_gemini_embedding_2_batch_concurrency_ordering_and_sdk_transform(mock_genai_client):
    """A4 regression: gemini-embedding-2 multi-item batches must execute as bounded concurrent per-item
    requests, produce single-part Content objects per google-genai transform, preserve exact ordering
    even when completions finish out of order, and deduplicate identical chunks safely.
    """
    dim = 768
    items = [f"Candidate section {i}" for i in range(10)] + ["Candidate section 0"]
    in_flight = 0
    peak_in_flight = 0
    captured_contents = []

    def _vec_for(text: str) -> list[float]:
        idx = int(text.rsplit(" ", 1)[-1])
        return [round((idx + 1) * 0.01, 4)] * dim

    async def _out_of_order_embed(*, model, contents, config):
        nonlocal in_flight, peak_in_flight
        assert model == "gemini-embedding-2"
        assert isinstance(contents, str)
        transformed = genai_transformers.t_contents(contents)
        assert len(transformed) == 1 and len(transformed[0].parts) == 1
        captured_contents.append(contents)

        in_flight += 1
        peak_in_flight = max(peak_in_flight, in_flight)
        try:
            idx = int(contents.rsplit(" ", 1)[-1])
            await asyncio.sleep(0.03 if idx % 2 == 0 else 0.002)
            return types.EmbedContentResponse(
                embeddings=[types.ContentEmbedding(values=_vec_for(contents))]
            )
        finally:
            in_flight -= 1

    mock_genai_client.aio.models.embed_content = AsyncMock(side_effect=_out_of_order_embed)

    svc = EmbeddingService(client=mock_genai_client)
    results = asyncio.run(svc.generate_embeddings(items, model_name="gemini-embedding-2", dimensions=dim, target_type="job"))

    assert len(results) == len(items) == 11
    for i, text in enumerate(items):
        assert results[i] == _vec_for(text)
    assert results[0] == results[10]
    assert mock_genai_client.aio.models.embed_content.await_count == 10
    assert 2 <= peak_in_flight <= 5
    assert all(isinstance(c, str) for c in captured_contents)


def test_gemini_batch_count_mismatch_and_failure_isolation(mock_genai_client):
    """A4 regression: count != 1 from provider raises EmbeddingServiceError, and a failure on one item
    never returns shifted/cross-contaminated vectors or caches broken outputs.
    """
    dim = 768
    vec_0 = [0.11] * dim
    vec_1 = [0.22] * dim

    # 1. Provider returning multiple vectors or zero vectors for single text is strictly rejected
    mock_genai_client.aio.models.embed_content = AsyncMock(
        return_value=types.EmbedContentResponse(
            embeddings=[
                types.ContentEmbedding(values=vec_0),
                types.ContentEmbedding(values=vec_1),
            ]
        )
    )
    svc = EmbeddingService(client=mock_genai_client)
    with pytest.raises(EmbeddingServiceError, match="Expected exactly 1 embedding"):
        asyncio.run(svc.generate_embeddings(["Text A", "Text B"], model_name="gemini-embedding-2", dimensions=dim, target_type="job"))

    mock_genai_client.aio.models.embed_content = AsyncMock(
        return_value=types.EmbedContentResponse(embeddings=[])
    )
    with pytest.raises(EmbeddingServiceError, match="Expected exactly 1 embedding"):
        asyncio.run(svc.generate_embedding("Text A", model_name="gemini-embedding-2", dimensions=dim, target_type="job"))

    # 2. Failure on one item fails the batch cleanly and never leaks or swaps another candidate's vector
    async def _partial_fail(*, model, contents, config):
        if contents == "Candidate B section":
            return types.EmbedContentResponse(
                embeddings=[types.ContentEmbedding(values=[0.5] * 256)]
            )
        return types.EmbedContentResponse(
            embeddings=[types.ContentEmbedding(values=vec_0)]
        )

    mock_redis = MockRedisClient()
    redis_manager.set_client(mock_redis)
    mock_genai_client.aio.models.embed_content = AsyncMock(side_effect=_partial_fail)

    with pytest.raises(EmbeddingDimensionMismatchError, match="expected 768"):
        asyncio.run(
            svc.generate_embeddings(
                ["Candidate A section", "Candidate B section"],
                model_name="gemini-embedding-2",
                dimensions=dim,
                target_type="job",
            )
        )

    bad_hash = svc.compute_content_hash("Candidate B section")
    assert asyncio.run(svc._get_cached_embedding(bad_hash, "gemini-embedding-2", dim)) is None
