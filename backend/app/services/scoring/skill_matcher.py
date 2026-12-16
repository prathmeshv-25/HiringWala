import re
from dataclasses import dataclass


@dataclass
class SkillMatch:
    skill: str
    match_type: str  # "matched", "partial", "missing"
    match_score: float  # 0 to 100
    explanation: str
    evidence: str | None = None


# Known skill synonym map for intelligent matching
SYNONYM_MAP = {
    "react": ["reactjs", "react.js", "react native"],
    "node": ["nodejs", "node.js"],
    "express": ["expressjs", "express.js"],
    "postgres": ["postgresql", "psql"],
    "mongo": ["mongodb"],
    "python": ["py", "python3"],
    "typescript": ["ts"],
    "javascript": ["js", "es6", "ecmascript"],
    "aws": ["amazon web services"],
    "gcp": ["google cloud platform"],
    "k8s": ["kubernetes"],
    "docker": ["containerization", "containers"],
    "ci/cd": ["continuous integration", "github actions", "gitlab ci", "jenkins"],
    "rest": ["rest api", "restful api", "restful apis"],
    "ml": ["machine learning"],
    "dl": ["deep learning"],
}


def normalize_skill(name: str) -> str:
    cleaned = re.sub(r"[^\w\s\.\+#]", "", name.lower()).strip()
    return re.sub(r"\s+", " ", cleaned)


def _token_overlap(a: str, b: str) -> float:
    tokens_a = set(a.split())
    tokens_b = set(b.split())
    if not tokens_a or not tokens_b:
        return 0.0
    overlap = tokens_a & tokens_b
    return len(overlap) / max(len(tokens_a), len(tokens_b))


def match_skills(candidate_skills: list[str], required_skills: list[str], resume_raw_text: str | None = None) -> list[SkillMatch]:
    if not required_skills:
        return []

    norm_cand_map = {normalize_skill(s): s for s in candidate_skills}
    norm_candidate_set = set(norm_cand_map.keys())
    resume_lower = (resume_raw_text or "").lower()

    results: list[SkillMatch] = []

    for req in required_skills:
        norm_req = normalize_skill(req)

        # 1. Exact match in extracted candidate skills
        if norm_req in norm_candidate_set:
            orig = norm_cand_map[norm_req]
            results.append(
                SkillMatch(
                    skill=req,
                    match_type="matched",
                    match_score=100.0,
                    explanation=f"Direct match found: Candidate explicitly possesses '{orig}'.",
                    evidence=f"Explicitly verified skill '{orig}'."
                )
            )
            continue

        # 2. Synonym match
        synonyms = SYNONYM_MAP.get(norm_req, [])
        synonym_found = None
        for syn in synonyms:
            if syn in norm_candidate_set:
                synonym_found = norm_cand_map[syn]
                break

        if synonym_found:
            results.append(
                SkillMatch(
                    skill=req,
                    match_type="matched",
                    match_score=95.0,
                    explanation=f"Equivalent domain match: '{synonym_found}' aligns with required '{req}'.",
                    evidence=f"Found equivalent skill: '{synonym_found}'."
                )
            )
            continue

        # 3. Direct mention in raw resume text
        escaped = re.escape(norm_req)
        if re.search(rf"(?<![a-zA-Z0-9]){escaped}(?![a-zA-Z0-9])", resume_lower):
            results.append(
                SkillMatch(
                    skill=req,
                    match_type="matched",
                    match_score=90.0,
                    explanation=f"In-text evidence: '{req}' is cited in candidate's project or work experience.",
                    evidence=f"Found '{req}' mentioned in candidate resume body."
                )
            )
            continue

        # 4. Partial token overlap
        best_overlap = 0.0
        best_cand = ""
        for cand_norm, cand_orig in norm_cand_map.items():
            overlap = _token_overlap(norm_req, cand_norm)
            if overlap > best_overlap:
                best_overlap = overlap
                best_cand = cand_orig

        if best_overlap >= 0.5:
            match_score = round(best_overlap * 100, 1)
            results.append(
                SkillMatch(
                    skill=req,
                    match_type="partial",
                    match_score=match_score,
                    explanation=f"Partial overlap: Candidate has related experience in '{best_cand}' ({match_score}% overlap with '{req}').",
                    evidence=f"Candidate has related skill '{best_cand}'."
                )
            )
        else:
            results.append(
                SkillMatch(
                    skill=req,
                    match_type="missing",
                    match_score=0.0,
                    explanation=f"No clear evidence of '{req}' found in candidate profile or resume text.",
                    evidence=None
                )
            )

    return results


def calculate_skills_score(matches: list[SkillMatch]) -> float:
    if not matches:
        return 0.0
    total = sum(m.match_score for m in matches)
    return round(total / len(matches), 1)
