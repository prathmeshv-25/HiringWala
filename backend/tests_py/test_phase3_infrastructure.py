"""
Phase 3 Infrastructure & Security Headers Tests (SEC-F01, SEC-F02).
Verifies:
1. SEC-F02: Plain HTTP requests NEVER emit Strict-Transport-Security.
2. SEC-F01: Untrusted public clients (e.g. 203.0.113.195) forging X-Forwarded-Proto: https NEVER receive HSTS.
3. SEC-F01: Untrusted internal clients (e.g. 10.0.0.99, 192.168.1.50) forging X-Forwarded-Proto: https NEVER receive HSTS.
4. SEC-F01 / SEC-F02: Verified trusted Docker proxy clients (172.28.0.0/28, the production proxy_net) and
   loopback forwarding HTTPS receive HSTS.
5. SEC-F01 / SEC-F02: Trusted proxies forwarding cleartext HTTP do NOT receive HSTS.
6. SEC-F02: Legitimate direct HTTPS requests emit the hardened HSTS policy (max-age=31536000, without includeSubDomains).
7. WebSocket query-string authentication rejection (WS_1008).
8. SEC-F01: Forged X-Real-IP headers from untrusted clients do not spoof rate-limit identity.
9. SEC-F01: Forged X-Forwarded-For headers from untrusted clients do not spoof rate-limit identity.
10. SEC-F01: Production trusted_proxies validator rejects 'testclient' and CIDRs broader than /16.
"""

import pytest
from fastapi.testclient import TestClient
from app.main import app


def test_plain_http_never_emits_hsts():
    """Ordinary cleartext HTTP requests must NEVER emit Strict-Transport-Security (RFC 6797 §7.2)."""
    http_client = TestClient(app, base_url="http://testserver")
    res = http_client.get("/api/health/live")
    assert res.status_code == 200
    assert "strict-transport-security" not in res.headers
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "DENY"


def test_forged_forwarded_proto_from_untrusted_public_client_rejected():
    """
    SEC-F01: An untrusted public internet client attempting to forge X-Forwarded-Proto: https
    must NOT influence security policy or trigger HSTS emission.
    """
    untrusted_public = TestClient(app, base_url="http://testserver", client=("203.0.113.195", 50000))
    res = untrusted_public.get(
        "/api/health/live",
        headers={"X-Forwarded-Proto": "https"},
    )
    assert res.status_code == 200
    assert "strict-transport-security" not in res.headers


def test_forged_forwarded_proto_from_untrusted_internal_client_rejected():
    """
    SEC-F01: An untrusted internal network client (e.g. 10.0.0.99 or 192.168.1.50)
    attempting to forge X-Forwarded-Proto: https must NOT be trusted by FastAPI.
    Only the actual Nginx-to-FastAPI boundary (proxy_net 172.28.0.0/28, loopback) is trusted.

    172.16.0.0 and 172.17.0.0 are outside the production proxy_net /28 and must be rejected.
    """
    for untrusted_ip in ("10.0.0.99", "192.168.1.50", "172.16.0.1", "172.17.0.5"):
        client = TestClient(app, base_url="http://testserver", client=(untrusted_ip, 50000))
        res = client.get(
            "/api/health/live",
            headers={"X-Forwarded-Proto": "https"},
        )
        assert res.status_code == 200, f"Expected 200 from {untrusted_ip}"
        assert "strict-transport-security" not in res.headers, (
            f"HSTS must NOT be emitted for untrusted client {untrusted_ip} "
            "even when it forges X-Forwarded-Proto: https"
        )


