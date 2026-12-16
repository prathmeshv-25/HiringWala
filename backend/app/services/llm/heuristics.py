import re
from app.services.llm.extraction_schemas import ParsedCandidate, ParsedJob

COMMON_SKILLS_TAXONOMY = [
    # Frontend
    "React", "React.js", "Vue", "Vue.js", "Angular", "TypeScript", "JavaScript",
    "HTML5", "CSS3", "Tailwind CSS", "Next.js", "Redux", "GraphQL", "Sass",
    # Backend
    "Node.js", "Express", "Express.js", "Python", "FastAPI", "Django", "Flask",
    "Java", "Spring Boot", "Go", "Golang", "C#", ".NET", "Ruby", "PHP", "Rust",
    # Database
    "PostgreSQL", "MySQL", "MongoDB", "Redis", "SQLite", "DynamoDB", "Elasticsearch", "SQL",
    # Cloud & DevOps
    "AWS", "Azure", "GCP", "Docker", "Kubernetes", "CI/CD", "Terraform", "Git", "GitHub", "Linux",
    # AI / ML / Data
    "Machine Learning", "Deep Learning", "PyTorch", "TensorFlow", "Scikit-Learn",
    "NLP", "Data Analysis", "Pandas", "NumPy", "OpenCV", "LLM", "Hugging Face",
    # Testing & Architecture
    "Jest", "Pytest", "REST API", "Microservices", "System Design", "Agile", "Jira"
]


def extract_candidate_heuristics(text: str) -> ParsedCandidate:
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    if not lines:
        return ParsedCandidate()

    # 1. Email extraction
    email_match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", text)
    email = email_match.group(0) if email_match else None

    # 2. Phone extraction
    phone_match = re.search(r"(\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}", text)
    phone = phone_match.group(0) if phone_match else None

    # 3. Name heuristic: first clean non-email, non-phone line
    name = "Candidate"
    for line in lines[:5]:
        if "@" not in line and not re.search(r"\d{5,}", line) and 2 <= len(line.split()) <= 4:
            clean_name = re.sub(r"[^A-Za-z\s]", "", line).strip()
            if len(clean_name) > 3 and clean_name.lower() not in ("curriculum vitae", "resume", "profile", "contact"):
                name = clean_name
                break

    # 4. Experience years heuristic
    exp_years: float | None = None
    exp_pattern = re.search(r"(\d+(\.\d+)?)\+?\s*(years?|yrs?)\s*(of\s*)?(experience|exp)", text, re.IGNORECASE)
    if exp_pattern:
        try:
            exp_years = float(exp_pattern.group(1))
        except ValueError:
            pass

    if exp_years is None:
        # Date range calculation heuristic e.g. 2019 - 2024
        year_ranges = re.findall(r"(20\d\d)\s*[-–to]+\s*(20\d\d|present|current)", text, re.IGNORECASE)
        total_months = 0
        current_year = 2026
        for start, end in year_ranges:
            try:
                s_yr = int(start)
                e_yr = current_year if end.lower() in ("present", "current") else int(end)
                if 2000 <= s_yr <= e_yr <= current_year + 1:
                    total_months += (e_yr - s_yr) * 12
            except ValueError:
                pass
        if total_months > 0:
            exp_years = round(total_months / 12, 1)

    # 5. Skills extraction
    found_skills: set[str] = set()
    text_lower = f" {text.lower()} "
    for skill in COMMON_SKILLS_TAXONOMY:
        escaped = re.escape(skill.lower())
        pattern = rf"(?<![a-zA-Z0-9]){escaped}(?![a-zA-Z0-9])"
        if re.search(pattern, text_lower):
            found_skills.add(skill)

    # 6. Education heuristic
    education_levels = {
        "Ph.D": ["phd", "ph.d", "doctorate"],
        "Master's Degree": ["master", "m.tech", "mca", "m.s.", "mba", "msc"],
        "Bachelor's Degree": ["bachelor", "b.tech", "b.e", "b.s.", "bca", "bsc"],
        "Diploma": ["diploma"],
        "High School": ["high school", "secondary school", "cbse", "icse"]
    }

    detected_edu = None
    degree_name = None
    for level, keywords in education_levels.items():
        for kw in keywords:
            if kw in text_lower:
                detected_edu = level
                degree_name = kw.upper()
                break
        if detected_edu:
            break

    # College heuristic
    college_match = re.search(r"(university|institute of technology|college|iit|nit|bits)\s*[a-zA-Z\s]{3,30}", text, re.IGNORECASE)
    college = college_match.group(0).strip() if college_match else None

    # Summary
    summary = lines[1] if len(lines) > 1 and len(lines[1]) > 40 else (lines[2] if len(lines) > 2 and len(lines[2]) > 40 else None)

    # Links
    linkedin_match = re.search(r"https?://(www\.)?linkedin\.com/in/[\w-]+", text, re.IGNORECASE)
    linkedin_url = linkedin_match.group(0) if linkedin_match else None

    github_match = re.search(r"https?://(www\.)?github\.com/[\w-]+", text, re.IGNORECASE)
    github_url = github_match.group(0) if github_match else None

    # Certifications heuristic
    cert_matches = re.findall(r"(AWS Certified[^\n,\.]+|Google Cloud Certified[^\n,\.]+|Microsoft Certified[^\n,\.]+|PMP[^\n,\.]+|CompTIA[^\n,\.]+)", text, re.IGNORECASE)
    certifications = list({c.strip() for c in cert_matches if len(c.strip()) > 3})

    return ParsedCandidate(
        name=name,
        email=email,
        phone=phone,
        total_experience_years=exp_years,
        education_summary=detected_edu or "Technical Degree",
        skills=sorted(list(found_skills)),
        summary=summary,
        college=college,
        degree=degree_name,
        location="Remote" if "remote" in text_lower else None,
        work_authorization="Authorized" if "authorized" in text_lower or "citizen" in text_lower else None,
        certifications=certifications,
        linkedin_url=linkedin_url,
        github_url=github_url,
    )


def extract_job_heuristics(title: str, description: str, skills_required: str | None = None) -> ParsedJob:
    combined = f"{title}\n{description}\n{skills_required or ''}".lower()

    found_skills: set[str] = set()
    for skill in COMMON_SKILLS_TAXONOMY:
        escaped = re.escape(skill.lower())
        pattern = rf"(?<![a-zA-Z0-9]){escaped}(?![a-zA-Z0-9])"
        if re.search(pattern, combined):
            found_skills.add(skill)

    # Explicit comma separated skills
    if skills_required:
        for s in skills_required.split(","):
            if s.strip():
                found_skills.add(s.strip())

    # Experience heuristic
    min_exp: float | None = None
    exp_match = re.search(r"(\d+(\.\d+)?)\+?\s*(years?|yrs?)", combined)
    if exp_match:
        try:
            min_exp = float(exp_match.group(1))
        except ValueError:
            pass

    return ParsedJob(
        title=title,
        required_skills=sorted(list(found_skills)),
        minimum_experience_years=min_exp,
        education_requirement="Bachelor's Degree",
        responsibilities="Key duties outlined in job description.",
        qualifications="Relevant experience and core technical skills required."
    )
