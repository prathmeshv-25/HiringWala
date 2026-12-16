def calculate_experience_score(candidate_years: float | None, required_years: float | None) -> tuple[float, str]:
    if required_years is None or required_years <= 0:
        return 100.0, "No strict minimum experience requirement specified for this role."

    if candidate_years is None:
        return 40.0, "Candidate total experience could not be extracted with certainty; manual review advised."

    if candidate_years >= required_years:
        surplus = round(candidate_years - required_years, 1)
        if surplus > 0:
            return 100.0, f"Candidate has {candidate_years} years experience, exceeding the required {required_years} years by +{surplus} yrs."
        return 100.0, f"Candidate has {candidate_years} years experience, matching the required {required_years} years."

    ratio = candidate_years / required_years
    score = round(max(20.0, ratio * 100), 1)
    gap = round(required_years - candidate_years, 1)
    explanation = f"Candidate has {candidate_years} years experience vs required {required_years} years ({gap} year experience delta)."
    return score, explanation