def test_trusted_docker_proxy_net_forwarded_https_emits_hsts():
    """
    SEC-F01: A verified Nginx reverse proxy on the production proxy_net (172.28.0.0/28)
    forwarding X-Forwarded-Proto: https correctly triggers HSTS emission.

    172.28.0.2 is a typical address Docker assigns to the backend container inside the /28.
    The TRUSTED_PROXIES default in tests is "127.0.0.1,::1" (dev default).  To test the
    /28 path we set the env var before importing settings.
    """
    import os
    from unittest.mock import patch
    from app.core.config import get_settings

    # Temporarily configure the proxy_net /28 as the trusted proxy for this test
    with patch.dict(os.environ, {"TRUSTED_PROXIES": "172.28.0.0/28"}):
        # Clear the lru_cache so the patched env is picked up
        get_settings.cache_clear()
        try:
            proxy_client = TestClient(app, base_url="http://testserver", client=("172.28.0.2", 50000))
            res = proxy_client.get(
                "/api/health/live",
                headers={"X-Forwarded-Proto": "https"},
            )
            assert res.status_code == 200
            assert res.headers.get("strict-transport-security") == "max-age=31536000"
        finally:
            get_settings.cache_clear()


def test_trusted_proxy_forwarded_https_emits_hsts():
    """A verified trusted loopback proxy forwarding X-Forwarded-Proto: https emits HSTS."""
    trusted_proxy_client = TestClient(app, base_url="http://127.0.0.1")
    res = trusted_proxy_client.get(
        "/api/health/live",
        headers={"X-Forwarded-Proto": "https"},
    )
    assert res.status_code == 200
    assert res.headers.get("strict-transport-security") == "max-age=31536000"


def test_trusted_proxy_forwarded_http_does_not_emit_hsts():
    """A verified trusted proxy forwarding X-Forwarded-Proto: http does NOT emit HSTS."""
    trusted_proxy_client = TestClient(app, base_url="http://127.0.0.1")
    res = trusted_proxy_client.get(
        "/api/health/live",
        headers={"X-Forwarded-Proto": "http"},
    )
    assert res.status_code == 200
    assert "strict-transport-security" not in res.headers


def test_verified_https_emits_hsts_policy(client: TestClient):
    """
    SEC-F02: Legitimate HTTPS requests emit the hardened HSTS policy.
    includeSubDomains must NOT be present unless explicitly verified.
    """
    res = client.get("/api/health/live")
    assert res.status_code == 200

    headers = res.headers
    assert "strict-transport-security" in headers
    hsts = headers["strict-transport-security"]
    assert "max-age=31536000" in hsts
    assert "includeSubDomains" not in hsts  # Hardened: prevents locking out plain-HTTP subdomains

    assert headers.get("x-content-type-options") == "nosniff"
    assert headers.get("x-frame-options") == "DENY"
    assert headers.get("x-xss-protection") == "1; mode=block"
    assert headers.get("referrer-policy") == "strict-origin-when-cross-origin"


def test_websocket_rejects_query_token_if_attempted(client: TestClient):
    """
    SEC-03 / SEC-08: Passing reusable JWTs via query parameters must not be honored as legitimate URL auth.
    In-band authentication frame or single-use ticket is strictly required.
    """
    with pytest.raises(Exception):
        with client.websocket_connect("/api/ws?token=raw-leaked-jwt-in-url") as ws:
            pass


def test_rate_limit_client_ip_untrusted_direct_clients_ignored():
    """
    SEC-F01: Untrusted public and internal clients directly reaching FastAPI cannot spoof their IP
    via X-Forwarded-For or X-Real-IP headers.
    """
    from starlette.requests import Request
    from app.core.rate_limit import get_client_ip

    for direct_ip, forged_xff, forged_xri in [
        ("203.0.113.195", b"1.1.1.1", b"1.1.1.1"),          # public untrusted
        ("10.0.0.99",     b"203.0.113.50", b"203.0.113.50"), # RFC 1918 untrusted (not in trusted_proxies)
        ("192.168.1.50",  b"203.0.113.50", b"203.0.113.50"), # RFC 1918 untrusted
        ("172.16.0.1",    b"203.0.113.50", b"203.0.113.50"), # 172.16.x — outside proxy_net /28
        ("172.17.0.5",    b"203.0.113.50", b"203.0.113.50"), # 172.17.x — outside proxy_net /28
    ]:
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/auth/login",
            "headers": [
                (b"x-forwarded-for", forged_xff),
                (b"x-real-ip", forged_xri),
            ],
            "client": (direct_ip, 54321),
        }
        result = get_client_ip(Request(scope))
        assert result == direct_ip, (
            f"Expected direct IP {direct_ip!r}, got {result!r}. "
            f"Forged X-Forwarded-For={forged_xff!r} must not be trusted."
        )


