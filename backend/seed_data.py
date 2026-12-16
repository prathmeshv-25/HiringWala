import json
import os
import uuid
from datetime import datetime, timedelta, timezone

from app.core.config import get_settings
from app.core.database import Base, SessionLocal, engine
from app.core.security import hash_password
from app.db.models.application import Application
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.interview import Interview, InterviewEvaluation
from app.db.models.job import Job
from app.db.models.notification import Notification
from app.db.models.offer import Offer
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.screening import Screening, ScreeningSkillResult
from app.db.models.skill import CandidateSkill, Skill
from app.db.models.user import User


def seed(db_session=None):
    settings = get_settings()
    app_env = (os.environ.get("APP_ENV") or getattr(settings, "app_env", "") or "").strip().lower()
    if app_env in ("production", "prod"):
        raise RuntimeError("Development seed_data.seed() is prohibited in production environments.")

    db = db_session if db_session is not None else SessionLocal()

    try:
        # Check if already seeded
        existing_org = db.query(Organization).filter(Organization.slug == "techcorp-solutions").first()
        if existing_org:
            print("Data already seeded. Skipping.")
            return

        print("[Seed] Seeding realistic recruitment data...")

        # 1. Organization
        org = Organization(
            name="TechCorp Solutions",
            slug="techcorp-solutions",
            website="https://techcorp.example.com",
            industry="Software & AI",
            plan="enterprise",
        )
        db.add(org)
        db.flush()

        # 2. Recruiter User
        recruiter = User(
            email="recruiter.fixture@techcorp.example.com",
            password_hash=hash_password("Password@123"),
            full_name="Priya Sharma",
            role="hr",
            phone="+91 98765 43210",
        )
        db.add(recruiter)
        db.flush()

        membership = OrganizationMembership(
            organization_id=org.id,
            user_id=recruiter.id,
            role="owner",
            job_title="Lead Technical Recruiter",
        )
        db.add(membership)

        # 3. Candidate User (Aarav)
        candidate = User(
            email="candidate.fixture@example.com",
            password_hash=hash_password("Password@123"),
            full_name="Aarav Sharma",
            role="candidate",
            phone="+91 91234 56789",
        )
        db.add(candidate)
        db.flush()

        # Candidate Profile
        cand_profile = CandidateProfile(
            user_id=candidate.id,
            headline="Full Stack Software Engineer | React, Python, PostgreSQL",
            summary="Passionate full stack developer with 3.5 years of experience building scalable web applications and microservices.",
            total_experience_years=3.5,
            education_summary="Bachelor's in Computer Science",
            location="Bengaluru, India (Remote-friendly)",
            work_authorization="Authorized to work in India",
            college="IIT Bombay",
            degree="B.Tech",
            graduation_year=2022,
            github_url="https://github.com/aarav-sharma-dev",
            linkedin_url="https://linkedin.com/in/aarav-sharma",
        )
        db.add(cand_profile)
        db.flush()

        # Skills
        core_skills = ["React", "JavaScript", "TypeScript", "Python", "FastAPI", "PostgreSQL", "Docker", "Git", "REST API"]
        for s_name in core_skills:
            skill = db.query(Skill).filter(Skill.normalized_name == s_name.lower()).first()
            if not skill:
                skill = Skill(name=s_name, normalized_name=s_name.lower())
                db.add(skill)
                db.flush()

            db.add(CandidateSkill(candidate_id=cand_profile.id, skill_id=skill.id, source="verified"))

        # Candidate 2 (Neha Patel)
        cand2 = User(
            email="neha.patel@example.com",
            password_hash=hash_password("Password@123"),
            full_name="Neha Patel",
            role="candidate",
            phone="+91 98765 11111",
        )
        db.add(cand2)
        db.flush()

        prof2 = CandidateProfile(
            user_id=cand2.id,
            headline="Senior Backend Engineer | Distributed Systems & Python",
            summary="5 years building high-throughput cloud backends with Python, FastAPI, and Kubernetes.",
            total_experience_years=5.0,
            education_summary="Master's in Computer Engineering",
            location="Remote",
            college="NIT Trichy",
            degree="M.Tech",
            graduation_year=2020,
        )
        db.add(prof2)
        db.flush()

        for s_name in ["Python", "FastAPI", "PostgreSQL", "Kubernetes", "AWS", "Docker"]:
            skill = db.query(Skill).filter(Skill.normalized_name == s_name.lower()).first()
            if not skill:
                skill = Skill(name=s_name, normalized_name=s_name.lower())
                db.add(skill)
                db.flush()
            db.add(CandidateSkill(candidate_id=prof2.id, skill_id=skill.id, source="resume"))

        # 4. Jobs
        job1 = Job(
            organization_id=org.id,
            created_by_user_id=recruiter.id,
            title="Senior Full Stack Engineer",
            department="Engineering",
            location="Remote",
            workplace_type="Remote",
            employment_type="Full-time",
            experience_level="Senior",
            minimum_experience_years=3.0,
            education_requirement="Bachelor's Degree",
            raw_description="Looking for an experienced Full Stack Engineer to build next-generation web applications using React, Python/FastAPI, and PostgreSQL.",
            responsibilities="Design scalable microservices, implement responsive React interfaces, optimize database queries.",
            qualifications="3+ years in full stack development, strong grasp of REST APIs and modern UI components.",
            required_skills="React, Python, PostgreSQL, Docker, TypeScript",
            preferred_skills="FastAPI, Tailwind CSS, Kubernetes",
            salary_min=90000,
            salary_max=130000,
            salary_currency="USD",
            status="Active",
        )
        db.add(job1)

        job2 = Job(
            organization_id=org.id,
            created_by_user_id=recruiter.id,
            title="AI/ML Research Engineer",
            department="AI Research",
            location="Hybrid, Bengaluru",
            workplace_type="Hybrid",
            employment_type="Full-time",
            experience_level="Lead",
            minimum_experience_years=4.0,
            education_requirement="Master's Degree",
            raw_description="Lead development of NLP embeddings, LLM orchestration, and deterministic explainable scoring algorithms.",
            responsibilities="Develop transformer fine-tuning pipelines and evaluate model fairness and bias.",
            required_skills="Python, PyTorch, NLP, Scikit-Learn, LLM",
            salary_min=110000,
            salary_max=160000,
            status="Active",
        )
        db.add(job2)
        db.flush()

        # 5. Application for Aarav on Job 1
        app1 = Application(
            job_id=job1.id,
            candidate_id=candidate.id,
            status="shortlisted",
            cover_letter="I am excited to apply for the Senior Full Stack Engineer role at TechCorp Solutions. With my strong background in React and Python, I believe I can make an immediate impact.",
            expected_ctc="₹18,00,000 PA",
            notice_period="15 Days",
            resume_filename="Aarav_Sharma_Resume.pdf",
            resume_url=None,
            ai_score=87.5,
            skill_match_score=92.0,
            resume_score=85.0,
            final_score=87.5,
            ranking_position=1,
            ai_notes="Rule match: 92% | Semantic match: 85% | 3-Layer Composite: 87.5%. Candidate meets all eligibility criteria.",
        )
        db.add(app1)
        db.flush()

        # Screening for App 1
        screening1 = Screening(
            application_id=app1.id,
            job_id=job1.id,
            candidate_id=candidate.id,
            overall_score=87.5,
            skills_score=92.0,
            experience_score=100.0,
            education_score=100.0,
            semantic_score=85.0,
            eligibility_passed=True,
            eligibility_reasons=json.dumps(["Candidate meets all primary deterministic eligibility checks."]),
            extraction_confidence=0.95,
            needs_human_review=False,
            human_review_reasons=json.dumps([]),
            strengths=json.dumps([
                "Strong alignment on: React, Python, PostgreSQL, Docker, TypeScript",
                "Candidate has 3.5 years experience, exceeding 3.0 year requirement",
                "Education background matches role requirement (B.Tech from IIT Bombay)",
                "High contextual domain overlap in full stack systems"
            ]),
            gaps=json.dumps(["No material gaps identified against primary requirements."]),
            explanation="Three-layer score composite: Skills match (92%), Experience (100%), Education (100%), Semantic fit (85%). Candidate meets all eligibility criteria.",
        )
        db.add(screening1)
        db.flush()

        # Skill results for App 1
        skills_matched = [
            ("React", "matched", 100.0, "Direct match verified"),
            ("Python", "matched", 100.0, "Direct match verified"),
            ("PostgreSQL", "matched", 100.0, "Direct match verified"),
            ("Docker", "matched", 95.0, "Found containerization experience"),
            ("TypeScript", "matched", 90.0, "Strong typed JavaScript experience"),
        ]
        for sk, mtype, mscore, mexp in skills_matched:
            db.add(ScreeningSkillResult(
                screening_id=screening1.id,
                skill_name=sk,
                match_type=mtype,
                match_score=mscore,
                explanation=mexp,
            ))

        # Application for Neha on Job 1
        app2 = Application(
            job_id=job1.id,
            candidate_id=cand2.id,
            status="interview_scheduled",
            cover_letter="I bring 5 years of backend engineering experience with Python and cloud infrastructure.",
            expected_ctc="₹16,50,000 PA",
            notice_period="30 Days",
            ai_score=84.0,
            skill_match_score=80.0,
            resume_score=88.0,
            final_score=84.0,
            ranking_position=2,
        )
        db.add(app2)
        db.flush()

        # 6. Interview for Neha
        scheduled_time = datetime.now(timezone.utc) + timedelta(days=2)
        interview1 = Interview(
            application_id=app2.id,
            scheduled_by_user_id=recruiter.id,
            round_name="Technical System & Coding Round",
            round_type="technical",
            scheduled_at=scheduled_time,
            duration_minutes=45,
            meeting_link="https://meet.google.com/abc-techcorp-round",
            interviewer_name="Priya Sharma",
            status="scheduled",
        )
        db.add(interview1)

        # 7. Offer for Aarav
        offer1 = Offer(
            application_id=app1.id,
            created_by_user_id=recruiter.id,
            designation="Senior Full Stack Engineer",
            offered_salary="$120,000 / year",
            joining_date="2026-11-15",
            expiry_date="2026-11-01",
            offer_letter_text=(
                "OFFICIAL OFFER OF EMPLOYMENT\n\n"
                "Dear Aarav Sharma,\n\n"
                "We are delighted to extend this formal offer of employment for the position of Senior Full Stack Engineer at TechCorp Solutions. "
                "Your starting annual compensation will be $120,000 with comprehensive health benefits, equity grants, and flexible remote work."
            ),
            status="sent",
        )
        db.add(offer1)

        # 8. Notifications
        db.add(Notification(
            user_id=candidate.id,
            title="Official Job Offer Received!",
            message="TechCorp Solutions has extended an official offer for Senior Full Stack Engineer ($120,000/yr).",
            type="offer_issued",
            link="/candidate/offers",
        ))
        db.add(Notification(
            user_id=candidate.id,
            title="Application Shortlisted",
            message="Your application for Senior Full Stack Engineer was shortlisted by Priya Sharma.",
            type="application_status",
            link="/candidate/applications",
        ))

        db.commit()
        print("[Seed] Development fixture recruitment data successfully seeded!")

    except Exception as e:
        db.rollback()
        print(f"Error seeding data: {e}")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
