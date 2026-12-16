import hashlib
import secrets
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import hash_password, verify_password
from app.db.models.user import User
from scripts.create_admin import create_admin_user


@pytest.mark.security
def test_strict_password_verification_rejects_weak_variants_and_whitespace():
    """Password verification must never accept shorthand variants or strip passwords."""
    strong_pass = "Password@123"

    argon2_hash = hash_password(strong_pass)
    assert verify_password(strong_pass, argon2_hash) is True
    assert verify_password("password", argon2_hash) is False
    assert verify_password("Password", argon2_hash) is False
    assert verify_password("password@123", argon2_hash) is False
    assert verify_password(" Password@123 ", argon2_hash) is False

    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", strong_pass.encode("utf-8"), salt.encode("utf-8"), 100_000)
    pbkdf2_hash = f"pbkdf2:sha256:100000${salt}${key.hex()}"
    assert verify_password(strong_pass, pbkdf2_hash) is True
    assert verify_password("password", pbkdf2_hash) is False
    assert verify_password("Password123", pbkdf2_hash) is False
    assert verify_password(" Password@123", pbkdf2_hash) is False


@pytest.mark.security
def test_email_normalization_consistent_across_register_and_login(client: TestClient, db: Session):
    """Mixed-case and padded emails normalize consistently during register and login."""
    reg_res = client.post(
        "/api/auth/register",
        json={
            "name": "Mixed Case Candidate",
            "email": "  Mixed.Candidate@Example.COM  ",
            "password": "StrongPass@2026!",
            "role": "candidate",
        },
    )
    assert reg_res.status_code == 201
    assert reg_res.json()["user"]["email"] == "mixed.candidate@example.com"

    # Login with uppercase + spaces succeeds
    login_res = client.post(
        "/api/auth/login",
        json={
            "email": " MIXED.CANDIDATE@example.com ",
            "password": "StrongPass@2026!",
        },
    )
    assert login_res.status_code == 200
    token = login_res.json()["token"]
    assert login_res.json()["user"]["role"] == "candidate"

    # Protected endpoint access succeeds with issued JWT
    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["user"]["email"] == "mixed.candidate@example.com"

    # Incorrect password and unknown email are rejected cleanly
    bad_pw = client.post(
        "/api/auth/login",
        json={"email": "mixed.candidate@example.com", "password": "WrongPassword@1"},
    )
    assert bad_pw.status_code == 401
    assert bad_pw.json()["detail"] == "Invalid email or password."

    unknown = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "StrongPass@2026!"},
    )
    assert unknown.status_code == 401
    assert unknown.json()["detail"] == "Invalid email or password."


@pytest.mark.security
def test_login_case_insensitive_lookup_for_legacy_mixed_case_row(client: TestClient, db: Session):
    """Login finds existing rows even if a database record was stored with mixed casing."""
    user = User(
        id=uuid.uuid4(),
        email="Legacy.Mixed@Example.COM",
        full_name="Legacy Mixed HR",
        role="hr",
        password_hash=hash_password("Recruiter@2026!"),
        is_active=True,
        is_verified=True,
    )
    db.add(user)
    db.commit()

    res = client.post(
        "/api/auth/login",
        json={"email": "legacy.mixed@example.com", "password": "Recruiter@2026!"},
    )
    assert res.status_code == 200
    assert res.json()["user"]["role"] == "hr"


@pytest.mark.security
def test_secure_admin_creation_and_login_flow(client: TestClient, db: Session):
    """Admin creation utility creates Argon2id admin user, refuses overwrites, and supports login + JWT."""
    admin = create_admin_user(
        email="Platform.Admin@HiringWala.local",
        password="AdminStrong@2026!",
        full_name="System Admin",
        db=db,
    )
    assert admin.email == "platform.admin@hiringwala.local"
    assert admin.role == "admin"
    assert admin.password_hash.startswith("$argon2id$")

    # Refuses overwriting existing user
    with pytest.raises(ValueError, match="already exists"):
        create_admin_user(
            email="platform.admin@hiringwala.local",
            password="AnotherStrong@2026!",
            db=db,
        )

    # Refuses weak passwords
    with pytest.raises(ValueError, match="at least 8 characters"):
        create_admin_user(
            email="weak.admin@hiringwala.local",
            password="password",
            db=db,
        )

    # Admin login & protected endpoint check
    res = client.post(
        "/api/auth/login",
        json={"email": "platform.admin@hiringwala.local", "password": "AdminStrong@2026!"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["user"]["role"] == "admin"

    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {data['token']}"})
    assert me_res.status_code == 200
    assert me_res.json()["user"]["role"] == "admin"


@pytest.mark.security
def test_production_settings_reject_sqlite_fallback(monkeypatch):
    """Production configuration must forbid SQLite fallback across all entrypoints."""
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ValueError, match="SQLite fallback is prohibited in production"):
        Settings(
            app_env="production",
            secret_key="a" * 40,
            database_url="sqlite:///./hiringwala.db",
        )