def test_rate_limit_client_ip_trusted_docker_proxy_resolves_client():
    """
    SEC-F01: When direct connection is from the production proxy_net (172.28.0.0/28),
    X-Real-IP is respected, and X-Forwarded-For intermediate hops are correctly parsed.
    """
    import os
    from unittest.mock import patch
    from starlette.requests import Request
    from app.core.rate_limit import get_client_ip
    from app.core.config import get_settings

    with patch.dict(os.environ, {"TRUSTED_PROXIES": "172.28.0.0/28"}):
        get_settings.cache_clear()
        try:
            # Docker proxy on proxy_net with X-Real-IP
            scope_real = {
                "type": "http",
                "method": "GET",
                "path": "/api/auth/login",
                "headers": [
                    (b"x-real-ip", b"198.51.100.77"),
                ],
                "client": ("172.28.0.2", 54321),
            }
            assert get_client_ip(Request(scope_real)) == "198.51.100.77"

            # Docker proxy with X-Forwarded-For containing intermediate internal hop
            scope_ff = {
                "type": "http",
                "method": "GET",
                "path": "/api/auth/login",
                "headers": [
                    (b"x-forwarded-for", b"198.51.100.88, 10.0.0.1"),
                ],
                "client": ("172.28.0.2", 54321),
            }
            assert get_client_ip(Request(scope_ff)) == "198.51.100.88"
        finally:
            get_settings.cache_clear()


def test_forged_x_real_ip_from_untrusted_client_ignored():
    """
    SEC-F01: An untrusted direct client must not be able to forge X-Real-IP to
    assume a different identity for rate limiting or logging.
    """
    from starlette.requests import Request
    from app.core.rate_limit import get_client_ip

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/auth/login",
        "headers": [
            (b"x-real-ip", b"8.8.8.8"),
        ],
        "client": ("203.0.113.42", 55000),
    }
    assert get_client_ip(Request(scope)) == "203.0.113.42"


def test_forged_x_forwarded_for_from_untrusted_client_ignored():
    """
    SEC-F01: An untrusted direct client must not be able to forge X-Forwarded-For
    to impersonate a different IP for rate limiting purposes.
    """
    from starlette.requests import Request
    from app.core.rate_limit import get_client_ip

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/auth/login",
        "headers": [
            (b"x-forwarded-for", b"1.2.3.4, 5.6.7.8"),
        ],
        "client": ("198.51.100.77", 55001),
    }
    # Must use the actual direct connection IP, ignoring the forged chain
    assert get_client_ip(Request(scope)) == "198.51.100.77"


def test_production_trusted_proxies_rejects_testclient():
    """
    SEC-F01: The Settings.validate_trusted_proxies validator must reject 'testclient'
    when APP_ENV=production, preventing test-only sentinel values from leaking into production.
    """
    import os
    from unittest.mock import patch
    from pydantic import ValidationError
    from app.core.config import Settings

    with patch.dict(os.environ, {"APP_ENV": "production", "TRUSTED_PROXIES": "testclient"}):
        with pytest.raises(ValidationError) as exc_info:
            Settings(
                secret_key="a" * 64,
                database_url="postgresql+psycopg://user:pw@host:5432/db",
            )
        assert "testclient" in str(exc_info.value).lower()


def test_production_trusted_proxies_rejects_broad_cidr():
    """
    SEC-F01: The Settings.validate_trusted_proxies validator must reject CIDRs broader
    than /24 in production — this catches /12, /16, /23, /8, /0 and similar over-broad ranges.
    """
    import os
    from unittest.mock import patch
    from pydantic import ValidationError
    from app.core.config import Settings

    for broad_cidr in ("172.16.0.0/12", "172.16.0.0/16", "192.168.0.0/23", "10.0.0.0/8", "0.0.0.0/0"):
        with patch.dict(os.environ, {"APP_ENV": "production", "TRUSTED_PROXIES": broad_cidr}):
            with pytest.raises(ValidationError) as exc_info:
                Settings(
                    secret_key="a" * 64,
                    database_url="postgresql+psycopg://user:pw@host:5432/db",
                )
            assert "too broad" in str(exc_info.value).lower() or "TRUSTED_PROXIES" in str(exc_info.value), (
                f"Expected validation error about broad CIDR {broad_cidr!r}, "
                f"got: {exc_info.value}"
            )


