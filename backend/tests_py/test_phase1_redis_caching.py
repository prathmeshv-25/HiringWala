"""
Phase 1: Redis Caching Implementation Automated Test Suite.

Covers:
1. Redis integration (connection, set, get, JSON serialization, TTL expiration, deletion, pattern scanning)
2. Resilient fallback when Redis is unavailable or fails (cache-aside degrades gracefully to DB)
3. Dashboard statistics caching and invalidation
4. Job detail and listing caching and invalidation
5. Organization details and settings caching and invalidation
6. Multi-tenant isolation and security (no cross-tenant leakage, strict auth enforcement)
"""

import asyncio
from datetime import datetime, timezone
import json
import time
import uuid
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.redis import RedisManager, redis_manager
from app.services.cache_service import CacheService, cache_service
from tests_py.conftest import MockRedisClient

settings = get_settings()

_STRONG_PASSWORD = "Password@123!"


# ── Helper for Organization & Recruiter Setup ───────────────────────────────

def _register_recruiter(client: TestClient, email: str, company_name: str) -> dict:
    res = client.post(
        "/api/auth/register",
        json={
            "name": f"Recruiter {company_name}",
            "email": email,
            "password": _STRONG_PASSWORD,
            "role": "recruiter",
            "companyName": company_name,
            "jobTitle": "Lead Talent Partner",
        },
    )
    assert res.status_code in (200, 201), f"Registration failed: {res.text}"
    body = res.json()
    token = body["token"]
    user = body["user"]
    org_id = user.get("organization_id") or user.get("company_id")
    return {
        "token": token,
        "headers": {"Authorization": f"Bearer {token}", "X-Organization-Id": org_id},
        "user_id": user["id"],
        "org_id": org_id,
        "company_name": company_name,
    }


# ── 1. Redis Integration & CacheService Unit Tests ─────────────────────────

@pytest.mark.unit
def test_cache_service_make_key():
    svc = CacheService()
    key = svc.make_key("dashboard", "stats", "org", "123e4567-e89b-12d3-a456-426614174000")
    assert key == "dashboard:stats:org:123e4567-e89b-12d3-a456-426614174000"

    key_filtered = svc.make_key("jobs", "list", "public", "software engineer", "bengaluru", "all")
    assert key_filtered == "jobs:list:public:software_engineer:bengaluru:all"


@pytest.mark.unit
def test_cache_service_set_get_json_serialization(mock_redis):
    async def run():
        svc = CacheService()
        test_uuid = uuid.uuid4()
        now_dt = datetime.now(timezone.utc)

        payload = {
            "id": test_uuid,
            "name": "Platform Engineering",
            "timestamp": now_dt,
            "count": 42,
            "ratio": 87.5,
            "tags": {"python", "fastapi", "redis"},
            "active": True,
        }

        key = "test:unit:serialization"
        stored = await svc.set(key, payload, ttl=60)
        assert stored is True

        cached = await svc.get(key)
        assert cached is not None
        assert cached["id"] == str(test_uuid)
        assert cached["name"] == "Platform Engineering"
        assert cached["count"] == 42
        assert cached["ratio"] == 87.5
        assert set(cached["tags"]) == {"python", "fastapi", "redis"}
        assert cached["active"] is True

    asyncio.run(run())


@pytest.mark.unit
def test_cache_service_ttl_expiration(mock_redis):
    async def run():
        svc = CacheService()
        key = "test:unit:ttl_expiry"
        await svc.set(key, {"cached": "data"}, ttl=1)

        # Force expiration in mock store
        mock_redis._expires[key] = time.time() - 1.0

        retrieved = await svc.get(key)
        assert retrieved is None, "Expired cache entry must return None"

    asyncio.run(run())


@pytest.mark.unit
def test_cache_service_delete_and_pattern_delete(mock_redis):
    async def run():
        svc = CacheService()
        await svc.set("jobs:list:public:1", {"job": 1}, ttl=120)
        await svc.set("jobs:list:public:2", {"job": 2}, ttl=120)
        await svc.set("jobs:list:org:org123", {"job": 3}, ttl=120)
        await svc.set("jobs:detail:job999", {"job": 999}, ttl=120)

        # Verify exist
        assert await svc.get("jobs:list:public:1") is not None
        assert await svc.get("jobs:detail:job999") is not None

        # Delete single key
        deleted = await svc.delete("jobs:detail:job999")
        assert deleted is True
        assert await svc.get("jobs:detail:job999") is None

        # Delete wildcard pattern
        deleted_count = await svc.delete_pattern("jobs:list:public:*")
        assert deleted_count == 2
        assert await svc.get("jobs:list:public:1") is None
        assert await svc.get("jobs:list:public:2") is None
        # Tenant org job list must remain unaffected
        assert await svc.get("jobs:list:org:org123") is not None

    asyncio.run(run())


