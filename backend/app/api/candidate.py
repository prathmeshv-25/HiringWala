from datetime import date, datetime, timedelta, timezone
import json
import logging
import os
import re
import uuid
from typing import Annotated
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import rate_limit
from app.core.security import get_current_user, require_role
from app.db.models.application import Application
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.interview import Interview
from app.db.models.offer import Offer
from app.db.models.resume import Resume
from app.db.models.skill import CandidateSkill, Skill
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.schemas.consent import (
    ConsentGrantRequest,
    ConsentType,
    ConsentWithdrawRequest,
)
from app.services.audit.audit_service import record_audit_log
from app.services.consent import (
    ConsentRequiredError,
    ConsentService,
    ConsentVerificationError,
)
from app.services.embedding_worker import (
    enqueue_resume_embedding_job_if_consented,
    schedule_candidate_resumes_after_consent_grant,
)

logger = logging.getLogger("hiringwala.candidate")
from app.services.llm.llm_service import (
    UnsupportedLLMProviderError,
    extract_candidate_from_text,
)
from app.services.parsing.resume_extractor import extract_resume_text
from app.services.profile.profile_completeness_service import (
    calculate_profile_completeness,
    prefill_profile_from_parsed_candidate,
)
from app.services.scoring.skill_matcher import normalize_skill
from app.services.storage.avatar_image_service import MAX_AVATAR_UPLOAD_BYTES
from app.services.storage.storage_service import (
    append_avatar_version,
    cleanup_temporary_resume_file,
    cleanup_uncommitted_upload,
    create_supabase_signed_url,
    delete_from_storage,
    download_from_supabase_storage,
    get_avatars_bucket,
    read_private_storage_bytes,
    resolve_user_avatar_delivery,
    save_candidate_avatar,
    save_uploaded_resume,
    StorageDeleteError,
    validate_safe_local_storage_path,
    validate_supabase_object_path,
)

from pathlib import Path

router = APIRouter(prefix="/candidate", tags=["Candidate"])

STORAGE_DIR = Path(__file__).resolve().parent.parent.parent / "storage"
CANDIDATE_META_FILE = STORAGE_DIR / "candidate_metadata.json"