def test_production_trusted_proxies_accepts_narrow_cidr():
    """
    SEC-F01: Narrow subnets (/24, /28) and individual host IPs (/32) must be accepted
    by the validator in APP_ENV=production.
    """
    import os
    from unittest.mock import patch
    from app.core.config import Settings

    for valid_proxy in ("172.28.0.0/28", "172.28.0.0/24", "172.28.0.10"):
        with patch.dict(os.environ, {"APP_ENV": "production", "TRUSTED_PROXIES": valid_proxy}):
            s = Settings(
                secret_key="a" * 64,
                database_url="postgresql+psycopg://user:pw@host:5432/db",
            )
            assert valid_proxy in s.trusted_proxies


def test_trusted_static_nginx_proxy_resolves_and_emits_hsts():
    """
    SEC-F01: When TRUSTED_PROXIES is configured with the exact static Nginx IP (172.28.0.10):
    1. Direct connection from 172.28.0.10 forwarding HTTPS emits HSTS.
    2. Direct connection from 172.28.0.10 with X-Real-IP resolves the real client IP.
    3. Direct connection from 172.28.0.15 (adjacent untrusted container on proxy_net) is REJECTED
       as untrusted, ignoring forged headers and not emitting HSTS.
    """
    import os
    from unittest.mock import patch
    from starlette.requests import Request
    from app.core.rate_limit import get_client_ip
    from app.core.config import get_settings

    with patch.dict(os.environ, {"TRUSTED_PROXIES": "172.28.0.10"}):
        get_settings.cache_clear()
        try:
            # 1. Trusted static Nginx proxy client (172.28.0.10)
            trusted_client = TestClient(app, base_url="http://testserver", client=("172.28.0.10", 50000))
            res = trusted_client.get(
                "/api/health/live",
                headers={"X-Forwarded-Proto": "https"},
            )
            assert res.status_code == 200
            assert res.headers.get("strict-transport-security") == "max-age=31536000"

            # 2. Rate-limit IP extraction from trusted static Nginx proxy
            scope_trusted = {
                "type": "http",
                "method": "GET",
                "path": "/api/auth/login",
                "headers": [
                    (b"x-real-ip", b"203.0.113.88"),
                ],
                "client": ("172.28.0.10", 54321),
            }
            assert get_client_ip(Request(scope_trusted)) == "203.0.113.88"

            # 3. Untrusted adjacent container on same subnet (172.28.0.15)
            untrusted_client = TestClient(app, base_url="http://testserver", client=("172.28.0.15", 50000))
            res_untrusted = untrusted_client.get(
                "/api/health/live",
                headers={"X-Forwarded-Proto": "https"},
            )
            assert res_untrusted.status_code == 200
            assert "strict-transport-security" not in res_untrusted.headers

            # 4. Forged X-Real-IP from adjacent container 172.28.0.15 is ignored
            scope_untrusted = {
                "type": "http",
                "method": "GET",
                "path": "/api/auth/login",
                "headers": [
                    (b"x-real-ip", b"1.1.1.1"),
                ],
                "client": ("172.28.0.15", 54321),
            }
            assert get_client_ip(Request(scope_untrusted)) == "172.28.0.15"
        finally:
            get_settings.cache_clear()


