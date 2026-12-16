# HiringWala — Profile Completeness & Application Eligibility Engine

## 1. Architectural Overview

HiringWala enforces an **85% Profile Eligibility Engine** (`backend/app/services/profile/profile_completeness_service.py` and mirrored in `src/utils/profileCompleteness.js`):

- Evaluates completeness across **Mandatory (`85%`)** and **Optional (`15%`)** tiers totaling `100%`. (Optional candidate profile photos added in Phase 3 intentionally do not affect `85%` eligibility weights.)
- Enforces `ELIGIBILITY_THRESHOLD = 85.0%` **and** independent fulfillment of all 7 mandatory fields before allowing job application submission (`POST /api/applications`).
- Ensures **optional information never compensates for missing mandatory requirements**.

---

## 2. Weight Matrix

$$\text{Total Profile Completeness} = \sum \text{Mandatory Points} + \sum \text{Optional Points} \le 100\%$$

### 2.1 Mandatory Components (`MANDATORY_WEIGHTS`, Total `85.0%`)

| Field / Section | Weight (%) | Validation Criteria | DB Source |
|---|---:|---|---|
| **Resume Upload** | `21.25%` | Active resume uploaded (`storage_path` present, `extraction_status != 'failed'`) | `resumes` |
| **Professional Summary** | `12.75%` | Career bio with $\ge 10$ non-whitespace characters | `candidate_profiles.summary` |
| **Education Record** | `12.75%` | College, degree, or education summary populated | `candidate_profiles.college` / `degree` / `education_summary` |
| **Technical Skills** | `12.75%` | At least one normalized skill linked to candidate | `candidate_skills` |
| **Candidate Full Name** | `8.50%` | Valid name ($\ge 2$ chars, rejecting placeholder `"Candidate"`) | `users.full_name` |
| **Verified Email** | `8.50%` | Valid email format | `users.email` |
| **Contact Phone** | `8.50%` | Valid phone string ($\ge 7$ chars/digits) | `users.phone` |
| **Subtotal** | **`85.00%`** | All 7 mandatory checks must pass | |

### 2.2 Optional Components (`OPTIONAL_WEIGHTS`, Total `15.0%`)

| Field / Section | Weight (%) | Validation Criteria | DB Source |
|---|---:|---|---|
| **Work / Internship Experience** | `5.00%` | At least one experience entry or `total_experience_years > 0` | `candidate_profiles.experience_data` |
| **Projects Portfolio** | `4.00%` | At least one project entry | `candidate_profiles.projects_data` |
| **Certifications & Credentials** | `3.00%` | At least one certification entry | `candidate_profiles.certifications_data` |
| **Professional Links** | `3.00%` | At least one LinkedIn, GitHub, or Portfolio URL | `candidate_profiles.linkedin_url`, `github_url`, `portfolio_url` |
| **Subtotal** | **`15.00%`** | Boosters only — never substitute for missing mandatory items | |

---

## 3. Strict Dual-Condition Rule & Application Gate

$$\text{Eligible} = \left( \text{TotalScore} \ge 85.0\% \right) \land \left( \text{missing\_mandatory} = \emptyset \right)$$

- If a candidate fills 6 mandatory fields + all 4 optional sections ($15\%$) but lacks an uploaded resume ($0 / 21.25\%$), total score is $78.75\%$ and `missing_mandatory` contains `"resume"` — so `is_eligible` is strictly `False`.
- Even if a candidate's arithmetic total were $\ge 85\%$ under any edge combination while a mandatory requirement failed, `missing_mandatory != []` keeps `is_eligible = False`.

### Backend Enforcement (`backend/app/api/applications.py`)
`POST /api/applications` calls `validate_or_reject_application(current_user, db)`:
- Raises `HTTP 422 Unprocessable Entity` with structured metadata (`profile_completeness`, `eligibility_threshold`, `missing_mandatory`, `optional_suggestions`, `error_code: "PROFILE_INCOMPLETE"`) before checking duplicate applications or writing database rows.

Candidates can also query their live breakdown via `GET /api/candidate/eligibility` (and profile updates return updated completeness metadata).

---

## 4. Frontend User Experience

- **Profile Completeness Widget (`src/pages/candidate/CandidateProfile.jsx`)**: Real-time visual progress ring, eligibility pill, interactive checklist scrolling directly to missing mandatory fields, and point-value hints for optional sections.
- **Job Board & Apply Gating (`CandidateJobs.jsx`, `CandidateJobDetail.jsx`, `CandidateApplyJob.jsx`)**: Prevents incomplete submissions client-side and links directly to `/candidate/profile` with missing items highlighted.

---

## 5. Automated Verification

- **Backend**:
  - `backend/tests_py/test_profile_85_eligibility.py`
  - `backend/tests_py/test_mandatory_resume_and_profile_completion.py`
- **Frontend**:
  - `tests/profile_completeness.test.js` (`node --test tests/profile_completeness.test.js`) verifying exact weight parity (`85.0` mandatory + `15.0` optional = `100.0`) with the backend service.
