"""
Authoritative profile completeness & application eligibility service.

Calculates candidate profile completion percentage based on defined weights,
evaluates mandatory application eligibility criteria, and tracks missing fields.
"""

from typing import Any
from sqlalchemy.orm import Session
from app.db.models.user import User
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.resume import Resume
from app.db.models.skill import CandidateSkill


MANDATORY_WEIGHTS: dict[str, float] = {
    "resume": 21.25,
    "summary": 12.75,
    "education": 12.75,
    "skills": 12.75,
    "name": 8.50,
    "email": 8.50,
    "phone": 8.50,
}

OPTIONAL_WEIGHTS: dict[str, float] = {
    "experience": 5.0,
    "projects": 4.0,
    "certifications": 3.0,
    "links": 3.0,
}

MANDATORY_ALLOCATION: float = 85.0
OPTIONAL_ALLOCATION: float = 15.0
MAX_COMPLETION_PERCENTAGE: float = 100.0
ELIGIBILITY_THRESHOLD: float = 85.0

# Backwards compatibility alias
REQUIRED_WEIGHTS = MANDATORY_WEIGHTS


def calculate_profile_completeness(user: User, db: Session) -> dict[str, Any]:
    """Evaluates candidate profile completeness and application eligibility.

    Mandatory profile fields contribute 85 percentage points in total:
    - Resume: 21.25% (PDF/DOCX uploaded & parsed)
    - Professional Summary: 12.75% (minimum 10 chars)
    - Education: 12.75% (College or degree or education summary)
    - Skills: 12.75% (At least 1 technical skill)
    - Full Name: 8.5% (At least 2 chars, valid name)
    - Verified Email: 8.5% (Valid contact email)
    - Contact Phone: 8.5% (At least 7 chars)

    Optional profile information contributes 15 percentage points:
    - Work / Internship Experience: 5.0%
    - Projects Portfolio: 4.0%
    - Certifications & Credentials: 3.0%
    - Social & Professional Links: 3.0%

    Eligibility requirements:
    - All 7 mandatory requirements must pass independently.
    - Overall profile completion must reach at least 85%.
    - Profile changes must be saved.
    - Optional information never compensates for missing mandatory fields.
    """
    profile: CandidateProfile | None = user.candidate_profile
    if not profile:
        profile = db.query(CandidateProfile).filter(CandidateProfile.user_id == user.id).first()

    is_profile_saved = bool(profile is not None and getattr(profile, "id", None) is not None)

    # 1. Resume check (Mandatory: 21.25%)
    latest_resume = (
        db.query(Resume)
        .filter(Resume.candidate_id == user.id)
        .order_by(Resume.created_at.desc())
        .first()
    )
    has_resume = bool(
        latest_resume
        and latest_resume.extraction_status != "failed"
        and (latest_resume.storage_path or latest_resume.filename)
    )

    # 2. Name check (Mandatory: 8.5%)
    name_str = (user.full_name or "").strip()
    has_name = bool(name_str and len(name_str) >= 2 and name_str.lower() != "candidate")

    # 3. Email check (Mandatory: 8.5%)
    email_str = (user.email or "").strip().lower()
    has_email = bool(email_str and "@" in email_str and "." in email_str.split("@")[-1] and len(email_str) >= 5)

    # 4. Phone check (Mandatory: 8.5%)
    phone_str = (user.phone or "").strip()
    has_phone = bool(phone_str and len(phone_str) >= 7)

    # 5. Summary check (Mandatory: 12.75%)
    summary_str = (profile.summary if profile else "") or ""
    has_summary = bool(summary_str.strip() and len(summary_str.strip()) >= 10)

    # 6. Education check (Mandatory: 12.75%)
    has_education = False
    if profile:
        has_college = bool((profile.college or "").strip())
        has_degree = bool((profile.degree or "").strip())
        has_edu_sum = bool((profile.education_summary or "").strip())
        has_education = has_college or has_degree or has_edu_sum

    # 7. Skills check (Mandatory: 12.75%)
    skills_count = 0
    if profile:
        skills_count = (
            db.query(CandidateSkill)
            .filter(CandidateSkill.candidate_id == profile.id)
            .count()
        )
    has_skills = skills_count > 0

    # Optional checks (Sum: 15.0%)
    has_experience = False
    has_projects = False
    has_certifications = False
    has_links = False

    if profile:
        import json
        # Experience (5.0%)
        if profile.experience_data:
            try:
                exp_list = json.loads(profile.experience_data)
                has_experience = bool(isinstance(exp_list, list) and len(exp_list) > 0)
            except Exception:
                pass
        if not has_experience and profile.total_experience_years and profile.total_experience_years > 0:
            has_experience = True

        # Projects (4.0%)
        if profile.projects_data:
            try:
                proj_list = json.loads(profile.projects_data)
                has_projects = bool(isinstance(proj_list, list) and len(proj_list) > 0)
            except Exception:
                pass

        # Certifications (3.0%)
        if profile.certifications_data:
            try:
                cert_list = json.loads(profile.certifications_data)
                has_certifications = bool(isinstance(cert_list, list) and len(cert_list) > 0)
            except Exception:
                pass

        # Links (3.0%)
        has_links = bool(
            (profile.linkedin_url and profile.linkedin_url.strip())
            or (profile.github_url and profile.github_url.strip())
            or (profile.portfolio_url and profile.portfolio_url.strip())
        )

    # Calculate mandatory and optional scores
    mandatory_score = 0.0
    if has_resume: mandatory_score += MANDATORY_WEIGHTS["resume"]
    if has_summary: mandatory_score += MANDATORY_WEIGHTS["summary"]
    if has_education: mandatory_score += MANDATORY_WEIGHTS["education"]
    if has_skills: mandatory_score += MANDATORY_WEIGHTS["skills"]
    if has_name: mandatory_score += MANDATORY_WEIGHTS["name"]
    if has_email: mandatory_score += MANDATORY_WEIGHTS["email"]
    if has_phone: mandatory_score += MANDATORY_WEIGHTS["phone"]

    optional_score = 0.0
    if has_experience: optional_score += OPTIONAL_WEIGHTS["experience"]
    if has_projects: optional_score += OPTIONAL_WEIGHTS["projects"]
    if has_certifications: optional_score += OPTIONAL_WEIGHTS["certifications"]
    if has_links: optional_score += OPTIONAL_WEIGHTS["links"]

    total_score = min(MAX_COMPLETION_PERCENTAGE, mandatory_score + optional_score)

    # Checklist definition
    checklist = [
        {
            "key": "resume",
            "label": "Uploaded Resume (PDF/DOCX)",
            "completed": has_resume,
            "required": True,
            "weight": MANDATORY_WEIGHTS["resume"],
            "target_section": "Resume Onboarding",
            "guidance": "Upload a verified PDF or DOCX resume to parse and verify your background.",
        },
        {
            "key": "name",
            "label": "Candidate Name",
            "completed": has_name,
            "required": True,
            "weight": MANDATORY_WEIGHTS["name"],
            "target_section": "Personal & Academic Information",
            "guidance": "Enter your full legal or professional name.",
        },
        {
            "key": "email",
            "label": "Verified Contact Email",
            "completed": has_email,
            "required": True,
            "weight": MANDATORY_WEIGHTS["email"],
            "target_section": "Personal & Academic Information",
            "guidance": "Provide a verified contact email address.",
        },
        {
            "key": "phone",
            "label": "Contact Phone Number",
            "completed": has_phone,
            "required": True,
            "weight": MANDATORY_WEIGHTS["phone"],
            "target_section": "Personal & Academic Information",
            "guidance": "Enter a valid phone number for recruiter contact.",
        },
        {
            "key": "summary",
            "label": "Professional Summary",
            "completed": has_summary,
            "required": True,
            "weight": MANDATORY_WEIGHTS["summary"],
            "target_section": "Personal & Academic Information",
            "guidance": "Write a professional summary (at least 10 characters) describing your background.",
        },
        {
            "key": "education",
            "label": "Education Details (College or Degree)",
            "completed": has_education,
            "required": True,
            "weight": MANDATORY_WEIGHTS["education"],
            "target_section": "Personal & Academic Information",
            "guidance": "Add your college, degree, or academic background.",
        },
        {
            "key": "skills",
            "label": "Technical Skills (At least 1)",
            "completed": has_skills,
            "required": True,
            "weight": MANDATORY_WEIGHTS["skills"],
            "target_section": "Technical Skills",
            "guidance": "Add at least one technical competency to match against job criteria.",
        },
        {
            "key": "experience",
            "label": "Work / Internship Experience",
            "completed": has_experience,
            "required": False,
            "weight": OPTIONAL_WEIGHTS["experience"],
            "target_section": "Work & Internship Experience",
            "guidance": "Add work or internship history (+5%) to demonstrate hands-on industry expertise.",
        },
        {
            "key": "projects",
            "label": "Projects Portfolio",
            "completed": has_projects,
            "required": False,
            "weight": OPTIONAL_WEIGHTS["projects"],
            "target_section": "Projects Portfolio",
            "guidance": "Add personal or academic projects (+4%) showcasing your code and live applications.",
        },
        {
            "key": "certifications",
            "label": "Certifications & Credentials",
            "completed": has_certifications,
            "required": False,
            "weight": OPTIONAL_WEIGHTS["certifications"],
            "target_section": "Certifications & Credentials",
            "guidance": "Add verified certifications (+3%) to validate specialized competencies.",
        },
        {
            "key": "links",
            "label": "LinkedIn / GitHub / Portfolio Links",
            "completed": has_links,
            "required": False,
            "weight": OPTIONAL_WEIGHTS["links"],
            "target_section": "Personal & Academic Information",
            "guidance": "Add LinkedIn, GitHub, or Portfolio links (+3%) to strengthen your online presence.",
        },
    ]

    missing_mandatory_keys = []
    missing_mandatory_details = []
    completed_sections = []
    incomplete_sections = []
    optional_completed_keys = []
    optional_suggestions = []

    for item in checklist:
        if item["completed"]:
            completed_sections.append(item["label"])
            if not item["required"]:
                optional_completed_keys.append(item["key"])
        else:
            if item["required"]:
                missing_mandatory_keys.append(item["key"])
                missing_mandatory_details.append({
                    "key": item["key"],
                    "label": item["label"],
                    "target_section": item["target_section"],
                    "guidance": item["guidance"],
                })
                incomplete_sections.append(item["label"])
            else:
                optional_suggestions.append({
                    "key": item["key"],
                    "label": item["label"],
                    "weight": item["weight"],
                    "target_section": item["target_section"],
                    "suggestion": item["guidance"],
                })

    # Eligibility condition:
    # 1. All mandatory fields present (missing_mandatory_keys == 0)
    # 2. Overall profile completion >= 85.0%
    # 3. Profile changes saved in database
    is_eligible = bool(
        len(missing_mandatory_keys) == 0
        and total_score >= ELIGIBILITY_THRESHOLD
        and is_profile_saved
    )

    return {
        "percentage": round(total_score, 2),
        "mandatory_score": round(mandatory_score, 2),
        "optional_score": round(optional_score, 2),
        "is_eligible": is_eligible,
        "eligibility_threshold": ELIGIBILITY_THRESHOLD,
        "is_profile_saved": is_profile_saved,
        "has_resume": has_resume,
        "has_name": has_name,
        "has_email": has_email,
        "has_phone": has_phone,
        "has_summary": has_summary,
        "has_education": has_education,
        "has_skills": has_skills,
        "mandatory_completed": [item["key"] for item in checklist if item["required"] and item["completed"]],
        "missing_mandatory_fields": missing_mandatory_keys,
        "missing_required_fields": missing_mandatory_keys,  # backwards compatibility
        "missing_mandatory_details": missing_mandatory_details,
        "completed_sections": completed_sections,
        "incomplete_sections": incomplete_sections,
        "optional_completed": optional_completed_keys,
        "optional_suggestions": optional_suggestions,
        "checklist": checklist,
    }


