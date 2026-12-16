"""Secure Administrator Account Creation CLI for HiringWala.

Creates a platform administrator (`role='admin'`) in the configured database
without hardcoding default passwords or overwriting existing accounts.

Usage:
    python backend/scripts/create_admin.py --email admin@yourdomain.com --name "Platform Admin"
    # Or via environment variables (useful for non-interactive provisioning):
    # ADMIN_EMAIL=admin@yourdomain.com ADMIN_PASSWORD=... python backend/scripts/create_admin.py
"""

import argparse
import getpass
import os
import re
import sys
from pathlib import Path

from sqlalchemy import func

backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.db.models.user import User

_PASSWORD_RE = re.compile(r"^(?=.*[A-Z])(?=.*\d)(?=.*[!@#$%^&*()_+\-=\[\]{}|;:,.<>?]).{8,}$")


def validate_email(email: str) -> str:
    normalized = email.strip().lower()
    if "@" not in normalized or "." not in normalized.split("@")[-1]:
        raise ValueError(f"Invalid email address: {email!r}")
    return normalized


def validate_password(password: str) -> str:
    if not password or not _PASSWORD_RE.match(password):
        raise ValueError(
            "Password must be at least 8 characters and include at least "
            "one uppercase letter, one digit, and one special character."
        )
    return password


def create_admin_user(email: str, password: str, full_name: str = "Platform Administrator", db=None) -> User:
    """Create a platform admin user securely without overwriting existing records."""
    normalized_email = validate_email(email)
    validate_password(password)
    cleaned_name = full_name.strip()
    if len(cleaned_name) < 2:
        raise ValueError("Full name must be at least 2 characters.")

    owns_session = db is None
    session = db if db is not None else SessionLocal()
    try:
        existing = session.query(User).filter(func.lower(User.email) == normalized_email).first()
        if existing:
            raise ValueError(
                f"Account '{normalized_email}' already exists (role={existing.role}). "
                "Refusing to overwrite an existing user record."
            )

        admin_user = User(
            email=normalized_email,
            full_name=cleaned_name,
            role="admin",
            password_hash=hash_password(password),
            is_active=True,
            is_verified=True,
        )
        session.add(admin_user)
        if owns_session:
            session.commit()
        else:
            session.flush()
        session.refresh(admin_user)
        return admin_user
    except Exception:
        if owns_session:
            session.rollback()
        raise
    finally:
        if owns_session:
            session.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a HiringWala platform administrator account.")
    parser.add_argument("--email", default=os.environ.get("ADMIN_EMAIL", ""), help="Administrator email address")
    parser.add_argument("--name", default=os.environ.get("ADMIN_NAME", "Platform Administrator"), help="Administrator full name")
    args = parser.parse_args()

    email = args.email.strip()
    if not email:
        email = input("Admin email: ").strip()

    password = os.environ.get("ADMIN_PASSWORD", "")
    if not password:
        password = getpass.getpass("Admin password (min 8 chars, upper, digit, special): ")
        confirm = getpass.getpass("Confirm admin password: ")
        if password != confirm:
            print("Error: Passwords do not match.", file=sys.stderr)
            return 1

    try:
        user = create_admin_user(email=email, password=password, full_name=args.name)
        print(f"Created admin user: {user.email} (id={user.id}, role={user.role})")
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
