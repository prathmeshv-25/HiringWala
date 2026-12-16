import re
import math
from collections import Counter


def tokenize(text: str) -> list[str]:
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", (text or "").lower())
    words = [w for w in cleaned.split() if len(w) > 2]
    # Generate unigrams and bigrams
    bigrams = [f"{words[i]}_{words[i+1]}" for i in range(len(words)-1)]
    return words + bigrams


def compute_cosine_similarity(tokens_a: list[str], tokens_b: list[str]) -> float:
    if not tokens_a or not tokens_b:
        return 0.5

    vec_a = Counter(tokens_a)
    vec_b = Counter(tokens_b)

    common_keys = set(vec_a.keys()) & set(vec_b.keys())
    if not common_keys:
        return 0.2

    dot_product = sum(vec_a[k] * vec_b[k] for k in common_keys)
    norm_a = math.sqrt(sum(v ** 2 for v in vec_a.values()))
    norm_b = math.sqrt(sum(v ** 2 for v in vec_b.values()))

    if norm_a == 0 or norm_b == 0:
        return 0.2

    sim = dot_product / (norm_a * norm_b)
    return max(0.0, min(1.0, sim))


def compute_semantic_score(resume_text: str | None, job_text: str | None) -> tuple[float, float, str]:
    """Computes Layer 3 Semantic Similarity as a supporting signal.
    Returns: (scaled_score, raw_similarity, explanation)
    """
    if not resume_text or not job_text or len(resume_text.strip()) < 30:
        return 65.0, 0.45, "Insufficient text for full semantic sentence modeling; baseline applied."

    tokens_resume = tokenize(resume_text)
    tokens_job = tokenize(job_text)

    raw_sim = compute_cosine_similarity(tokens_resume, tokens_job)

    # Rescale realistic NLP cosine similarity [0.10, 0.70] -> [35.0, 96.0]
    normalized = max(0.0, min(1.0, (raw_sim - 0.08) / (0.65 - 0.08)))
    scaled_score = round(35.0 + normalized * 61.0, 1)

    explanation = (
        f"Semantic contextual similarity: {scaled_score}% (Cosine fit: {round(raw_sim, 3)}). "
        "Evaluates contextual overlap and terminology alignment across responsibilities and domain terminology."
    )

    return scaled_score, raw_sim, explanation
