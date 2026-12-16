# HiringWala — Project Audit & Technical Documentation

## Index

This directory contains the technical architecture reference, subsystem walkthroughs, API/schema specifications, security controls, and test guides for the **HiringWala AI Recruitment Platform**.

| Document | Contents |
|---|---|
| [01-executive-summary.md](./01-executive-summary.md) | Project overview, core workflows, and high-level feature/tech stack summary |
| [02-architecture.md](./02-architecture.md) | 3-tier system architecture, repository layout, Redis/WebSocket topology, transaction model, and data flows |
| [03-database-models.md](./03-database-models.md) | All 25 SQLAlchemy 2.0 tables, relationships, indexes, and Alembic migration history (`0001`–`0016`) |
| [04-api-reference.md](./04-api-reference.md) | Complete REST API router inventory (`15` routers) and WebSocket ticket/message protocol |
| [05-auth-security.md](./05-auth-security.md) | PyJWT + refresh rotation, Argon2id hashing, Redis revocation, single-use tickets, RBAC, tenant isolation, and audit scrubbing |
| [06-resume-pipeline.md](./06-resume-pipeline.md) | Resume upload -> extraction (`pdfplumber`/`docx`/`pytesseract`) -> Gemini/heuristic parsing -> prefill, consent gate, embeddings & fail-closed storage |
| [07-scoring-ranking.md](./07-scoring-ranking.md) | Three-layer explainable scoring, `pgvector` semantic matching modes, dense ranking (`1, 1, 2, 3, 3, 4`), and recruiter overrides |
| [08-profile-eligibility.md](./08-profile-eligibility.md) | Dual-condition 85% profile completion engine, mandatory vs. optional weights, and application gating |
| [09-frontend-pages.md](./09-frontend-pages.md) | React 19 + Vite 8 SPA structure, `apiFetch` auth refresh loop, WebSocket client lifecycle, and portal pages |
| [10-testing-setup.md](./10-testing-setup.md) | Local/Docker setup, environment variables, backend Pytest (`429` tests) and frontend Node (`135` tests) verification |
| [11-viva-prep.md](./11-viva-prep.md) | Anticipated technical defense Q&A aligned with the current codebase implementation |
| [12-implementation-status.md](./12-implementation-status.md) | Code-verified subsystem matrix and links to operational status ([`docs/STATUS.md`](../STATUS.md)) |

## Related Documentation Guides

- [Central Project Status](../STATUS.md) · [Features Inventory](../FEATURES.md) · [Role Permissions Matrix](../ROLE_PERMISSIONS.md)
- [AI Consent & Data Privacy](../AI_CONSENT_AND_DATA_PRIVACY.md) · [Background Workers](../BACKGROUND_WORKERS.md) · [Database Operations](../DATABASE_OPERATIONS.md)
- [Redis Caching Guide](../redis-caching-guide.md) · [Monitoring Guide](../monitoring-guide.md) · [TLS Renewal](../tls-renewal.md)

---

> Updated 2026-12-15 based on direct inspection of the codebase through Track B6 (`0011`–`0013`) and Phase 3 (`0014`–`0016`: Candidate Avatars, Organization Logos, Storage Fail-Closed & Compose Hardening).