def prefill_profile_from_parsed_candidate(
    user: User,
    profile: CandidateProfile,
    parsed_cand: Any,
    db: Session,
) -> dict[str, Any]:
    """Populates candidate profile using extracted resume data without silently
    overwriting manually edited fields or existing non-empty values.
    """
    import json
    import uuid

    manually_edited: set[str] = set()
    if profile.manually_edited_fields:
        try:
            manually_edited = set(json.loads(profile.manually_edited_fields))
        except Exception:
            pass

    prefilled_fields = []

    # 1. Name
    if parsed_cand.name and parsed_cand.name.lower() not in ("candidate", "resume", "curriculum vitae"):
        if "name" not in manually_edited and (not user.full_name or user.full_name.lower() == "candidate"):
            user.full_name = parsed_cand.name
            prefilled_fields.append("name")

    # 2. Phone
    if parsed_cand.phone and "phone" not in manually_edited and not user.phone:
        user.phone = parsed_cand.phone
        prefilled_fields.append("phone")

    # 3. Summary
    if parsed_cand.summary and "summary" not in manually_edited and "about" not in manually_edited and not profile.summary:
        profile.summary = parsed_cand.summary
        prefilled_fields.append("summary")

    # 4. Education
    if parsed_cand.college and "college" not in manually_edited and not profile.college:
        profile.college = parsed_cand.college
        prefilled_fields.append("college")

    if parsed_cand.degree and "degree" not in manually_edited and not profile.degree:
        profile.degree = parsed_cand.degree
        prefilled_fields.append("degree")

    if parsed_cand.graduation_year and "graduation_year" not in manually_edited and not profile.graduation_year:
        profile.graduation_year = parsed_cand.graduation_year
        prefilled_fields.append("graduation_year")

    if parsed_cand.education_summary and "education_summary" not in manually_edited and not profile.education_summary:
        profile.education_summary = parsed_cand.education_summary
        prefilled_fields.append("education_summary")

    # 5. Experience
    if parsed_cand.total_experience_years is not None and "total_experience_years" not in manually_edited and not profile.total_experience_years:
        profile.total_experience_years = parsed_cand.total_experience_years
        prefilled_fields.append("total_experience_years")

    # 6. Location
    if parsed_cand.location and "location" not in manually_edited and not profile.location:
        profile.location = parsed_cand.location
        prefilled_fields.append("location")

    # 7. URLs
    if getattr(parsed_cand, "linkedin_url", None) and "linkedin_url" not in manually_edited and not profile.linkedin_url:
        profile.linkedin_url = parsed_cand.linkedin_url
        prefilled_fields.append("linkedin_url")

    if getattr(parsed_cand, "github_url", None) and "github_url" not in manually_edited and not profile.github_url:
        profile.github_url = parsed_cand.github_url
        prefilled_fields.append("github_url")

    if getattr(parsed_cand, "portfolio_url", None) and "portfolio_url" not in manually_edited and not profile.portfolio_url:
        profile.portfolio_url = parsed_cand.portfolio_url
        prefilled_fields.append("portfolio_url")

    # 8. Certifications
    if getattr(parsed_cand, "certifications", None) and "certifications" not in manually_edited:
        existing_certs = []
        if profile.certifications_data:
            try:
                existing_certs = json.loads(profile.certifications_data)
            except Exception:
                pass
        if not existing_certs and parsed_cand.certifications:
            new_certs = [
                {"id": f"cert_{uuid.uuid4().hex[:8]}", "name": c, "issuer": "", "issueDate": ""}
                for c in parsed_cand.certifications
            ]
            profile.certifications_data = json.dumps(new_certs)
            prefilled_fields.append("certifications")

    # 9. Experience entries
    if getattr(parsed_cand, "experience_entries", None) and "experience" not in manually_edited:
        existing_exp = []
        if profile.experience_data:
            try:
                existing_exp = json.loads(profile.experience_data)
            except Exception:
                pass
        if not existing_exp and parsed_cand.experience_entries:
            new_exp = []
            for e in parsed_cand.experience_entries:
                new_exp.append({
                    "id": f"exp_{uuid.uuid4().hex[:8]}",
                    "title": e.get("title", ""),
                    "company": e.get("company", ""),
                    "location": e.get("location", ""),
                    "startDate": e.get("startDate", ""),
                    "endDate": e.get("endDate", ""),
                    "isCurrent": e.get("isCurrent", False),
                    "description": e.get("description", ""),
                })
            profile.experience_data = json.dumps(new_exp)
            prefilled_fields.append("experience")

    # 10. Project entries
    if getattr(parsed_cand, "project_entries", None) and "projects" not in manually_edited:
        existing_proj = []
        if profile.projects_data:
            try:
                existing_proj = json.loads(profile.projects_data)
            except Exception:
                pass
        if not existing_proj and parsed_cand.project_entries:
            new_proj = []
            for p in parsed_cand.project_entries:
                new_proj.append({
                    "id": f"proj_{uuid.uuid4().hex[:8]}",
                    "title": p.get("title", ""),
                    "description": p.get("description", ""),
                    "techStack": p.get("techStack", ""),
                    "repoUrl": p.get("repoUrl", ""),
                    "demoUrl": p.get("demoUrl", ""),
                })
            profile.projects_data = json.dumps(new_proj)
            prefilled_fields.append("projects")

    # 11. Skills (Add newly found skills, do not overwrite/delete existing)
    from app.services.scoring.skill_matcher import normalize_skill
    from app.db.models.skill import Skill
    for sk_name in parsed_cand.skills:
        if not sk_name or not str(sk_name).strip():
            continue
        norm = normalize_skill(str(sk_name))
        skill_obj = db.query(Skill).filter(Skill.normalized_name == norm).first()
        if not skill_obj:
            skill_obj = Skill(name=str(sk_name).strip(), normalized_name=norm)
            db.add(skill_obj)
            db.flush()

        existing_cs = (
            db.query(CandidateSkill)
            .filter(
                CandidateSkill.candidate_id == profile.id,
                CandidateSkill.skill_id == skill_obj.id,
            )
            .first()
        )
        if not existing_cs:
            db.add(CandidateSkill(candidate_id=profile.id, skill_id=skill_obj.id, source="resume"))

    return {
        "prefilled_fields": prefilled_fields,
        "skills_count": len(parsed_cand.skills),
    }
