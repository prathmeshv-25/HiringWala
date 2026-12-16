LEVELS = {
    "phd": 5,
    "doctorate": 5,
    "master": 4,
    "m.tech": 4,
    "mca": 4,
    "mba": 4,
    "msc": 4,
    "ms": 4,
    "bachelor": 3,
    "b.tech": 3,
    "b.e": 3,
    "be": 3,
    "bs": 3,
    "bca": 3,
    "bsc": 3,
    "diploma": 2,
    "high school": 1,
}


def _detect_level(text: str | None) -> int:
    if not text:
        return 0
    lowered = text.lower()
    best = 0
    for key, level in LEVELS.items():
        if key in lowered:
            best = max(best, level)
    return best


def calculate_education_score(candidate_education: str | None, required_education: str | None) -> tuple[float, str]:
    if not required_education:
        return 100.0, "No mandatory education level specified for this position."

    candidate_level = _detect_level(candidate_education)
    required_level = _detect_level(required_education)

    if required_level == 0:
        return 100.0, "Standard degree qualification met."

    if candidate_level == 0:
        return 65.0, "Education level not explicitly highlighted on resume; not heavily penalized."

    if candidate_level >= required_level:
        return 100.0, f"Candidate education ({candidate_education}) meets or exceeds role requirement ({required_education})."

    gap = required_level - candidate_level
    score = max(30.0, 100.0 - gap * 25)
    return score, f"Candidate holds {candidate_education}, which is below specified {required_education} level."