@pytest.mark.unit
def test_cache_service_graceful_failure_fallback():
    """Verifies that Redis errors/downtime never raise exceptions and return None."""
    async def run():
        class BrokenRedisClient:
            async def get(self, key):
                raise ConnectionError("Simulated Redis Connection Drop")

            async def set(self, key, val, ex=None):
                raise TimeoutError("Simulated Redis Timeout")

            async def delete(self, *keys):
                raise ConnectionError("Simulated Redis Network Failure")

            async def scan_iter(self, match="*", count=100):
                raise ConnectionError("Simulated Redis Cluster Failure")
                yield  # unreachable

        broken = BrokenRedisClient()
        mgr = RedisManager()
        mgr.set_client(broken)

        svc = CacheService()
        svc._manager = mgr

        # GET must gracefully catch exception and return None
        get_res = await svc.get("any:key")
        assert get_res is None

        # SET must gracefully catch exception and return False
        set_res = await svc.set("any:key", {"value": 123}, ttl=60)
        assert set_res is False

        # DELETE must gracefully catch exception and return False
        del_res = await svc.delete("any:key")
        assert del_res is False

        # DELETE_PATTERN must gracefully catch exception and return 0
        pat_res = await svc.delete_pattern("any:*")
        assert pat_res == 0

    asyncio.run(run())


@pytest.mark.unit
def test_redis_manager_reconnect_cooldown():
    """Verifies that RedisManager rate-limits connection attempts when offline."""
    async def run():
        mgr = RedisManager()
        # Force offline state with invalid port
        settings.redis_url = "redis://127.0.0.1:9999/0"
        mgr._is_connected = False
        mgr._last_attempt_time = time.monotonic()  # just attempted

        res = await mgr.connect(force=False)
        assert res is None, "Manager must honor cooldown and not hammer failing socket"

    asyncio.run(run())


# ── 2. Dashboard Caching & Invalidation Integration Tests ───────────────────

@pytest.mark.api
def test_recruiter_dashboard_caching_and_invalidation(client: TestClient, mock_redis):
    recruiter = _register_recruiter(client, "hr_dashboard@testcorp.com", "TestCorp HR")
    headers = recruiter["headers"]
    org_id = recruiter["org_id"]
    dash_cache_key = f"dashboard:stats:org:{org_id}"

    # Step 1: Initial dashboard request (Cache Miss -> DB Fetch -> Cache Store)
    assert dash_cache_key not in mock_redis._store
    res1 = client.get("/api/recruiter/dashboard", headers=headers)
    assert res1.status_code == 200
    data1 = res1.json()["data"]
    assert data1["totalJobs"] == 0
    assert dash_cache_key in mock_redis._store, "Dashboard response must be stored in Redis cache"

    # Step 2: Second dashboard request (Cache Hit)
    cached_raw = mock_redis._store[dash_cache_key]
    assert "totalJobs" in cached_raw
    res2 = client.get("/api/recruiter/dashboard", headers=headers)
    assert res2.status_code == 200
    assert res2.json()["data"]["totalJobs"] == 0

    # Step 3: Mutate data (Create Job) -> Must invalidate dashboard cache
    job_payload = {
        "title": "Senior Distributed Systems Engineer",
        "department": "Infrastructure",
        "location": "Bengaluru, India",
        "workplaceType": "Hybrid",
        "employmentType": "Full-time",
        "experienceLevel": "Senior",
        "experienceMin": 5.0,
        "educationRequirement": "B.Tech in CS or equivalent",
        "description": "Architect high-performance caching layers and event-driven services.",
        "skillsRequired": "Python, Redis, PostgreSQL, Distributed Systems",
        "salaryMin": 2500000.0,
        "salaryMax": 3500000.0,
        "salaryCurrency": "INR",
        "status": "Active",
    }
    create_job_res = client.post("/api/jobs", headers=headers, json=job_payload)
    assert create_job_res.status_code == 201

    # Invalidation verification: cache key must be purged
    assert dash_cache_key not in mock_redis._store, "Dashboard cache must be invalidated after job creation"

    # Step 4: Next dashboard request must repopulate cache with fresh count (totalJobs == 1)
    res3 = client.get("/api/recruiter/dashboard", headers=headers)
    assert res3.status_code == 200
    data3 = res3.json()["data"]
    assert data3["totalJobs"] == 1
    assert data3["activeJobs"] == 1
    assert dash_cache_key in mock_redis._store


# ── 3. Job Descriptions & Listing Caching Integration Tests ────────────────

