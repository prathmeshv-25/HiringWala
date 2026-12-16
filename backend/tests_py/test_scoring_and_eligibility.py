"""
Scoring engine unit tests — Layer 1 (Eligibility), Layer 2 (Skills/Experience/Education),
and Layer 3 (Semantic Similarity).

These are pure unit tests: no database, no HTTP, no external dependencies.
"""

import pytest
from app.services.scoring.eligibility_checker import check_eligibility
from app.services.scoring.skill_matcher import match_skills, calculate_skills_score
from app.services.scoring.experience_matcher import calculate_experience_score
from app.services.scoring.education_matcher import calculate_education_score
from app.services.scoring.semantic_matcher import compute_semantic_score
from app.services.scoring.scorer import screen_candidate_three_layer


@pytest.mark.unit
def test_layer1_eligibility_checks_pass():
    res = check_eligibility(
        candidate_work_auth="Authorized to work in US",
        job_required_work_auth="US Citizen",
        candidate_location="New York, NY",
        job_location="New York, NY",
        candidate_experience_years=5.0,
        job_minimum_experience_years=3.0,
        matched_skills={"python", "react"},
        mandatory_skills=["Python"],
    )
    assert res.passed is True


@pytest.mark.unit
def test_layer1_eligibility_missing_mandatory_skill_flags_review():
    res = check_eligibility(
        candidate_work_auth="Authorized to work in US",
        job_required_work_auth="Authorized to work in US",
        candidate_location="Remote",
        job_location="Remote",
        candidate_experience_years=4.0,
        job_minimum_experience_years=2.0,
        matched_skills={"javascript"},
        mandatory_skills=["Kubernetes"],
    )
    assert res.flagged_for_review is True
    assert any("Kubernetes" in r for r in res.reasons)


@pytest.mark.unit
def test_layer2_skill_matcher_exact_and_synonym():
    cand_skills = ["React.js", "Node.js", "PostgreSQL", "Docker"]
    job_skills = ["React", "Node", "PostgreSQL", "AWS"]

    matches = match_skills(cand_skills, job_skills)
    assert len(matches) == 4

    matched = [m for m in matches if m.match_type == "matched"]
    missing = [m for m in matches if m.match_type == "missing"]

    assert len(matched) == 3
    assert len(missing) == 1
    assert missing[0].skill == "AWS"

    score = calculate_skills_score(matches)
    assert score >= 70.0


@pytest.mark.unit
def test_layer2_experience_matcher():
    score, exp = calculate_experience_score(candidate_years=4.0, required_years=2.0)
    assert score == 100.0
    assert "exceeding" in exp

    partial_score, exp2 = calculate_experience_score(candidate_years=1.0, required_years=2.0)
    assert partial_score == 50.0
    assert "experience delta" in exp2


@pytest.mark.unit
def test_layer2_education_matcher():
    score, exp = calculate_education_score("Bachelor in Computer Science", "Bachelor's Degree")
    assert score == 100.0

    low_score, exp2 = calculate_education_score("High School Diploma", "Master's Degree")
    assert low_score < 100.0


@pytest.mark.unit
def test_layer3_semantic_similarity_is_supporting_signal():
    resume_text = "Experienced software engineer with expertise in building scalable cloud web applications, microservices, and databases."
    job_desc = "Seeking a Software Engineer to design scalable cloud web applications and REST APIs."

    scaled, raw, exp = compute_semantic_score(resume_text, job_desc)
    assert scaled >= 60.0
    assert 0.0 <= raw <= 1.0


@pytest.mark.unit
def test_three_layer_complete_screening():
    outcome = screen_candidate_three_layer(
        candidate_skills=["React", "Python", "FastAPI", "PostgreSQL"],
        required_skills=["React", "Python", "PostgreSQL", "Docker"],
        candidate_experience_years=4.0,
        required_experience_years=3.0,
        candidate_education="B.Tech Computer Science",
        required_education="Bachelor's Degree",
        candidate_work_auth="Authorized to work in India",
        required_work_auth="Authorized to work in India",
        resume_raw_text="Full stack engineer specializing in React and Python web systems.",
        job_description="Senior Full Stack Engineer developing modern React and Python systems.",
        extraction_confidence=0.95,
    )

    assert outcome.overall_score >= 80.0
    assert outcome.eligibility_passed is True
    assert outcome.requires_hr_approval is True  # NEVER auto-hire!
    assert len(outcome.strengths) > 0
    assert outcome.recommendation_badge in ("success", "teal")