def test_testclient_trusted_in_development_not_production():
    """
    SEC-F01: The _is_trusted_proxy function must accept 'testclient' in development
    (enabling TestClient-based unit tests) but reject it in production.
    """
    import os
    from unittest.mock import patch
    from app.core.rate_limit import _is_trusted_proxy
    from app.core.config import get_settings

    # Development: testclient is trusted (enables pytest TestClient)
    with patch.dict(os.environ, {"APP_ENV": "development"}):
        get_settings.cache_clear()
        try:
            assert _is_trusted_proxy("testclient") is True
        finally:
            get_settings.cache_clear()

    # Production: testclient is NOT trusted (app_env check in _is_trusted_proxy)
    # Provide valid production settings so Settings validation passes even when CI sets SQLite DATABASE_URL.
    prod_secret = "a" * 64
    with patch.dict(os.environ, {
        "APP_ENV": "production",
        "TRUSTED_PROXIES": "172.28.0.0/28",
        "SECRET_KEY": prod_secret,
        "DATABASE_URL": "postgresql+psycopg://user:pw@host:5432/db",
    }):
        get_settings.cache_clear()
        try:
            assert _is_trusted_proxy("testclient") is False
        finally:
            get_settings.cache_clear()


def test_supabase_bucket_settings_defaults_and_blank_env_handling():
    """Bucket settings preserve valid defaults on unset/blank values and forward custom values."""
    import os
    from unittest.mock import patch
    from app.core.config import Settings

    env_unset = {
        k: v
        for k, v in os.environ.items()
        if k not in ("SUPABASE_RESUMES_BUCKET", "SUPABASE_AVATARS_BUCKET", "SUPABASE_ORG_LOGOS_BUCKET")
    }
    with patch.dict(os.environ, env_unset, clear=True):
        s_default = Settings(_env_file=None)
        assert s_default.supabase_resumes_bucket == "resumes"
        assert s_default.supabase_avatars_bucket == "avatars"
        assert s_default.supabase_org_logos_bucket == "organization-logos"

    with patch.dict(
        os.environ,
        {
            "SUPABASE_RESUMES_BUCKET": "",
            "SUPABASE_AVATARS_BUCKET": "   ",
            "SUPABASE_ORG_LOGOS_BUCKET": "\t",
        },
    ):
        s_blank = Settings(_env_file=None)
        assert s_blank.supabase_resumes_bucket == "resumes"
        assert s_blank.supabase_avatars_bucket == "avatars"
        assert s_blank.supabase_org_logos_bucket == "organization-logos"

    with patch.dict(
        os.environ,
        {
            "SUPABASE_RESUMES_BUCKET": " custom-resumes ",
            "SUPABASE_AVATARS_BUCKET": "custom-avatars",
            "SUPABASE_ORG_LOGOS_BUCKET": "custom-logos",
        },
    ):
        s_custom = Settings(_env_file=None)
        assert s_custom.supabase_resumes_bucket == "custom-resumes"
        assert s_custom.supabase_avatars_bucket == "custom-avatars"
        assert s_custom.supabase_org_logos_bucket == "custom-logos"


def test_compose_forwards_storage_bucket_env_consistently():
    """Both Compose files forward identical bucket vars to backend and deletion_worker."""
    from pathlib import Path
    import yaml

    repo_root = Path(__file__).resolve().parent.parent.parent
    expected_env = {
        "SUPABASE_RESUMES_BUCKET": "${SUPABASE_RESUMES_BUCKET:-resumes}",
        "SUPABASE_AVATARS_BUCKET": "${SUPABASE_AVATARS_BUCKET:-avatars}",
        "SUPABASE_ORG_LOGOS_BUCKET": "${SUPABASE_ORG_LOGOS_BUCKET:-organization-logos}",
    }

    for compose_name in ("docker-compose.yml", "docker-compose.prod.yml"):
        compose_data = yaml.safe_load((repo_root / compose_name).read_text(encoding="utf-8"))
        services = compose_data["services"]
        for svc_name in ("backend", "deletion_worker"):
            svc_env = services[svc_name]["environment"]
            for env_key, expected_expr in expected_env.items():
                assert svc_env.get(env_key) == expected_expr, (
                    f"{compose_name} service '{svc_name}' must set {env_key}={expected_expr}"
                )

    env_example = (repo_root / "backend" / ".env.example").read_text(encoding="utf-8")
    assert "SUPABASE_RESUMES_BUCKET=resumes" in env_example
    assert "SUPABASE_AVATARS_BUCKET=avatars" in env_example
    assert "SUPABASE_ORG_LOGOS_BUCKET=organization-logos" in env_example