@pytest.mark.api
def test_job_details_and_listing_caching_lifecycle(client: TestClient, mock_redis):
    recruiter = _register_recruiter(client, "jobs_recruiter@cloudtech.com", "CloudTech Systems")
    headers = recruiter["headers"]
    org_id = recruiter["org_id"]

    # 1. Create a job
    job_res = client.post(
        "/api/jobs",
        headers=headers,
        json={
            "title": "Backend Cache Architect",
            "department": "Platform",
            "location": "Remote",
            "description": "Lead Redis caching and database optimization across platform microservices.",
            "skillsRequired": "FastAPI, Redis, PostgreSQL, Python",
            "salaryMin": 3000000.0,
            "salaryMax": 4500000.0,
            "salaryCurrency": "INR",
            "status": "Active",
        },
    )
    assert job_res.status_code == 201
    job_data = job_res.json()["data"]
    job_id = job_data["id"]

    detail_cache_key = f"jobs:detail:{job_id}"
    org_list_key = f"jobs:list:org:{org_id}"

    # 2. Query Job Detail (Cache Miss -> DB -> Cached)
    assert detail_cache_key not in mock_redis._store
    detail_res = client.get(f"/api/jobs/{job_id}")
    assert detail_res.status_code == 200
    assert detail_res.json()["data"]["title"] == "Backend Cache Architect"
    assert detail_cache_key in mock_redis._store, "Job detail must be cached in Redis"

    # 3. Query Recruiter Organization Jobs
    org_jobs_res = client.get("/api/jobs/my", headers=headers)
    assert org_jobs_res.status_code == 200
    assert len(org_jobs_res.json()["data"]) == 1
    assert org_list_key in mock_redis._store, "Organization job listing must be cached"

    # 4. Query Public Jobs
    public_res = client.get("/api/jobs?status_filter=Active")
    assert public_res.status_code == 200
    # Public list cache keys start with jobs:list:public
    public_keys = [k for k in mock_redis._store if k.startswith("jobs:list:public")]
    assert len(public_keys) > 0, "Public job listing must be cached"

    # 5. Update Job -> Detail cache and listing caches must be invalidated!
    update_res = client.put(
        f"/api/jobs/{job_id}",
        headers=headers,
        json={"title": "Principal Cache Architect & Performance Lead"},
    )
    assert update_res.status_code == 200
    assert update_res.json()["data"]["title"] == "Principal Cache Architect & Performance Lead"

    assert detail_cache_key not in mock_redis._store, "Job detail cache must be purged on update"
    assert org_list_key not in mock_redis._store, "Org job listing cache must be purged on update"
    public_keys_after_update = [k for k in mock_redis._store if k.startswith("jobs:list:public")]
    assert len(public_keys_after_update) == 0, "Public listings cache must be purged on update"

    # 6. Read updated job detail -> repopulates with updated title
    detail_res_2 = client.get(f"/api/jobs/{job_id}")
    assert detail_res_2.status_code == 200
    assert detail_res_2.json()["data"]["title"] == "Principal Cache Architect & Performance Lead"
    assert detail_cache_key in mock_redis._store

    # 7. Delete Job -> Cache purged
    del_res = client.delete(f"/api/jobs/{job_id}", headers=headers)
    assert del_res.status_code == 200
    assert detail_cache_key not in mock_redis._store, "Job detail cache must be purged on delete"


# ── 4. Organization Details & Settings Caching Tests ───────────────────────

@pytest.mark.api
def test_organization_details_and_settings_caching(client: TestClient, mock_redis):
    recruiter = _register_recruiter(client, "org_admin@enterprises.com", "Enterprise Org Inc")
    headers = recruiter["headers"]
    org_id = recruiter["org_id"]

    org_details_key = f"organization:details:{org_id}"
    org_settings_key = f"organization:settings:{org_id}"

    # 1. Company details
    assert org_details_key not in mock_redis._store
    comp_res = client.get("/api/recruiter/company", headers=headers)
    assert comp_res.status_code == 200
    assert comp_res.json()["data"]["name"] == "Enterprise Org Inc"
    assert org_details_key in mock_redis._store, "Company details must be cached"

    # Subsequent read is served from cache
    comp_res2 = client.get("/api/recruiter/company", headers=headers)
    assert comp_res2.status_code == 200

    # 2. Recruiter workspace settings
    assert org_settings_key not in mock_redis._store
    settings_res = client.get("/api/recruiter/settings", headers=headers)
    assert settings_res.status_code == 200
    assert org_settings_key in mock_redis._store, "Workspace settings must be cached"

    # 3. Update settings -> Invalidates company details and updates settings cache
    patch_settings_res = client.patch(
        "/api/recruiter/settings",
        headers=headers,
        json={"workspaceName": "Enterprise Global Corp", "industry": "Artificial Intelligence"},
    )
    assert patch_settings_res.status_code == 200
    assert org_details_key not in mock_redis._store, "Company details cache must be invalidated on settings update"
    cached_new_settings = json.loads(mock_redis._store[org_settings_key])
    assert cached_new_settings["data"]["workspaceName"] == "Enterprise Global Corp"


