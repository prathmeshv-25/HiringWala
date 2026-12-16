"""
Authentication and security unit tests.

These tests exercise pure functions (no DB / HTTP) so they import the
functions directly rather than going through the HTTP layer.
"""

import pytest
import uuid
from datetime import timedelta
from fastapi import HTTPException

from app.core.security import (
    create_access_token,
    verify_token_payload,
    hash_password,
    verify_password,
)
from app.services.storage.storage_service import validate_file_signature, PDF_MAGIC, DOCX_MAGIC


@pytest.mark.security
@pytest.mark.unit
def test_password_hashing_and_verification():
    raw_pass = "SecureRecruiter@2026!"
    hashed = hash_password(raw_pass)

    assert hashed != raw_pass
    assert hashed.startswith("$argon2id$")
    assert verify_password(raw_pass, hashed) is True
    assert verify_password("WrongPassword123", hashed) is False

    # Backward compatibility: verify PBKDF2 hash format
    import hashlib, secrets
    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", raw_pass.encode("utf-8"), salt.encode("utf-8"), 100_000)
    pbkdf2_hash = f"pbkdf2:sha256:100000${salt}${key.hex()}"
    assert verify_password(raw_pass, pbkdf2_hash) is True
    assert verify_password("WrongPassword123", pbkdf2_hash) is False


@pytest.mark.security
@pytest.mark.unit
def test_jwt_token_creation_and_payload_verification():
    user_id = uuid.uuid4()
    org_id = uuid.uuid4()
    email = "recruiter@example.com"

    token = create_access_token(
        user_id=user_id,
        role="hr",
        email=email,
        organization_id=org_id,
    )

    payload = verify_token_payload(token)
    assert payload["sub"] == str(user_id)
    assert payload["role"] == "hr"
    assert payload["email"] == email
    assert payload["org_id"] == str(org_id)


@pytest.mark.security
@pytest.mark.unit
def test_jwt_token_signature_tampering_rejected():
    user_id = uuid.uuid4()
    token = create_access_token(user_id=user_id, role="candidate", email="candidate@example.com")

    # Tamper with signature
    parts = token.split(".")
    tampered_sig = parts[2][:-4] + "AAAA"
    tampered_token = f"{parts[0]}.{parts[1]}.{tampered_sig}"

    with pytest.raises(HTTPException) as exc:
        verify_token_payload(tampered_token)
    assert exc.value.status_code == 401
    assert "signature" in exc.value.detail.lower()


@pytest.mark.security
@pytest.mark.unit
def test_jwt_token_expiration_rejected():
    user_id = uuid.uuid4()
    expired_token = create_access_token(
        user_id=user_id,
        role="candidate",
        email="candidate@example.com",
        expires_delta=timedelta(seconds=-10),  # expired 10s ago
    )

    with pytest.raises(HTTPException) as exc:
        verify_token_payload(expired_token)
    assert exc.value.status_code == 401
    assert "expired" in exc.value.detail.lower()


@pytest.mark.security
@pytest.mark.unit
def test_file_signature_validation():
    # Valid PDF magic bytes
    pdf_bytes = b"%PDF-1.4\n%some content..."
    assert validate_file_signature(pdf_bytes, "resume.pdf") == "pdf"

    # Valid DOCX magic bytes
    docx_bytes = b"PK\x03\x04\x14\x00\x06\x00..."
    assert validate_file_signature(docx_bytes, "cv.docx") == "docx"

    # Spoofed executable or script disguised as PDF
    malicious_bytes = b"MZ\x90\x00\x03\x00\x00\x00"
    with pytest.raises(HTTPException) as exc:
        validate_file_signature(malicious_bytes, "malicious.pdf")
    assert exc.value.status_code == 400


@pytest.mark.security
@pytest.mark.unit
def test_different_passwords_produce_different_hashes():
    """Each password hash should be unique due to random salt."""
    password = "SamePassword@999"
    hash1 = hash_password(password)
    hash2 = hash_password(password)
    # Hashes differ because of random salt
    assert hash1 != hash2
    # Both verify correctly
    assert verify_password(password, hash1) is True
    assert verify_password(password, hash2) is True


@pytest.mark.security
@pytest.mark.unit
def test_jwt_missing_subject_claim_rejected():
    """A token without a 'sub' claim should be rejected."""
    import base64
    import hmac
    import hashlib
    import json
    import time
    from app.core.config import get_settings

    settings = get_settings()
    now = int(time.time())

    def b64enc(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).decode().rstrip("=")

    header = b64enc(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload_dict = {"role": "candidate", "email": "x@y.com", "iat": now, "exp": now + 3600}
    payload = b64enc(json.dumps(payload_dict).encode())
    signing_input = f"{header}.{payload}".encode()
    sig = b64enc(hmac.new(settings.secret_key.encode(), signing_input, hashlib.sha256).digest())
    token = f"{header}.{payload}.{sig}"

    with pytest.raises(HTTPException) as exc:
        verify_token_payload(token)
    assert exc.value.status_code == 401
    assert "subject" in exc.value.detail.lower()
