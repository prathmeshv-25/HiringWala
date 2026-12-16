from dataclasses import dataclass, field


@dataclass
class EligibilityResult:
    passed: bool
    flagged_for_review: bool
    reasons: list[str] = field(default_factory=list)


def check_eligibility(
    candidate_work_auth: str | None,
    job_required_work_auth: str | None,
    candidate_location: str | None,
    job_location: str | None,
    candidate_experience_years: float | None,
    job_minimum_experience_years: float | None,
    matched_skills: set[str],
    mandatory_skills: list[str] | None = None,
) -> EligibilityResult:
    reasons: list[str] = []
    hard_disqualification = False
    flagged_for_review = False

    # 1. Work authorization check
    if job_required_work_auth and job_required_work_auth.lower() != "any":
        req = job_required_work_auth.lower()
        if candidate_work_auth:
            cand = candidate_work_auth.lower()
            if req not in cand and "authorized" not in cand and "citizen" not in cand:
                flagged_for_review = True
                reasons.append(f"Work authorization verification needed: candidate lists '{candidate_work_auth}', job specifies '{job_required_work_auth}'.")
        else:
            flagged_for_review = True
            reasons.append("Work authorization not stated on resume; requires confirmation prior to offer.")

    # 2. Location check (if not remote)
    if job_location and "remote" not in job_location.lower():
        if candidate_location and "remote" not in candidate_location.lower():
            if candidate_location.lower() not in job_location.lower() and job_location.lower() not in candidate_location.lower():
                flagged_for_review = True
                reasons.append(f"Location mismatch: Job is on-site in '{job_location}', candidate is located in '{candidate_location}'. Relocation check suggested.")

    # 3. Minimum experience check
    if job_minimum_experience_years and job_minimum_experience_years > 0:
        if candidate_experience_years is None:
            flagged_for_review = True
            reasons.append(f"Experience duration could not be definitively extracted (Role asks for {job_minimum_experience_years}+ years).")
        elif candidate_experience_years < (job_minimum_experience_years * 0.5):
            flagged_for_review = True
            reasons.append(f"Significantly below minimum experience: candidate has {candidate_experience_years} years vs required {job_minimum_experience_years} years.")

    # 4. Mandatory skills check (Evaluates ALL explicitly mandatory requirements)
    if mandatory_skills:
        missing_mandatory = [s for s in mandatory_skills if s.lower() not in matched_skills]
        if missing_mandatory:
            hard_disqualification = True
            flagged_for_review = True
            reasons.append(f"Hard Disqualification: Missing explicitly mandatory prerequisite skills: {', '.join(missing_mandatory)}.")

    passed = not hard_disqualification
    if not reasons:
        reasons.append("Candidate meets all primary deterministic eligibility checks.")

    return EligibilityResult(
        passed=passed,
        flagged_for_review=flagged_for_review,
        reasons=reasons,
    )