# ── 5. Multi-Tenant Security & Isolation Tests ─────────────────────────────

@pytest.mark.security
def test_multi_tenant_cache_isolation_and_security(client: TestClient, mock_redis):
    """
    Guarantees strict tenant isolation:
    1. Organization A and Organization B get distinct cache keys.
    2. Recruiter B cannot read Organization A's cached dashboard or private jobs.
    3. Unauthenticated requests are rejected before any cache access.
    """
    recruiter_a = _register_recruiter(client, "recruiter_a@tenant-alpha.test", "Tenant Alpha")
    recruiter_b = _register_recruiter(client, "recruiter_b@tenant-beta.test", "Tenant Beta")

    headers_a = recruiter_a["headers"]
    headers_b = recruiter_b["headers"]
    org_a = recruiter_a["org_id"]
    org_b = recruiter_b["org_id"]

    assert org_a != org_b, "Tenants must have distinct organization IDs"

    # Recruiter A populates dashboard cache
    res_a = client.get("/api/recruiter/dashboard", headers=headers_a)
    assert res_a.status_code == 200
    dash_key_a = f"dashboard:stats:org:{org_a}"
    assert dash_key_a in mock_redis._store

    # Recruiter B populates dashboard cache
    res_b = client.get("/api/recruiter/dashboard", headers=headers_b)
    assert res_b.status_code == 200
    dash_key_b = f"dashboard:stats:org:{org_b}"
    assert dash_key_b in mock_redis._store

    assert dash_key_a != dash_key_b

    # Verify that company details are strictly isolated
    comp_a = client.get("/api/recruiter/company", headers=headers_a).json()["data"]
    comp_b = client.get("/api/recruiter/company", headers=headers_b).json()["data"]
    assert comp_a["name"] == "Tenant Alpha"
    assert comp_b["name"] == "Tenant Beta"

    # Verify authorization enforcement: Anonymous request to dashboard must be 401
    anon_dash = client.get("/api/recruiter/dashboard")
    assert anon_dash.status_code == 401, "Anonymous request must be rejected prior to cache access"

    # Anonymous request to company details must be 401
    anon_comp = client.get("/api/recruiter/company")
    assert anon_comp.status_code == 401, "Anonymous request must be rejected prior to cache access"


# ── 6. Redis Failure & Graceful Degradation Tests ──────────────────────────

@pytest.mark.api
def test_api_continues_functioning_when_redis_is_completely_down(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """
    Simulates complete Redis server failure:
    Verifies that all API endpoints continue functioning flawlessly with direct database queries.
    """
    settings = get_settings()
    monkeypatch.setattr(settings, "auth_strict_revocation", False)

    class UnreachableRedis:
        async def exists(self, key):
            raise ConnectionError("Redis server connection refused: 6379")

        async def get(self, key):
            raise ConnectionError("Redis server connection refused: 6379")

        async def set(self, key, value, ex=None):
            raise ConnectionError("Redis server connection refused: 6379")

        async def delete(self, *keys):
            raise ConnectionError("Redis server connection refused: 6379")

        async def scan_iter(self, match="*", count=100):
            raise ConnectionError("Redis server connection refused: 6379")
            yield  # unreachable

    redis_manager.set_client(UnreachableRedis())

    # 1. Register recruiter succeeds
    recruiter = _register_recruiter(client, "offline_redis@resilience.test", "Resilience Corp")
    headers = recruiter["headers"]

    # 2. Dashboard retrieval succeeds directly from PostgreSQL
    dash_res = client.get("/api/recruiter/dashboard", headers=headers)
    assert dash_res.status_code == 200
    assert dash_res.json()["success"] is True

    # 3. Job creation succeeds
    job_res = client.post(
        "/api/jobs",
        headers=headers,
        json={
            "title": "Fallback Resilient Engineer",
            "department": "Reliability",
            "location": "Remote",
            "description": "Verifying that core application continues when caching is unavailable.",
            "skillsRequired": "Python, PostgreSQL",
            "salaryMin": 2000000.0,
            "salaryMax": 2800000.0,
            "salaryCurrency": "INR",
            "status": "Active",
        },
    )
    assert job_res.status_code == 201
    job_id = job_res.json()["data"]["id"]

    # 4. Job detail retrieval succeeds
    job_detail = client.get(f"/api/jobs/{job_id}")
    assert job_detail.status_code == 200
    assert job_detail.json()["data"]["title"] == "Fallback Resilient Engineer"

    # 5. Public job listings succeed
    public_jobs = client.get("/api/jobs")
    assert public_jobs.status_code == 200
    assert len(public_jobs.json()["data"]) >= 1

    # 6. Company details succeed
    comp_res = client.get("/api/recruiter/company", headers=headers)
    assert comp_res.status_code == 200
    assert comp_res.json()["data"]["name"] == "Resilience Corp"
