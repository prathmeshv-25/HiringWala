# HiringWala — Scoring Model & Dense Ranking Engine

## 1. Executive Summary

HiringWala separates **screening evaluation** (per-application AI + deterministic scoring executed in `scorer.py` and `screening_service.py`) from **leaderboard ranking** (dense ranking executed in `backend/app/api/rankings.py` and mirrored in `src/utils/ranking.js`):

1. **Three-Layer Application Screening (`backend/app/services/scoring/scorer.py`)**:
   - **Layer 1 (Deterministic Eligibility)**: Hard checks for work authorization, location policy, minimum experience, and explicit mandatory skills.
   - **Layer 2 (Explainable Weighted Match)**: Skills (`40%`), Experience (`30%`), Education (`20%`), and Other Evidence (`10%`).
   - **Layer 3 (Semantic Similarity Signal)**: TF-IDF unigram/bigram cosine similarity (`semantic_matcher.py`) plus optional `pgvector` / `gemini-embedding-2` section similarity (`semantic_matching_service.py`) supporting `shadow`, `active`, or `legacy` calibration.
2. **Pre- vs. Post-Interview Leaderboard Scoring (`rankings.py` & `src/utils/ranking.js`)**:
   - **Pre-Interview**: Normalized `(0.40 * SkillMatchScore + 0.30 * ResumeScore) / 0.70`.
   - **Post-Interview**: Composite `(0.40 * SkillMatchScore) + (0.30 * ResumeScore) + (0.30 * InterviewScore)`.
   - **Recruiter Override**: Sovereign human override sets the authoritative candidate score with mandatory written audit justification.
3. **Mathematical Dense Ranking (`1, 1, 2, 3, 3, 4`)**:
   - Tied full-precision scores ($\Delta < 10^{-9}$) share the same rank without skipping consecutive rank integers.

---

## 2. Three-Layer Screening Architecture (`screen_candidate_three_layer`)

```text
Application Submitted (`POST /api/applications`)
    │
    ▼ (Nested savepoint `with db.begin_nested():`, `auto_commit=False`)
┌─────────────────────────────────────────────────────────────────────────┐
│ Missing Job Requirements Fallback                                       │
│ If job lacks skills, min exp, education, and >20 char description:      │
│ -> `overall_score = 0.0`, `needs_human_review = True`                   │
└────────────────────────────────────┬────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ Layer 2: Explainable Component Scoring                                  │
│ • Skills (`skills_weight = 0.40`): exact, synonym & partial matches     │
│ • Experience (`experience_weight = 0.30`): candidate vs min required    │
│ • Education (`education_weight = 0.20`): degree tier comparison         │
│ • Other (`other_weight = 0.10`): baseline evidence score                │
└────────────────────────────────────┬────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ Layer 3: Semantic Similarity Signal (`shadow` | `active` | `legacy`)    │
│ • Legacy/Shadow: TF-IDF cosine calibration (`semantic_matcher.py`),     │
│   while computing/exposing optional Gemini section embedding scores     │
│ • Active (`SEMANTIC_MATCHING_ENABLED=true`): uses section embedding     │
│   calibration clamped by `SEMANTIC_SCORE_ADJUSTMENT_MAX` (default 5.0)  │
└────────────────────────────────────┬────────────────────────────────────┘
                                     ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ Layer 1: Deterministic Eligibility Gate & Human Review Flags            │
│ • Checks work auth, location, experience threshold & mandatory skills   │
│ • If `eligibility.passed == False`: caps `overall_score <= 35.0`        │
│ • Low extraction confidence (`< 0.65`) or skill gaps flag human review  │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Leaderboard Composite Formulas (`rankings.py` & `src/utils/ranking.js`)

### 3.1 Pre-Interview Formula (No Interview Score Yet)
$$\text{Pre-Interview Score} = \frac{0.40 \times \text{SkillMatchScore} + 0.30 \times \text{ResumeScore}}{0.70}$$

Dividing by $0.70$ scales the pre-interview score to $0\text{–}100$ rather than capping candidates at $70.0$.

### 3.2 Post-Interview Composite Formula
$$\text{Post-Interview Score} = (0.40 \times \text{SkillMatchScore}) + (0.30 \times \text{ResumeScore}) + (0.30 \times \text{InterviewScore})$$

| Component | Weight | Source |
|---|---:|---|
| **Skill Match Score** | `40%` | `Screening.skills_score` / `Application.skill_match_score` |
| **Resume AI Score** | `30%` | `Screening.overall_score` / `Application.resume_score` |
| **Interview Score** | `30%` | Recorded panel evaluation score (`InterviewEvaluation` / `rankings/evaluate`) |

### 3.3 Human Sovereignty & Auditable Override
- `POST /api/rankings/override`: Updates `Screening.recruiter_override = True`, `recruiter_override_score`, `recruiter_override_notes`, and records `"recruiter_score_override"` in `audit_logs` within a single transaction.
- `PATCH /api/rankings/decision/{application_id}`: Records recruiter shortlist/hire/reject decision atomically and sends real-time notification strictly post-commit.

---

## 4. Dense Ranking & Tie-Breaking (`1, 1, 2, 3, 3, 4`)

### 4.1 Why Dense Ranking?
If two candidates tie at Rank `#1`, the next candidate is genuinely the `#2` option in the hiring funnel. Skipping to `#3` (standard competition ranking) misleads interviewers into assuming a second-place candidate is missing.

### 4.2 Full-Precision Epsilon & Deterministic Sort
- **Epsilon Threshold**: $\epsilon = 10^{-9}$. Two scores $S_1, S_2$ are tied if and only if $|S_1 - S_2| < 10^{-9}$.
- **Unrounded Comparison**: `82.59` and `82.52` both format cleanly for display as `82.6%`, yet receive consecutive dense ranks (`#1`, `#2`) because ranking evaluates unrounded floats.
- **Pending Scores**: Candidates without a numeric score receive `rank: null` (`isPendingRank: true` on frontend) rather than a misleading numeric rank.
- **Deterministic Row Order**:
  1. Descending by full-precision `raw_score`
  2. Ascending by lowercase candidate name
  3. Ascending by string application ID (stabilizes UI order without changing shared dense rank badges)

---

## 5. Semantic Embedding Endpoints (`pgvector`)

Recruiters can trigger and inspect section-level vector matches for any organization job without ever exposing raw embedding arrays (resume section embeddings are generated only when active candidate `v2.1` Gemini consent exists):
- `POST /api/jobs/{job_id}/embeddings/regenerate` — Regenerates job section embeddings (`JobSectionEmbedding`) and invalidates cached job matches.
- `GET /api/jobs/{job_id}/embeddings/status` — Returns section count, section types, model name, dimensions, and job status.
- `GET /api/jobs/{job_id}/semantic-matches` — Paginated section-level match breakdown (`page`, `page_size`, `min_score`) stripping raw embedding vectors.

---

## 6. Automated Test Coverage

- **Backend**:
  - `backend/tests/test_dense_ranking.py` — Shared ranks on ties, consecutive rank progression, prompt dataset `1, 1, 2, 3, 3, 4`, unrounded precision separation, and pending score handling.
  - `backend/tests_py/test_scoring_and_eligibility.py`, `test_rankings_workflow.py`, `test_scoring_and_semantic_api.py`, `test_semantic_matching.py`, `test_semantic_matching_e2e.py`.
- **Frontend**:
  - `tests/ranking.test.js` — Client-side dense ranking parity (`src/utils/ranking.js`), pre/post-interview score formulas, formatting, and badge styles.