def _get_candidate_meta(user_id: str) -> dict:
    try:
        if CANDIDATE_META_FILE.exists():
            with open(CANDIDATE_META_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get(user_id, {})
    except Exception:
        pass
    return {}


def _save_candidate_meta(user_id: str, updates: dict):
    try:
        STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        data = {}
        if CANDIDATE_META_FILE.exists():
            with open(CANDIDATE_META_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        data.setdefault(user_id, {}).update(updates)
        with open(CANDIDATE_META_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print(f"Warning: Failed to save candidate metadata: {e}")


def _get_list_data(profile: CandidateProfile | None, field_name: str, user_id: str, meta_key: str) -> list:
    if profile:
        raw = getattr(profile, field_name, None)
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return parsed
            except Exception:
                pass
    meta = _get_candidate_meta(user_id)
    return meta.get(meta_key, [])


@router.get("/profile", response_model=dict)
def get_candidate_profile(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        profile = CandidateProfile(user_id=current_user.id)
        db.add(profile)
        db.flush()

    skills_list = [cs.skill.name for cs in profile.skills if cs.skill]
    experience = _get_list_data(profile, "experience_data", str(current_user.id), "experience")
    projects = _get_list_data(profile, "projects_data", str(current_user.id), "projects")
    certifications = _get_list_data(profile, "certifications_data", str(current_user.id), "certifications")

    # Check latest resume
    latest_resume = (
        db.query(Resume)
        .filter(Resume.candidate_id == current_user.id)
        .order_by(Resume.created_at.desc())
        .first()
    )

    completeness = calculate_profile_completeness(current_user, db)

    manually_edited = []
    if profile.manually_edited_fields:
        try:
            manually_edited = json.loads(profile.manually_edited_fields)
        except Exception:
            manually_edited = []

    languages_data = []
    if profile.languages:
        try:
            parsed_lang = json.loads(profile.languages)
            if isinstance(parsed_lang, list):
                languages_data = parsed_lang
        except Exception:
            languages_data = []

    _, resolved_avatar_url = resolve_user_avatar_delivery(
        current_user,
        local_stream_url="/api/candidate/avatar",
        expires_in=300,
    )
    if response is not None and (current_user.avatar_storage_provider or "").lower() == "supabase" and current_user.avatar_storage_path:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Referrer-Policy"] = "no-referrer"

    return {
        "success": True,
        "data": {
            "id": str(current_user.id),
            "email": current_user.email,
            "name": current_user.full_name,
            "phone": current_user.phone or "",
            "avatar_url": resolved_avatar_url,
            "hasAvatar": bool(current_user.avatar_storage_path),
            "avatarUrl": resolved_avatar_url,
            "headline": profile.headline or "",
            "summary": profile.summary or "",
            "about": profile.summary or profile.headline or "",
            "total_experience_years": profile.total_experience_years if profile.total_experience_years is not None else 0,
            "experienceYrs": profile.total_experience_years if profile.total_experience_years is not None else 0,
            "education_summary": profile.education_summary or "",
            "location": profile.location or "",
            "work_authorization": profile.work_authorization or "",
            "college": profile.college or "",
            "degree": profile.degree or "",
            "graduation_year": profile.graduation_year,
            "graduationYear": profile.graduation_year or "",
            "linkedin_url": profile.linkedin_url or "",
            "linkedinUrl": profile.linkedin_url or "",
            "github_url": profile.github_url or "",
            "githubUrl": profile.github_url or "",
            "portfolio_url": profile.portfolio_url or "",
            "portfolioUrl": profile.portfolio_url or "",
            "date_of_birth": profile.date_of_birth.isoformat() if profile.date_of_birth else None,
            "dateOfBirth": profile.date_of_birth.isoformat() if profile.date_of_birth else None,
            "gender": profile.gender or "",
            "languages": languages_data,
            "languages_list": [item["language"] if isinstance(item, dict) else str(item) for item in languages_data],
            "skills": skills_list,
            "experience": experience,
            "projects": projects,
            "certifications": certifications,
            "manually_edited_fields": manually_edited,
            "completeness": completeness,
            "completion_percentage": completeness["percentage"],
            "is_eligible": completeness["is_eligible"],
            "resume": {
                "id": str(latest_resume.id),
                "filename": latest_resume.filename,
                "file_type": latest_resume.file_type,
                "file_size": latest_resume.file_size,
                "extraction_status": latest_resume.extraction_status,
                "extraction_confidence": latest_resume.extraction_confidence,
                "error_message": latest_resume.error_message,
                "created_at": latest_resume.created_at.isoformat() if latest_resume.created_at else None,
                "url": f"/api/resumes/{latest_resume.id}/download",
            } if latest_resume else None,
        },
    }


@router.put("/profile", response_model=dict)
@router.patch("/profile", response_model=dict)
def update_candidate_profile(
    body: dict,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        profile = CandidateProfile(user_id=current_user.id)
        db.add(profile)
        db.flush()

    manually_edited: set[str] = set()
    if profile.manually_edited_fields:
        try:
            parsed = json.loads(profile.manually_edited_fields)
            if isinstance(parsed, list):
                manually_edited = set(parsed)
        except Exception:
            pass

    if "name" in body:
        current_user.full_name = str(body["name"]).strip()
        manually_edited.add("name")
    if "phone" in body:
        current_user.phone = str(body["phone"]).strip() if body["phone"] else None
        manually_edited.add("phone")
    if "headline" in body:
        profile.headline = body["headline"]
        manually_edited.add("headline")
    if "summary" in body:
        profile.summary = body["summary"]
        manually_edited.add("summary")
    elif "about" in body:
        profile.summary = body["about"]
        manually_edited.add("summary")
        manually_edited.add("about")

    if "total_experience_years" in body and body["total_experience_years"] is not None:
        try:
            profile.total_experience_years = float(body["total_experience_years"])
            manually_edited.add("total_experience_years")
        except ValueError:
            pass
    elif "experienceYrs" in body and body["experienceYrs"] is not None:
        try:
            profile.total_experience_years = float(body["experienceYrs"])
            manually_edited.add("total_experience_years")
        except ValueError:
            pass

    if "education_summary" in body:
        profile.education_summary = body["education_summary"]
        manually_edited.add("education_summary")
    if "location" in body:
        profile.location = body["location"]
        manually_edited.add("location")
    if "work_authorization" in body:
        profile.work_authorization = body["work_authorization"]
        manually_edited.add("work_authorization")
    if "college" in body:
        profile.college = body["college"]
        manually_edited.add("college")
    if "degree" in body:
        profile.degree = body["degree"]
        manually_edited.add("degree")

    if "graduation_year" in body and body["graduation_year"]:
        try:
            profile.graduation_year = int(body["graduation_year"])
            manually_edited.add("graduation_year")
        except ValueError:
            pass
    elif "graduationYear" in body and body["graduationYear"]:
        try:
            profile.graduation_year = int(body["graduationYear"])
            manually_edited.add("graduation_year")
        except ValueError:
            pass

    if "linkedin_url" in body:
        profile.linkedin_url = body["linkedin_url"]
        manually_edited.add("linkedin_url")
    elif "linkedinUrl" in body:
        profile.linkedin_url = body["linkedinUrl"]
        manually_edited.add("linkedin_url")

    if "github_url" in body:
        profile.github_url = body["github_url"]
        manually_edited.add("github_url")
    elif "githubUrl" in body:
        profile.github_url = body["githubUrl"]
        manually_edited.add("github_url")

    if "portfolio_url" in body:
        profile.portfolio_url = body["portfolio_url"]
        manually_edited.add("portfolio_url")
    elif "portfolioUrl" in body:
        profile.portfolio_url = body["portfolioUrl"]
        manually_edited.add("portfolio_url")

    # Date of birth handling & future date validation
    dob_val = body.get("date_of_birth") if "date_of_birth" in body else body.get("dateOfBirth")
    if "date_of_birth" in body or "dateOfBirth" in body:
        if not dob_val:
            profile.date_of_birth = None
            manually_edited.add("date_of_birth")
        else:
            try:
                if isinstance(dob_val, str):
                    parsed_dob = date.fromisoformat(dob_val.strip())
                elif isinstance(dob_val, date):
                    parsed_dob = dob_val
                else:
                    raise ValueError()
            except (ValueError, TypeError):
                raise HTTPException(
                    status_code=400,
                    detail="Invalid date format for Date of Birth. Expected YYYY-MM-DD.",
                )

            if parsed_dob > date.today():
                raise HTTPException(
                    status_code=400,
                    detail="Date of birth cannot be in the future.",
                )
            if parsed_dob.year < 1920:
                raise HTTPException(
                    status_code=400,
                    detail="Please provide a valid Date of Birth.",
                )
            profile.date_of_birth = parsed_dob
            manually_edited.add("date_of_birth")

    # Gender selection (optional, includes 'Prefer not to say')
    if "gender" in body:
        g_val = body["gender"]
        if g_val is None or str(g_val).strip() == "":
            profile.gender = None
        else:
            g_str = str(g_val).strip()
            profile.gender = g_str
        manually_edited.add("gender")

    # Languages handling (structured JSON list with proficiency levels)
    if "languages" in body:
        lang_input = body["languages"]
        if lang_input is None:
            profile.languages = None
        elif isinstance(lang_input, list):
            norm_langs = []
            for item in lang_input:
                if isinstance(item, str) and item.strip():
                    norm_langs.append({"language": item.strip(), "proficiency": "Intermediate"})
                elif isinstance(item, dict) and item.get("language"):
                    lang_name = str(item["language"]).strip()
                    if lang_name:
                        prof_val = str(item.get("proficiency") or "Intermediate").strip()
                        norm_langs.append({"language": lang_name, "proficiency": prof_val})
            profile.languages = json.dumps(norm_langs)
        manually_edited.add("languages")

    # Update skills if explicitly provided as list
    if "skills" in body and isinstance(body["skills"], list):
        manually_edited.add("skills")
        db.query(CandidateSkill).filter(CandidateSkill.candidate_id == profile.id).delete()
        for sk_name in body["skills"]:
            if not sk_name or not str(sk_name).strip():
                continue
            norm = normalize_skill(str(sk_name))
            skill = db.query(Skill).filter(Skill.normalized_name == norm).first()
            if not skill:
                skill = Skill(name=str(sk_name).strip(), normalized_name=norm)
                db.add(skill)
                db.flush()
            cand_skill = CandidateSkill(
                candidate_id=profile.id,
                skill_id=skill.id,
                source="self_reported",
            )
            db.add(cand_skill)

    # Persist sections
    if "experience" in body and isinstance(body["experience"], list):
        profile.experience_data = json.dumps(body["experience"])
        _save_candidate_meta(str(current_user.id), {"experience": body["experience"]})
        manually_edited.add("experience")

    if "projects" in body and isinstance(body["projects"], list):
        profile.projects_data = json.dumps(body["projects"])
        _save_candidate_meta(str(current_user.id), {"projects": body["projects"]})
        manually_edited.add("projects")

    if "certifications" in body and isinstance(body["certifications"], list):
        profile.certifications_data = json.dumps(body["certifications"])
        _save_candidate_meta(str(current_user.id), {"certifications": body["certifications"]})
        manually_edited.add("certifications")

    try:
        profile.manually_edited_fields = json.dumps(list(manually_edited))

        record_audit_log(
            db=db,
            action="candidate_profile_updated",
            entity_type="candidate_profile",
            entity_id=profile.id,
            user_id=current_user.id,
            request=request,
        )

        db.commit()
        db.refresh(current_user)
        db.refresh(profile)
    except Exception:
        db.rollback()
        raise
    return get_candidate_profile(current_user=current_user, response=response, db=db)


# ── Skills CRUD Endpoints ──────────────────────────────────────────────────
@router.post("/skills", response_model=dict)
def add_candidate_skill(
    body: dict,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        profile = CandidateProfile(user_id=current_user.id)
        db.add(profile)
        db.flush()

    raw_input = body.get("skills") if "skills" in body else (body.get("skill") or body.get("name") or "")
    if isinstance(raw_input, list):
        skill_candidates = raw_input
    elif isinstance(raw_input, str):
        skill_candidates = re.split(r"[,;\n]+", raw_input)
    else:
        skill_candidates = []

    skill_names = []
    seen_norms = set()
    for sk in skill_candidates:
        s_clean = str(sk).strip()
        if not s_clean:
            continue
        n = normalize_skill(s_clean)
        if n and n not in seen_norms:
            seen_norms.add(n)
            skill_names.append(s_clean)

    if not skill_names:
        raise HTTPException(status_code=400, detail="Skill name is required.")

    added_any = False
    for s_name in skill_names:
        norm = normalize_skill(s_name)
        skill = db.query(Skill).filter(Skill.normalized_name == norm).first()
        if not skill:
            skill = Skill(name=s_name, normalized_name=norm)
            db.add(skill)
            db.flush()

        existing = (
            db.query(CandidateSkill)
            .filter(CandidateSkill.candidate_id == profile.id, CandidateSkill.skill_id == skill.id)
            .first()
        )
        if not existing:
            db.add(CandidateSkill(candidate_id=profile.id, skill_id=skill.id, source="self_reported"))
            added_any = True

    if added_any:
        db.commit()

    db.refresh(profile)
    skills = [cs.skill.name for cs in profile.skills if cs.skill]
    return {"success": True, "skills": skills, "message": "Skills added successfully."}


@router.delete("/skills/{skill_id_or_name}", response_model=dict)
def delete_candidate_skill(
    skill_id_or_name: str,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        return {"success": True, "skills": []}

    target_uuid = None
    try:
        target_uuid = uuid.UUID(skill_id_or_name)
    except (ValueError, TypeError, AttributeError):
        target_uuid = None

    if target_uuid:
        matching_skills = (
            db.query(CandidateSkill)
            .filter(
                CandidateSkill.candidate_id == profile.id,
                (CandidateSkill.id == target_uuid) | (CandidateSkill.skill_id == target_uuid),
            )
            .all()
        )
    else:
        norm = normalize_skill(skill_id_or_name)
        matching_skills = (
            db.query(CandidateSkill)
            .join(Skill)
            .filter(
                CandidateSkill.candidate_id == profile.id,
                (Skill.normalized_name == norm)
                | (Skill.name.ilike(skill_id_or_name.strip())),
            )
            .all()
        )

    for cs in matching_skills:
        db.delete(cs)

    if matching_skills:
        db.commit()

    db.refresh(profile)
    skills = [s.skill.name for s in profile.skills if s.skill]
    return {"success": True, "skills": skills, "message": "Skill removed successfully."}


# ── Experience CRUD Endpoints ──────────────────────────────────────────────
# ── Experience CRUD Endpoints ──────────────────────────────────────────────
@router.get("/experience", response_model=dict)
def get_candidate_experience(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    exp_list = _get_list_data(profile, "experience_data", str(current_user.id), "experience")
    return {"success": True, "experience": exp_list}


@router.post("/experience", response_model=dict)
def add_candidate_experience(
    body: dict,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        profile = CandidateProfile(user_id=current_user.id)
        db.add(profile)
        db.flush()

    exp_list = _get_list_data(profile, "experience_data", str(current_user.id), "experience")
    new_entry = {
        "id": f"exp_{uuid.uuid4().hex[:8]}",
        "title": body.get("title", ""),
        "company": body.get("company", ""),
        "location": body.get("location", ""),
        "startDate": body.get("startDate", ""),
        "endDate": body.get("endDate", ""),
        "isCurrent": body.get("isCurrent", False),
        "description": body.get("description", ""),
    }
    exp_list.append(new_entry)
    profile.experience_data = json.dumps(exp_list)

    manually_edited = set()
    if profile.manually_edited_fields:
        try:
            manually_edited = set(json.loads(profile.manually_edited_fields))
        except Exception:
            pass
    manually_edited.add("experience")
    profile.manually_edited_fields = json.dumps(list(manually_edited))

    _save_candidate_meta(str(current_user.id), {"experience": exp_list})
    db.commit()
    db.refresh(profile)
    return {"success": True, "experience": exp_list, "data": new_entry}


@router.patch("/experience/{exp_id}", response_model=dict)
def update_candidate_experience(
    exp_id: str,
    body: dict,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        raise HTTPException(status_code=404, detail="Candidate profile not found.")

    exp_list = _get_list_data(profile, "experience_data", str(current_user.id), "experience")
    updated = False
    for item in exp_list:
        if item.get("id") == exp_id:
            item.update({k: v for k, v in body.items() if k != "id"})
            updated = True
            break
    if not updated:
        raise HTTPException(status_code=404, detail="Experience record not found.")

    profile.experience_data = json.dumps(exp_list)
    manually_edited = set()
    if profile.manually_edited_fields:
        try:
            manually_edited = set(json.loads(profile.manually_edited_fields))
        except Exception:
            pass
    manually_edited.add("experience")
    profile.manually_edited_fields = json.dumps(list(manually_edited))

    _save_candidate_meta(str(current_user.id), {"experience": exp_list})
    db.commit()
    db.refresh(profile)
    return {"success": True, "experience": exp_list}


@router.delete("/experience/{exp_id}", response_model=dict)
def delete_candidate_experience(
    exp_id: str,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        return {"success": True, "experience": [], "message": "Experience entry deleted."}

    exp_list = _get_list_data(profile, "experience_data", str(current_user.id), "experience")
    filtered = [e for e in exp_list if e.get("id") != exp_id]
    profile.experience_data = json.dumps(filtered)

    manually_edited = set()
    if profile.manually_edited_fields:
        try:
            manually_edited = set(json.loads(profile.manually_edited_fields))
        except Exception:
            pass
    manually_edited.add("experience")
    profile.manually_edited_fields = json.dumps(list(manually_edited))

    _save_candidate_meta(str(current_user.id), {"experience": filtered})
    db.commit()
    db.refresh(profile)
    return {"success": True, "experience": filtered, "message": "Experience entry deleted."}


# ── Projects CRUD Endpoints ────────────────────────────────────────────────
@router.get("/projects", response_model=dict)
def get_candidate_projects(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    proj_list = _get_list_data(profile, "projects_data", str(current_user.id), "projects")
    return {"success": True, "projects": proj_list}


@router.post("/projects", response_model=dict)
def add_candidate_project(
    body: dict,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        profile = CandidateProfile(user_id=current_user.id)
        db.add(profile)
        db.flush()

    proj_list = _get_list_data(profile, "projects_data", str(current_user.id), "projects")
    new_entry = {
        "id": f"proj_{uuid.uuid4().hex[:8]}",
        "title": body.get("title", ""),
        "description": body.get("description", ""),
        "techStack": body.get("techStack", ""),
        "repoUrl": body.get("repoUrl", ""),
        "demoUrl": body.get("demoUrl", ""),
    }
    proj_list.append(new_entry)
    profile.projects_data = json.dumps(proj_list)

    manually_edited = set()
    if profile.manually_edited_fields:
        try:
            manually_edited = set(json.loads(profile.manually_edited_fields))
        except Exception:
            pass
    manually_edited.add("projects")
    profile.manually_edited_fields = json.dumps(list(manually_edited))

    _save_candidate_meta(str(current_user.id), {"projects": proj_list})
    db.commit()
    db.refresh(profile)
    return {"success": True, "projects": proj_list, "data": new_entry}


@router.patch("/projects/{proj_id}", response_model=dict)
def update_candidate_project(
    proj_id: str,
    body: dict,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        raise HTTPException(status_code=404, detail="Candidate profile not found.")

    proj_list = _get_list_data(profile, "projects_data", str(current_user.id), "projects")
    updated = False
    for item in proj_list:
        if item.get("id") == proj_id:
            item.update({k: v for k, v in body.items() if k != "id"})
            updated = True
            break
    if not updated:
        raise HTTPException(status_code=404, detail="Project record not found.")

    profile.projects_data = json.dumps(proj_list)
    manually_edited = set()
    if profile.manually_edited_fields:
        try:
            manually_edited = set(json.loads(profile.manually_edited_fields))
        except Exception:
            pass
    manually_edited.add("projects")
    profile.manually_edited_fields = json.dumps(list(manually_edited))

    _save_candidate_meta(str(current_user.id), {"projects": proj_list})
    db.commit()
    db.refresh(profile)
    return {"success": True, "projects": proj_list}


@router.delete("/projects/{proj_id}", response_model=dict)
def delete_candidate_project(
    proj_id: str,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        return {"success": True, "projects": [], "message": "Project entry deleted."}

    proj_list = _get_list_data(profile, "projects_data", str(current_user.id), "projects")
    filtered = [p for p in proj_list if p.get("id") != proj_id]
    profile.projects_data = json.dumps(filtered)

    manually_edited = set()
    if profile.manually_edited_fields:
        try:
            manually_edited = set(json.loads(profile.manually_edited_fields))
        except Exception:
            pass
    manually_edited.add("projects")
    profile.manually_edited_fields = json.dumps(list(manually_edited))

    _save_candidate_meta(str(current_user.id), {"projects": filtered})
    db.commit()
    db.refresh(profile)
    return {"success": True, "projects": filtered, "message": "Project entry deleted."}


# ── Certifications CRUD Endpoints ──────────────────────────────────────────
@router.get("/certifications", response_model=dict)
def get_candidate_certifications(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    cert_list = _get_list_data(profile, "certifications_data", str(current_user.id), "certifications")
    return {"success": True, "certifications": cert_list}


@router.post("/certifications", response_model=dict)
def add_candidate_certification(
    body: dict,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        profile = CandidateProfile(user_id=current_user.id)
        db.add(profile)
        db.flush()

    cert_list = _get_list_data(profile, "certifications_data", str(current_user.id), "certifications")
    new_entry = {
        "id": f"cert_{uuid.uuid4().hex[:8]}",
        "name": body.get("name") or body.get("title") or "",
        "issuer": body.get("issuer") or body.get("organization") or "",
        "issueDate": body.get("issueDate") or body.get("date") or "",
        "expiryDate": body.get("expiryDate") or "",
        "credentialUrl": body.get("credentialUrl") or body.get("url") or "",
    }
    cert_list.append(new_entry)
    profile.certifications_data = json.dumps(cert_list)

    manually_edited = set()
    if profile.manually_edited_fields:
        try:
            manually_edited = set(json.loads(profile.manually_edited_fields))
        except Exception:
            pass
    manually_edited.add("certifications")
    profile.manually_edited_fields = json.dumps(list(manually_edited))

    _save_candidate_meta(str(current_user.id), {"certifications": cert_list})
    db.commit()
    db.refresh(profile)
    return {"success": True, "certifications": cert_list, "data": new_entry}


@router.patch("/certifications/{cert_id}", response_model=dict)
def update_candidate_certification(
    cert_id: str,
    body: dict,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        raise HTTPException(status_code=404, detail="Candidate profile not found.")

    cert_list = _get_list_data(profile, "certifications_data", str(current_user.id), "certifications")
    updated = False
    for item in cert_list:
        if item.get("id") == cert_id:
            item.update({k: v for k, v in body.items() if k != "id"})
            updated = True
            break
    if not updated:
        raise HTTPException(status_code=404, detail="Certification record not found.")

    profile.certifications_data = json.dumps(cert_list)
    manually_edited = set()
    if profile.manually_edited_fields:
        try:
            manually_edited = set(json.loads(profile.manually_edited_fields))
        except Exception:
            pass
    manually_edited.add("certifications")
    profile.manually_edited_fields = json.dumps(list(manually_edited))

    _save_candidate_meta(str(current_user.id), {"certifications": cert_list})
    db.commit()
    db.refresh(profile)
    return {"success": True, "certifications": cert_list}


@router.delete("/certifications/{cert_id}", response_model=dict)
def delete_candidate_certification(
    cert_id: str,
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    profile = current_user.candidate_profile
    if not profile:
        return {"success": True, "certifications": [], "message": "Certification deleted."}

    cert_list = _get_list_data(profile, "certifications_data", str(current_user.id), "certifications")
    filtered = [c for c in cert_list if c.get("id") != cert_id]
    profile.certifications_data = json.dumps(filtered)

    manually_edited = set()
    if profile.manually_edited_fields:
        try:
            manually_edited = set(json.loads(profile.manually_edited_fields))
        except Exception:
            pass
    manually_edited.add("certifications")
    profile.manually_edited_fields = json.dumps(list(manually_edited))

    _save_candidate_meta(str(current_user.id), {"certifications": filtered})
    db.commit()
    db.refresh(profile)
    return {"success": True, "certifications": filtered, "message": "Certification deleted."}


# ── Eligibility Verification Endpoint ──────────────────────────────────────
@router.get("/eligibility", response_model=dict)
def get_candidate_eligibility(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Authoritative server-side evaluation of candidate profile completeness and application eligibility."""
    completeness = calculate_profile_completeness(current_user, db)
    return {
        "success": True,
        "is_eligible": completeness["is_eligible"],
        "completion_percentage": completeness["percentage"],
        "data": completeness,
    }


# ── Resume Upload & Extraction ─────────────────────────────────────────────
@router.post("/resume", response_model=dict, dependencies=[Depends(rate_limit(times=20, seconds=60, prefix="cand_resume_upload"))])
@router.post("/upload-resume", response_model=dict, dependencies=[Depends(rate_limit(times=20, seconds=60, prefix="cand_resume_upload"))])
@router.post("/extract-text", response_model=dict, dependencies=[Depends(rate_limit(times=20, seconds=60, prefix="cand_resume_upload"))])
async def upload_candidate_resume(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile | None = None,
    resume: UploadFile | None = None,
):
    """Uploads resume, validates magic bytes, extracts text, safely prefills empty profile fields without overwriting user edits."""
    upload_file = file or resume
    if not upload_file:
        raise HTTPException(status_code=400, detail="No resume file was uploaded.")

    target_candidate_id = current_user.id

    (
        dest_path,
        sanitized_filename,
        file_type,
        file_size,
        sha256_hash,
        storage_provider,
        storage_path,
        storage_bucket,
    ) = await save_uploaded_resume(upload_file, candidate_id=target_candidate_id)

    persisted_to_db = False
    try:
        # Multi-format extraction with graceful failure handling before opening DB write locks
        parsed_candidate = None
        llm_meta: dict = {}
        extraction_status = "completed"
        extraction_method = None
        extraction_confidence = 1.0
        raw_text = ""
        error_message = None

        try:
            extraction = extract_resume_text(dest_path, file_type)
            extraction_status = extraction.status
            extraction_method = extraction.method
            extraction_confidence = extraction.confidence
            raw_text = extraction.text or ""
            error_message = extraction.error_message

            if raw_text.strip():
                ConsentService.end_clean_read_transaction(db)
                parsed_candidate = await extract_candidate_from_text(
                    raw_text,
                    db=db,
                    candidate_id=target_candidate_id,
                    allow_local_fallback=True,
                    extraction_meta=llm_meta,
                )
        except (ConsentRequiredError, ConsentVerificationError, UnsupportedLLMProviderError):
            raise
        except Exception as ext_err:
            extraction_status = "failed"
            extraction_confidence = 0.0
            error_message = str(ext_err)

        # Fresh persistence transaction + candidate-row lock synchronized across upload/withdrawal/deletion
        ConsentService.end_clean_read_transaction(db)
        if llm_meta.get("used_gemini"):
            owner_user = ConsentService.verify_consent_for_locked_persistence(
                db,
                target_candidate_id,
                provider="gemini",
            )
        else:
            owner_user = ConsentService.lock_active_user_for_persistence(
                db,
                target_candidate_id,
            )

        # Unmark previous primary resumes only after external AI calls & consent check complete
        db.query(Resume).filter(
            Resume.candidate_id == target_candidate_id,
            Resume.is_primary == True,
        ).update({"is_primary": False})

        # Persist Resume record
        resume_obj = Resume(
            candidate_id=target_candidate_id,
            filename=sanitized_filename,
            file_type=file_type,
            file_size=file_size,
            storage_path=storage_path,
            storage_provider=storage_provider,
            storage_bucket=storage_bucket,
            sha256_hash=sha256_hash,
            extraction_status=extraction_status,
            extraction_method=extraction_method,
            extraction_confidence=extraction_confidence,
            raw_text=raw_text,
            parsed_data=parsed_candidate.model_dump_json() if parsed_candidate else None,
            error_message=error_message,
            is_primary=True,
        )
        db.add(resume_obj)
        db.flush()

        # Get or create candidate profile
        profile = (
            db.query(CandidateProfile)
            .filter(CandidateProfile.user_id == target_candidate_id)
            .populate_existing()
            .first()
        )
        if not profile:
            profile = CandidateProfile(user_id=target_candidate_id)
            db.add(profile)
            db.flush()

        # Safely prefill profile without overwriting manually edited fields
        prefill_result = {}
        if parsed_candidate and extraction_status != "failed":
            prefill_result = prefill_profile_from_parsed_candidate(
                user=owner_user,
                profile=profile,
                parsed_cand=parsed_candidate,
                db=db,
            )

        record_audit_log(
            db=db,
            action="resume_uploaded",
            entity_type="resume",
            entity_id=resume_obj.id,
            user_id=target_candidate_id,
            details={
                "filename": sanitized_filename,
                "extraction_confidence": extraction_confidence,
                "skills_found": len(parsed_candidate.skills) if parsed_candidate else 0,
                "storage_provider": storage_provider,
                "ai_provider_used": llm_meta.get("ai_provider_used", "local_heuristic"),
            },
            request=request,
        )

        enqueue_resume_embedding_job_if_consented(
            db,
            resume_obj,
            commit=False,
            assume_locked=True,
            consent_already_verified=bool(llm_meta.get("used_gemini")),
        )

        db.commit()
        persisted_to_db = True
        db.refresh(owner_user)
        db.refresh(profile)
        db.refresh(resume_obj)
        completeness = calculate_profile_completeness(owner_user, db)
    except Exception:
        db.rollback()
        if not persisted_to_db:
            cleanup_uncommitted_upload(
                dest_path=dest_path,
                storage_provider=storage_provider,
                storage_path=storage_path,
                storage_bucket=storage_bucket,
            )
        raise
    finally:
        if persisted_to_db and storage_provider == "supabase":
            cleanup_temporary_resume_file(dest_path, active_storage_path=storage_path)

    word_count = len(raw_text.split()) if raw_text else 0

    return {
        "success": True,
        "data": {
            "resume_id": str(resume_obj.id),
            "id": str(resume_obj.id),
            "filename": sanitized_filename,
            "resumeFilename": sanitized_filename,
            "extraction_status": extraction_status,
            "extraction_confidence": extraction_confidence,
            "ai_provider_used": llm_meta.get("ai_provider_used", "local_heuristic"),
            "used_gemini": bool(llm_meta.get("used_gemini", False)),
            "error_message": error_message,
            "skills_extracted": parsed_candidate.skills if parsed_candidate else [],
            "skills": parsed_candidate.skills if parsed_candidate else [],
            "extracted_text_preview": raw_text[:500] if raw_text else "",
            "raw_text": raw_text,
            "rawText": raw_text,
            "resume_url": f"/api/resumes/{resume_obj.id}/download",
            "resumeUrl": f"/api/resumes/{resume_obj.id}/download",
            "wordCount": word_count,
            "textLength": len(raw_text) if raw_text else 0,
            "prefilled_fields": prefill_result.get("prefilled_fields", []),
            "completeness": completeness,
            "is_eligible": completeness["is_eligible"],
            "completion_percentage": completeness["percentage"],
        },
        "message": (
            "Resume uploaded and parsed successfully."
            if extraction_status == "completed"
            else "Resume uploaded, but automatic extraction could not read text. Please complete your profile manually or retry."
        ),
    }


# ── Resume Re-Extraction / Retry Endpoint ───────────────────────────────────
@router.post("/resume/retry-extraction", response_model=dict, dependencies=[Depends(rate_limit(times=15, seconds=60, prefix="cand_retry_extract"))])
@router.post("/resume/{resume_id}/re-extract", response_model=dict, dependencies=[Depends(rate_limit(times=15, seconds=60, prefix="cand_retry_extract"))])
async def retry_resume_extraction(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    resume_id: str | None = None,
):
    """Re-runs text extraction and AI parsing for an existing resume record without overwriting manually edited fields."""
    query = db.query(Resume).filter(Resume.candidate_id == current_user.id)
    if resume_id:
        try:
            res_uuid = uuid.UUID(resume_id)
            query = query.filter(Resume.id == res_uuid)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid resume ID format.")
    else:
        query = query.order_by(Resume.created_at.desc())

    resume_obj = query.first()
    if not resume_obj:
        raise HTTPException(status_code=404, detail="No resume found to extract.")

    # Capture scalars and close initial read transaction before storage/Gemini I/O
    target_resume_id = resume_obj.id
    owner_id = resume_obj.candidate_id
    resume_filename = resume_obj.filename
    resume_file_type = resume_obj.file_type
    resume_storage_path = resume_obj.storage_path
    resume_storage_bucket = resume_obj.storage_bucket
    ConsentService.end_clean_read_transaction(db)

    # Locate resume file
    target_path = Path(resume_storage_path)
    temp_download = None
    if not target_path.exists():
        storage_dir = Path(__file__).resolve().parent.parent.parent / "storage" / "resumes"
        possible_local = storage_dir / Path(resume_storage_path).name
        if possible_local.exists():
            target_path = possible_local
        else:
            try:
                content = download_from_supabase_storage(
                    resume_storage_path, bucket=resume_storage_bucket or "resumes"
                )
                storage_dir.mkdir(parents=True, exist_ok=True)
                temp_download = storage_dir / f"retry_{uuid.uuid4()}_{resume_filename}"
                with open(temp_download, "wb") as f:
                    f.write(content)
                target_path = temp_download
            except HTTPException:
                raise
            except Exception as dl_err:
                logger.warning(
                    "Resume Supabase retrieval failed during retry-extraction (%s): %s",
                    target_resume_id,
                    type(dl_err).__name__,
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Unable to retrieve resume from storage right now.",
                ) from dl_err

    try:
        extraction = extract_resume_text(target_path, resume_file_type)
        llm_meta: dict = {}
        parsed_candidate = await extract_candidate_from_text(
            extraction.text,
            db=db,
            candidate_id=owner_id,
            allow_local_fallback=True,
            extraction_meta=llm_meta,
        )

        # Open fresh persistence transaction and synchronize with candidate-row withdrawal lock
        ConsentService.end_clean_read_transaction(db)
        if llm_meta.get("used_gemini"):
            owner_user = ConsentService.verify_consent_for_locked_persistence(
                db,
                owner_id,
                provider="gemini",
            )
        else:
            owner_user = ConsentService.lock_active_user_for_persistence(
                db,
                owner_id,
            )

        fresh_resume = (
            db.query(Resume)
            .filter(Resume.id == target_resume_id, Resume.candidate_id == owner_id)
            .populate_existing()
            .first()
        )
        if not fresh_resume:
            raise HTTPException(status_code=404, detail="Resume no longer exists.")

        fresh_resume.extraction_status = extraction.status
        fresh_resume.extraction_method = extraction.method
        fresh_resume.extraction_confidence = extraction.confidence
        fresh_resume.raw_text = extraction.text
        fresh_resume.parsed_data = parsed_candidate.model_dump_json() if parsed_candidate else None
        fresh_resume.error_message = extraction.error_message

        profile = (
            db.query(CandidateProfile)
            .filter(CandidateProfile.user_id == owner_id)
            .populate_existing()
            .first()
        )
        if not profile:
            profile = CandidateProfile(user_id=owner_id)
            db.add(profile)
            db.flush()

        prefill_result = {}
        if parsed_candidate and extraction.status != "failed":
            prefill_result = prefill_profile_from_parsed_candidate(
                user=owner_user,
                profile=profile,
                parsed_cand=parsed_candidate,
                db=db,
            )

        enqueue_resume_embedding_job_if_consented(
            db,
            fresh_resume,
            commit=False,
            assume_locked=True,
            consent_already_verified=bool(llm_meta.get("used_gemini")),
        )

        try:
            db.commit()
        except Exception:
            db.rollback()
            raise

        db.refresh(owner_user)
        db.refresh(profile)
        db.refresh(fresh_resume)

        completeness = calculate_profile_completeness(owner_user, db)

        return {
            "success": True,
            "data": {
                "resume_id": str(fresh_resume.id),
                "extraction_status": fresh_resume.extraction_status,
                "extraction_confidence": fresh_resume.extraction_confidence,
                "ai_provider_used": llm_meta.get("ai_provider_used", "local_heuristic"),
                "used_gemini": bool(llm_meta.get("used_gemini", False)),
                "prefilled_fields": prefill_result.get("prefilled_fields", []),
                "skills_extracted": parsed_candidate.skills if parsed_candidate else [],
                "completeness": completeness,
                "is_eligible": completeness["is_eligible"],
                "completion_percentage": completeness["percentage"],
            },
            "message": "Resume re-extracted successfully and profile safely updated.",
        }
    finally:
        if temp_download and temp_download.exists():
            try:
                temp_download.unlink()
            except Exception:
                pass


@router.get("/dashboard", response_model=dict)
def get_candidate_dashboard(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    apps = (
        db.query(Application)
        .filter(Application.candidate_id == current_user.id)
        .order_by(Application.created_at.desc())
        .all()
    )
    app_ids = [a.id for a in apps]

    interviews = (
        db.query(Interview)
        .filter(Interview.application_id.in_(app_ids))
        .order_by(Interview.scheduled_at.asc())
        .all()
        if app_ids else []
    )

    offers = (
        db.query(Offer)
        .filter(Offer.application_id.in_(app_ids))
        .order_by(Offer.created_at.desc())
        .all()
        if app_ids else []
    )

    applied_count = len(apps)
    under_review_count = sum(1 for a in apps if a.status in ("applied", "screening", "under_review"))
    interview_count = len(interviews)
    offer_count = len(offers)
    shortlisted_count = sum(1 for a in apps if a.status in ("shortlisted", "interview_scheduled", "interview_done", "offered", "hired"))
    rejected_count = sum(1 for a in apps if a.status == "rejected")

    applied_jobs_list = [
        {
            "id": str(a.id),
            "applicationId": str(a.id),
            "jobId": str(a.job_id) if a.job_id else "",
            "job_id": str(a.job_id) if a.job_id else "",
            "jobTitle": a.job.title if a.job else "Role",
            "job_title": a.job.title if a.job else "Role",
            "company": a.job.organization.name if a.job and a.job.organization else "Company",
            "company_name": a.job.organization.name if a.job and a.job.organization else "Company",
            "status": a.status,
            "appliedDate": a.created_at.strftime("%Y-%m-%d") if a.created_at else "",
            "applied_date": a.created_at.strftime("%b %d, %Y") if a.created_at else "",
            "applied_at": a.created_at.isoformat() if a.created_at else None,
            "matchScore": a.ai_score,
            "ai_score": a.ai_score,
            "skillMatch": a.skill_match_score,
            "resumeScore": a.resume_score,
            "finalScore": a.final_score or a.ai_score,
        }
        for a in apps
    ]

    interviews_list = [
        {
            "id": str(iv.id),
            "interview_id": str(iv.id),
            "jobTitle": iv.application.job.title if iv.application and iv.application.job else "",
            "company": iv.application.job.organization.name if iv.application and iv.application.job and iv.application.job.organization else "",
            "company_name": iv.application.job.organization.name if iv.application and iv.application.job and iv.application.job.organization else "",
            "roundName": iv.round_name,
            "round_name": iv.round_name,
            "roundType": iv.round_type,
            "round_type": iv.round_type,
            "scheduledAt": iv.scheduled_at.isoformat() if iv.scheduled_at else "",
            "scheduled_at": iv.scheduled_at.isoformat() if iv.scheduled_at else "",
            "meetingLink": iv.meeting_link,
            "meeting_link": iv.meeting_link,
            "status": iv.status,
            "interview_status": iv.status,
            "interviewer": iv.interviewer_name,
            "interviewer_name": iv.interviewer_name,
        }
        for iv in interviews
    ]

    offers_list = [
        {
            "id": str(o.id),
            "offer_id": str(o.id),
            "jobTitle": o.application.job.title if o.application and o.application.job else "",
            "company": o.application.job.organization.name if o.application and o.application.job and o.application.job.organization else "",
            "company_name": o.application.job.organization.name if o.application and o.application.job and o.application.job.organization else "",
            "designation": o.designation,
            "salary": o.offered_salary,
            "offered_salary": o.offered_salary,
            "joiningDate": o.joining_date,
            "joining_date": o.joining_date,
            "offerLetterText": o.offer_letter_text,
            "offer_letter_text": o.offer_letter_text,
            "status": o.status,
            "offer_status": o.status,
        }
        for o in offers
    ]

    return {
        "success": True,
        "data": {
            "appliedCount": applied_count,
            "underReviewCount": under_review_count,
            "interviewCount": interview_count,
            "offerCount": offer_count,
            "applicationStatus": {
                "shortlisted": shortlisted_count,
                "rejected": rejected_count,
            },
            "appliedJobs": {
                "total": applied_count,
                "list": applied_jobs_list,
            },
            "interviews": {
                "total": len(interviews_list),
                "list": interviews_list,
            },
            "offers": {
                "total": len(offers_list),
                "list": offers_list,
            },
            "recentApplications": applied_jobs_list[:5],
            "completeness": calculate_profile_completeness(current_user, db),
            "completion_percentage": calculate_profile_completeness(current_user, db)["percentage"],
        },
    }


@router.get("/data-export", response_model=dict)
def export_candidate_data(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """GDPR candidate data export."""
    profile = current_user.candidate_profile
    skills = [cs.skill.name for cs in profile.skills if cs.skill] if profile else []
    apps_export = [
        {
            "id": str(a.id),
            "job_title": a.job.title if a.job else "",
            "company": a.job.organization.name if a.job and a.job.organization else "",
            "status": a.status,
            "created_at": a.created_at.isoformat() if a.created_at else "",
            "ai_score": a.ai_score,
        }
        for a in current_user.applications or []
    ]

    try:
        record_audit_log(
            db=db,
            action="candidate_data_exported",
            entity_type="user",
            entity_id=current_user.id,
            user_id=current_user.id,
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "success": True,
        "export_metadata": {"user_id": str(current_user.id), "format": "JSON_PORTABILITY"},
        "profile": {
            "name": current_user.full_name,
            "email": current_user.email,
            "phone": current_user.phone,
            "skills": skills,
            "experience_years": profile.total_experience_years if profile else None,
            "education": profile.education_summary if profile else None,
        },
        "applications": apps_export,
    }


@router.delete("/delete-account", response_model=dict)
def delete_candidate_account(
    current_user: Annotated[User, Depends(require_role("candidate"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """GDPR Right to Erasure: removes candidate profile, resumes, and personal applications.
    Creates durable StorageDeletionJob records for all associated storage objects transactionally
    with account deletion, ensuring atomic isolation and guaranteed retryability.
    """
    user_id = current_user.id
    user_email = current_user.email
    now = datetime.now(timezone.utc)

    created_jobs: list[StorageDeletionJob] = []
    staged_files: list[tuple[Path, Path]] = []  # (staged_path, original_path)

    # 1. End any stale clean read tx and acquire the shared candidate/user row lock FIRST
    #    before enumerating resumes so concurrent uploads serialize deterministically.
    try:
        if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to synchronize account deletion transaction safely.",
            )
        locked_user = ConsentService.lock_candidate_row(db, user_id)
    except HTTPException:
        db.rollback()
        raise
    except ConsentVerificationError as lock_ver_err:
        db.rollback()
        logger.error("Account deletion transaction verification failed: %s", type(lock_ver_err).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to lock candidate account for deletion.",
        ) from lock_ver_err
    except Exception as lock_err:
        db.rollback()
        logger.error("Account deletion lock acquisition failed: %s", type(lock_err).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to lock candidate account for deletion.",
        ) from lock_err

    if not locked_user:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate account not found.",
        )

    if (locked_user.role or "").lower() != "candidate":
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Only candidate accounts may be deleted via this endpoint.",
        )

    # 2. Hold the candidate-row lock continuously through resume enumeration, job creation,
    #    embedding job cancellation, audit logging, account deletion (DB cascade), and commit.
    affected_resume_ids: list[uuid.UUID] = []
    seen_deletion_targets: set[tuple[str, str, str]] = set()
    avatar_deletion_queued = False
    avatar_job: StorageDeletionJob | None = None
    try:
        candidate_resumes = (
            db.query(Resume)
            .filter(Resume.candidate_id == user_id)
            .populate_existing()
            .all()
        )
        affected_resume_ids = [res_obj.id for res_obj in candidate_resumes]
        for res_obj in candidate_resumes:
            if not res_obj.storage_path:
                continue

            provider = res_obj.storage_provider or "local"
            path = res_obj.storage_path
            bucket = res_obj.storage_bucket or "resumes"
            dedupe_key = (provider, path, bucket)
            if dedupe_key in seen_deletion_targets:
                continue
            seen_deletion_targets.add(dedupe_key)
            target_job_path = path

            # Local staging: rename file to .deleting_* to prevent serving during transaction
            if provider == "local":
                local_p = Path(path)
                if local_p.is_file():
                    staged_p = Path(f"{path}.deleting_{uuid.uuid4().hex[:8]}")
                    try:
                        os.replace(local_p, staged_p)
                        staged_files.append((staged_p, local_p))
                        target_job_path = str(staged_p)
                    except Exception as stage_err:
                        logger.warning("Could not stage file %s for account deletion: %s", path, stage_err)

            job = StorageDeletionJob(
                storage_provider=provider,
                storage_path=target_job_path,
                storage_bucket=bucket,
                resource_type="resume",
                job_status="pending",
                retry_count=0,
                max_retries=5,
                next_retry_at=now,
            )
            db.add(job)
            created_jobs.append(job)

        avatar_raw_path = (locked_user.avatar_storage_path or "").strip()
        if avatar_raw_path:
            avatar_provider = (locked_user.avatar_storage_provider or "local").strip().lower()
            avatar_bucket = (
                (locked_user.avatar_storage_bucket or get_avatars_bucket()).strip()
                or get_avatars_bucket()
            )
            avatar_dedupe_key = (avatar_provider, avatar_raw_path, avatar_bucket)
            if avatar_dedupe_key not in seen_deletion_targets:
                seen_deletion_targets.add(avatar_dedupe_key)
                avatar_job_path: str | None = None
                try:
                    if avatar_provider == "local":
                        safe_avatar_p = validate_safe_local_storage_path(
                            avatar_raw_path,
                            require_avatars_dir=True,
                        )
                        existing_avatar_job = (
                            db.query(StorageDeletionJob)
                            .filter(
                                StorageDeletionJob.storage_provider == avatar_provider,
                                StorageDeletionJob.storage_path.in_([avatar_raw_path, str(safe_avatar_p)]),
                                StorageDeletionJob.storage_bucket == avatar_bucket,
                                StorageDeletionJob.job_status.in_(["pending", "failed", "processing"]),
                            )
                            .first()
                        )
                        if existing_avatar_job is None:
                            avatar_job_path = str(safe_avatar_p)
                            if safe_avatar_p.is_file():
                                staged_avatar_p = Path(f"{safe_avatar_p}.deleting_{uuid.uuid4().hex[:8]}")
                                try:
                                    os.replace(safe_avatar_p, staged_avatar_p)
                                    staged_files.append((staged_avatar_p, safe_avatar_p))
                                    avatar_job_path = str(staged_avatar_p)
                                except Exception as stage_err:
                                    logger.warning(
                                        "Could not stage avatar file for account deletion: %s",
                                        type(stage_err).__name__,
                                    )
                    elif avatar_provider == "supabase":
                        validate_supabase_object_path(avatar_raw_path, bucket=avatar_bucket)
                        existing_avatar_job = (
                            db.query(StorageDeletionJob)
                            .filter(
                                StorageDeletionJob.storage_provider == avatar_provider,
                                StorageDeletionJob.storage_path == avatar_raw_path,
                                StorageDeletionJob.storage_bucket == avatar_bucket,
                                StorageDeletionJob.job_status.in_(["pending", "failed", "processing"]),
                            )
                            .first()
                        )
                        if existing_avatar_job is None:
                            avatar_job_path = avatar_raw_path
                    else:
                        logger.warning(
                            "Skipping avatar deletion job due to unsupported storage provider: %s",
                            avatar_provider,
                        )
                except StorageDeleteError as path_err:
                    logger.warning(
                        "Skipping invalid avatar storage path during account deletion: %s",
                        path_err,
                    )
                    avatar_job_path = None

                if avatar_job_path:
                    avatar_job = StorageDeletionJob(
                        storage_provider=avatar_provider,
                        storage_path=avatar_job_path,
                        storage_bucket=avatar_bucket,
                        resource_type="avatar",
                        job_status="pending",
                        retry_count=0,
                        max_retries=5,
                        next_retry_at=now,
                    )
                    db.add(avatar_job)
                    created_jobs.append(avatar_job)
                    avatar_deletion_queued = True

        cancelled_embedding_jobs_count = ConsentService.cancel_resume_embedding_jobs(
            db,
            affected_resume_ids,
            reason="Candidate account deleted.",
            now=now,
            failure_kind="target_unavailable",
        )

        record_audit_log(
            db=db,
            action="candidate_account_deleted",
            entity_type="user",
            entity_id=user_id,
            details={
                "email": locked_user.email or user_email,
                "deletion_jobs_created": len(created_jobs),
                "avatar_deletion_queued": avatar_deletion_queued,
                "cancelled_embedding_jobs_count": cancelled_embedding_jobs_count,
            },
            request=request,
        )

        db.delete(locked_user)

        # Transactional commit: DB account deletion and durable deletion job creation succeed together
        db.commit()
    except Exception as db_err:
        db.rollback()
        # Compensate: restore all staged local files
        for staged_p, original_p in staged_files:
            if staged_p.is_file():
                try:
                    os.replace(staged_p, original_p)
                except Exception as restore_err:
                    logger.critical("Failed to restore staged file %s back to %s on DB rollback: %s",
                                    staged_p, original_p, restore_err)
        raise db_err

    # 3. Post-commit storage & semantic cache cleanup (never rolls back committed deletion)
    ConsentService.invalidate_withdrawn_caches_sync(affected_resume_ids)
    for job in created_jobs:
        try:
            if job.storage_provider == "local":
                if (avatar_job is not None and job is avatar_job) or job.resource_type == "avatar":
                    p = validate_safe_local_storage_path(
                        job.storage_path,
                        require_avatars_dir=True,
                    )
                else:
                    p = Path(job.storage_path)
                if p.is_file():
                    p.unlink()
            elif job.storage_provider == "supabase":
                delete_from_storage(
                    storage_provider="supabase",
                    storage_path=job.storage_path,
                    bucket=job.storage_bucket or "resumes",
                    raise_on_error=True,
                )
            job.job_status = "completed"
            job.last_error = None
            job.updated_at = datetime.now(timezone.utc)
            db.commit()
        except Exception as del_err:
            job.job_status = "failed"
            job.retry_count = 1
            job.last_error = str(del_err)
            job.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=15)
            job.updated_at = datetime.now(timezone.utc)
            db.commit()
            logger.warning("Post-commit immediate storage deletion deferred to worker for user %s (%s): %s",
                           user_id, job.storage_path, del_err)

    return {"success": True, "message": "All personal candidate records permanently deleted."}


# ── Candidate Profile Photo (Avatar) Endpoints ──────────────────────────────


async def _read_bounded_avatar_upload(upload_file: UploadFile) -> bytes:
    """Reads an uploaded avatar file in bounded chunks up to MAX_AVATAR_UPLOAD_BYTES."""
    chunk_size = 64 * 1024
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload_file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_AVATAR_UPLOAD_BYTES:
            max_mb = MAX_AVATAR_UPLOAD_BYTES // (1024 * 1024)
            raise HTTPException(
                status_code=getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413),
                detail=f"Avatar image exceeds maximum allowed size of {max_mb} MB.",
            )
        chunks.append(chunk)
    payload = b"".join(chunks)
    if len(payload) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded avatar image is empty.",
        )
    return payload


def _queue_previous_avatar_deletion(
    db: Session,
    *,
    old_path: str,
    old_provider: str,
    old_bucket: str,
    staged_files: list[tuple[Path, Path]],
    now: datetime,
) -> StorageDeletionJob | None:
    """Validates, stages (if local), and enqueues durable deletion for a replaced/removed avatar."""
    try:
        if old_provider == "local":
            safe_old = validate_safe_local_storage_path(old_path, require_avatars_dir=True)
            target_path = str(safe_old)
            existing = (
                db.query(StorageDeletionJob)
                .filter(
                    StorageDeletionJob.storage_provider == "local",
                    StorageDeletionJob.storage_path.in_([old_path, target_path]),
                    StorageDeletionJob.storage_bucket == old_bucket,
                    StorageDeletionJob.job_status.in_(["pending", "failed", "processing"]),
                )
                .first()
            )
            if existing is not None:
                return None
            if safe_old.is_file():
                staged_p = Path(f"{safe_old}.deleting_{uuid.uuid4().hex[:8]}")
                os.replace(safe_old, staged_p)
                staged_files.append((staged_p, safe_old))
                target_path = str(staged_p)
        elif old_provider == "supabase":
            validate_supabase_object_path(old_path, bucket=old_bucket)
            target_path = old_path
            existing = (
                db.query(StorageDeletionJob)
                .filter(
                    StorageDeletionJob.storage_provider == "supabase",
                    StorageDeletionJob.storage_path == target_path,
                    StorageDeletionJob.storage_bucket == old_bucket,
                    StorageDeletionJob.job_status.in_(["pending", "failed", "processing"]),
                )
                .first()
            )
            if existing is not None:
                return None
        else:
            return None
    except StorageDeleteError as err:
        logger.warning("Skipping invalid previous avatar path during cleanup: %s", err)
        return None

    job = StorageDeletionJob(
        storage_provider=old_provider,
        storage_path=target_path,
        storage_bucket=old_bucket,
        resource_type="avatar",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=now,
    )
    db.add(job)
    return job


def _finalize_post_commit_avatar_deletion(
    db: Session,
    job: StorageDeletionJob | None,
    active_storage_path: str | None,
) -> None:
    """Executes immediate storage deletion post-commit, deferring failures cleanly to the worker.

    Never deletes a file that matches ``active_storage_path``.
    """
    if job is None:
        return
    if active_storage_path and job.storage_path == active_storage_path:
        logger.warning("Skipped post-commit deletion for path still referenced as active avatar.")
        return

    try:
        delete_from_storage(
            storage_provider=job.storage_provider,
            storage_path=job.storage_path,
            bucket=job.storage_bucket or get_avatars_bucket(),
            raise_on_error=True,
            require_avatars_dir=(job.storage_provider == "local"),
        )
        job.job_status = "completed"
        job.last_error = None
        job.updated_at = datetime.now(timezone.utc)
        db.commit()
    except Exception as del_err:
        job.job_status = "failed"
        job.retry_count = 1
        job.last_error = str(del_err)
        job.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=15)
        job.updated_at = datetime.now(timezone.utc)
        db.commit()
        logger.warning("Post-commit old avatar deletion deferred to worker: %s", type(del_err).__name__)


@router.post(
    "/avatar",
    response_model=dict,
    dependencies=[Depends(rate_limit(times=10, seconds=60, prefix="candidate_avatar_write"))],
)
@router.put(
    "/avatar",
    response_model=dict,
    dependencies=[Depends(rate_limit(times=10, seconds=60, prefix="candidate_avatar_write"))],
)
async def upload_or_replace_candidate_avatar(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile | None = None,
    avatar: UploadFile | None = None,
):
    """Upload or replace the authenticated candidate's own profile photo."""
    target_file = file or avatar
    if not target_file:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No avatar image file was uploaded.",
        )

    raw_bytes = await _read_bounded_avatar_upload(target_file)
    stored = save_candidate_avatar(raw_bytes, current_user.id)

    persisted = False
    staged_files: list[tuple[Path, Path]] = []
    old_job: StorageDeletionJob | None = None
    now = datetime.now(timezone.utc)

    try:
        locked_user = ConsentService.lock_active_user_for_persistence(db, current_user.id)
        old_path = (locked_user.avatar_storage_path or "").strip()
        old_provider = (locked_user.avatar_storage_provider or "local").strip().lower()
        old_bucket = (locked_user.avatar_storage_bucket or get_avatars_bucket()).strip() or get_avatars_bucket()

        if old_path and old_path != stored.storage_path:
            old_job = _queue_previous_avatar_deletion(
                db,
                old_path=old_path,
                old_provider=old_provider,
                old_bucket=old_bucket,
                staged_files=staged_files,
                now=now,
            )

        prev_updated = locked_user.avatar_updated_at
        if prev_updated is not None:
            if prev_updated.tzinfo is None:
                prev_updated = prev_updated.replace(tzinfo=timezone.utc)
            if now <= prev_updated:
                now = prev_updated + timedelta(milliseconds=1)

        locked_user.avatar_url = None
        locked_user.avatar_storage_path = stored.storage_path
        locked_user.avatar_storage_provider = stored.storage_provider
        locked_user.avatar_storage_bucket = stored.storage_bucket
        locked_user.avatar_mime_type = stored.mime_type
        locked_user.avatar_file_size = stored.file_size
        locked_user.avatar_updated_at = now

        record_audit_log(
            db=db,
            action="candidate_avatar_replaced" if old_path else "candidate_avatar_uploaded",
            entity_type="user",
            entity_id=locked_user.id,
            user_id=locked_user.id,
            details={
                "provider": stored.storage_provider,
                "mime_type": stored.mime_type,
                "file_size": stored.file_size,
                "width": stored.width,
                "height": stored.height,
            },
            request=request,
        )

        db.commit()
        persisted = True
        db.refresh(locked_user)
    except Exception:
        db.rollback()
        for staged_p, original_p in staged_files:
            if staged_p.is_file():
                try:
                    os.replace(staged_p, original_p)
                except OSError:
                    pass
        if not persisted:
            cleanup_uncommitted_upload(
                dest_path=Path(stored.storage_path) if stored.storage_provider == "local" else None,
                storage_provider=stored.storage_provider,
                storage_path=stored.storage_path,
                storage_bucket=stored.storage_bucket,
            )
        raise

    _finalize_post_commit_avatar_deletion(db, old_job, locked_user.avatar_storage_path)

    _, delivery_url = resolve_user_avatar_delivery(
        locked_user,
        local_stream_url="/api/candidate/avatar",
        expires_in=300,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"

    return {
        "success": True,
        "data": {
            "hasAvatar": True,
            "avatarUrl": delivery_url,
            "mimeType": locked_user.avatar_mime_type,
            "fileSize": locked_user.avatar_file_size,
            "width": stored.width,
            "height": stored.height,
            "updatedAt": locked_user.avatar_updated_at.isoformat() if locked_user.avatar_updated_at else None,
        },
    }


@router.delete(
    "/avatar",
    response_model=dict,
    dependencies=[Depends(rate_limit(times=10, seconds=60, prefix="candidate_avatar_write"))],
)
def delete_candidate_avatar(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """Idempotently removes the authenticated candidate's own profile photo."""
    staged_files: list[tuple[Path, Path]] = []
    old_job: StorageDeletionJob | None = None
    now = datetime.now(timezone.utc)

    try:
        locked_user = ConsentService.lock_active_user_for_persistence(db, current_user.id)
        old_path = (locked_user.avatar_storage_path or "").strip()
        old_provider = (locked_user.avatar_storage_provider or "local").strip().lower()
        old_bucket = (locked_user.avatar_storage_bucket or get_avatars_bucket()).strip() or get_avatars_bucket()

        if old_path:
            old_job = _queue_previous_avatar_deletion(
                db,
                old_path=old_path,
                old_provider=old_provider,
                old_bucket=old_bucket,
                staged_files=staged_files,
                now=now,
            )

        locked_user.avatar_url = None
        locked_user.avatar_storage_path = None
        locked_user.avatar_storage_provider = None
        locked_user.avatar_storage_bucket = None
        locked_user.avatar_mime_type = None
        locked_user.avatar_file_size = None
        locked_user.avatar_updated_at = None

        if old_path:
            record_audit_log(
                db=db,
                action="candidate_avatar_deleted",
                entity_type="user",
                entity_id=locked_user.id,
                user_id=locked_user.id,
                details={"provider": old_provider},
                request=request,
            )

        db.commit()
    except Exception:
        db.rollback()
        for staged_p, original_p in staged_files:
            if staged_p.is_file():
                try:
                    os.replace(staged_p, original_p)
                except OSError:
                    pass
        raise

    _finalize_post_commit_avatar_deletion(db, old_job, None)
    response.headers["Cache-Control"] = "private, no-store"

    return {
        "success": True,
        "data": {
            "hasAvatar": False,
            "avatarUrl": None,
            "updatedAt": None,
        },
    }


@router.get("/avatar-url", response_model=dict)
def get_candidate_avatar_url(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    response: Response,
):
    """Returns a short-lived signed URL (Supabase) or local avatar stream endpoint for self."""
    raw_path = (current_user.avatar_storage_path or "").strip()
    if not raw_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate profile photo not found.",
        )

    provider = (current_user.avatar_storage_provider or "local").strip().lower()
    if provider == "supabase":
        bucket = (current_user.avatar_storage_bucket or get_avatars_bucket()).strip() or get_avatars_bucket()
        signed_url = create_supabase_signed_url(
            storage_path=raw_path,
            expires_in=300,
            bucket=bucket,
        )
        if not signed_url:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to generate profile photo URL right now.",
            )
        delivery_url = signed_url
    else:
        delivery_url = append_avatar_version("/api/candidate/avatar", current_user)

    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"

    return {
        "success": True,
        "data": {
            "hasAvatar": True,
            "avatarUrl": delivery_url,
            "expiresIn": 300,
            "updatedAt": current_user.avatar_updated_at.isoformat() if current_user.avatar_updated_at else None,
        },
    }


@router.get("/avatar")
def get_candidate_avatar_image(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
):
    """Authenticated binary response for the candidate's own profile photo (Bearer header only)."""
    raw_path = (current_user.avatar_storage_path or "").strip()
    if not raw_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate profile photo not found.",
        )

    bucket = (current_user.avatar_storage_bucket or get_avatars_bucket()).strip() or get_avatars_bucket()
    img_bytes = read_private_storage_bytes(
        current_user.avatar_storage_provider,
        raw_path,
        bucket=bucket,
        require_avatars_dir=True,
    )
    return Response(
        content=img_bytes,
        media_type=current_user.avatar_mime_type or "image/webp",
        headers={
            "Cache-Control": "private, no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
            "Referrer-Policy": "no-referrer",
        },
    )


def _require_strict_candidate(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Enforces strict candidate self-service access; blocks HR, recruiters, and admins."""
    if (current_user.role or "").lower() != "candidate":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Only the candidate themselves may view or manage consent settings.",
        )
    return current_user


async def _handle_consent_withdrawal(
    *,
    db: Session,
    current_user: User,
    consent_type: ConsentType,
    reason: str | None,
    request: Request,
) -> dict:
    status_payload, affected_resume_ids, _ = ConsentService.withdraw_consent(
        db,
        current_user,
        consent_type=consent_type.value,
        reason=reason,
        request=request,
    )
    cache_invalidation = await ConsentService.invalidate_withdrawn_caches(affected_resume_ids)
    status_payload["cache_invalidation"] = cache_invalidation
    return {
        "success": True,
        "data": status_payload,
        "message": f"Consent for '{consent_type.value}' withdrawn.",
    }


@router.get("/consent", response_model=dict)
def get_candidate_consent(
    current_user: Annotated[User, Depends(_require_strict_candidate)],
    db: Annotated[Session, Depends(get_db)],
    consent_type: ConsentType = ConsentType.THIRD_PARTY_AI_PROCESSING,
):
    """Returns current consent status, policy version, and third-party AI disclosure for the candidate."""
    status_payload = ConsentService.get_consent_status(
        db,
        current_user,
        consent_type=consent_type.value,
    )
    return {"success": True, "data": status_payload}


@router.post("/consent", response_model=dict)
def record_candidate_consent(
    req: ConsentGrantRequest,
    current_user: Annotated[User, Depends(_require_strict_candidate)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Records explicit candidate opt-in for a versioned consent type and schedules resume
    embeddings through a durable consent outbox without ever rolling back committed consent.
    """
    is_ai_consent = req.consent_type == ConsentType.THIRD_PARTY_AI_PROCESSING
    status_payload = ConsentService.grant_consent(
        db,
        current_user,
        consent_type=req.consent_type.value,
        policy_version=req.policy_version,
        provider_scope=req.provider_scope,
        request=request,
        mark_enqueue_pending=is_ai_consent,
    )
    if is_ai_consent:
        scheduling_info = schedule_candidate_resumes_after_consent_grant(db, current_user.id)
    else:
        scheduling_info = {
            "status": "not_applicable",
            "enqueued_count": 0,
            "pending_recovery": False,
        }
    status_payload["consent_saved"] = True
    status_payload["embedding_scheduling"] = scheduling_info
    msg = (
        f"Consent for '{req.consent_type.value}' recorded; embedding scheduling deferred for background recovery."
        if scheduling_info.get("pending_recovery")
        else f"Consent for '{req.consent_type.value}' recorded."
    )
    return {
        "success": True,
        "data": status_payload,
        "consent_saved": True,
        "embedding_scheduling": scheduling_info,
        "message": msg,
    }


@router.post("/consent/withdraw", response_model=dict)
async def withdraw_candidate_consent(
    current_user: Annotated[User, Depends(_require_strict_candidate)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    req: ConsentWithdrawRequest | None = Body(default=None),
):
    """Withdraws candidate consent, clears stored resume embeddings, and invalidates semantic caches."""
    target_type = req.consent_type if req else ConsentType.THIRD_PARTY_AI_PROCESSING
    reason = req.reason if req else None
    return await _handle_consent_withdrawal(
        db=db,
        current_user=current_user,
        consent_type=target_type,
        reason=reason,
        request=request,
    )


@router.delete("/consent/{consent_type}", response_model=dict)
async def delete_candidate_consent(
    consent_type: ConsentType,
    current_user: Annotated[User, Depends(_require_strict_candidate)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Alias endpoint to withdraw consent for a specified consent type."""
    return await _handle_consent_withdrawal(
        db=db,
        current_user=current_user,
        consent_type=consent_type,
        reason=None,
        request=request,
    )
