"""
Pytest configuration and shared fixtures for HiringWala backend tests.

Key design decisions:
- Each test session uses an isolated in-memory SQLite database so tests never
  touch the production/development `hiringwala.db` file.
- A single `db` fixture is function-scoped (default), meaning each test gets a
  fresh, transaction-rolled-back session.  This prevents state leakage between
  tests while keeping the schema creation cost at session level only.
- The `client` fixture re-binds the FastAPI dependency overrides to the test DB
  so every HTTP request goes through the same isolated session.
"""

import logging
import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, Session

from app.main import app
from app.core.database import Base, get_db
from app.core.redis import redis_manager
import fnmatch
import time


class MockRedisClient:
    """In-memory Redis test double implementing basic redis.asyncio commands."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}
        self._expires: dict[str, float] = {}

    async def get(self, key: str):
        if key in self._expires and time.time() > self._expires[key]:
            self._store.pop(key, None)
            self._expires.pop(key, None)
            return None
        return self._store.get(key)

    async def getdel(self, key: str):
        now = time.time()
        if key in self._expires and now > self._expires[key]:
            self._store.pop(key, None)
            self._expires.pop(key, None)
            return None
        self._expires.pop(key, None)
        return self._store.pop(key, None)

    async def eval(self, script: str, numkeys: int, *keys_and_args):
        if numkeys >= 1:
            key = keys_and_args[0]
            return await self.getdel(key)
        return None

    async def set(self, key: str, value: str, ex: int | None = None):
        self._store[key] = value
        if ex is not None:
            self._expires[key] = time.time() + ex
        elif key in self._expires:
            del self._expires[key]
        return True

    async def delete(self, *keys: str):
        count = 0
        for k in keys:
            if k in self._store:
                del self._store[k]
                count += 1
            if k in self._expires:
                del self._expires[k]
        return count

    async def scan_iter(self, match: str = "*", count: int = 100):
        now = time.time()
        expired = [k for k, exp in self._expires.items() if now > exp]
        for k in expired:
            self._store.pop(k, None)
            self._expires.pop(k, None)

        for key in list(self._store.keys()):
            if fnmatch.fnmatch(key, match):
                yield key

    async def exists(self, *keys: str) -> int:
        now = time.time()
        count = 0
        for k in keys:
            if k in self._expires and now > self._expires[k]:
                self._store.pop(k, None)
                self._expires.pop(k, None)
                continue
            if k in self._store:
                count += 1
        return count

    async def incr(self, key: str) -> int:
        val = int(self._store.get(key, 0)) + 1
        self._store[key] = str(val)
        return val

    async def expire(self, key: str, seconds: int) -> bool:
        if key in self._store:
            self._expires[key] = time.time() + seconds
            return True
        return False

    async def ttl(self, key: str) -> int:
        now = time.time()
        if key not in self._store:
            return -2
        if key in self._expires:
            rem = int(self._expires[key] - now)
            return rem if rem > 0 else -2
        return -1

    async def ping(self):
        return True

    async def aclose(self):
        self._store.clear()
        self._expires.clear()


@pytest.fixture(autouse=True)
def _isolate_global_test_state():
    """Restores global logging, environment variables, and FastAPI dependency overrides after each test."""
    env_snapshot = os.environ.copy()
    root_logger = logging.getLogger()
    root_state = (
        root_logger.level,
        list(root_logger.handlers),
        list(root_logger.filters),
    )
    logger_states: dict[str, tuple[bool, int, bool, list[logging.Handler], list[logging.Filter]]] = {}
    for name, obj in list(logging.Logger.manager.loggerDict.items()):
        if isinstance(obj, logging.Logger):
            logger_states[name] = (
                obj.disabled,
                obj.level,
                obj.propagate,
                list(obj.handlers),
                list(obj.filters),
            )

    yield

    app.dependency_overrides.clear()

    # Restore logging state modified by libraries such as alembic.env.fileConfig()
    root_logger.setLevel(root_state[0])
    root_logger.handlers[:] = root_state[1]
    root_logger.filters[:] = root_state[2]
    for name, obj in list(logging.Logger.manager.loggerDict.items()):
        if isinstance(obj, logging.Logger):
            if name in logger_states:
                disabled, level, propagate, handlers, filters = logger_states[name]
                obj.disabled = disabled
                obj.setLevel(level)
                obj.propagate = propagate
                obj.handlers[:] = handlers
                obj.filters[:] = filters
            else:
                obj.disabled = False

    # Restore environment keys mutated outside monkeypatch
    for key in list(os.environ.keys()):
        if key not in env_snapshot:
            del os.environ[key]
    for key, val in env_snapshot.items():
        if os.environ.get(key) != val:
            os.environ[key] = val


@pytest.fixture(autouse=True)
def mock_redis():
    """Provides an isolated in-memory MockRedisClient for each test."""
    from app.core.rate_limit import reset_rate_limits
    reset_rate_limits()
    client = MockRedisClient()
    redis_manager.set_client(client)
    yield client
    redis_manager.set_client(None)
    reset_rate_limits()

# ── In-memory SQLite for tests — never touches the real hiringwala.db ─────────
TEST_DATABASE_URL = "sqlite://"  # pure in-memory, per connection

_engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    # Use StaticPool so every call to connect() shares the same in-memory DB
    poolclass=None,  # let SQLAlchemy pick the default; override in conftest
)

# We use a shared StaticPool so all sessions in a test share the same in-memory DB
from sqlalchemy.pool import StaticPool

_engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)


@event.listens_for(_engine, "connect")
def _do_connect(dbapi_connection, connection_record):
    # Disable pysqlite implicit BEGIN/COMMIT so SAVEPOINT and outer ROLLBACK nest properly.
    dbapi_connection.isolation_level = None


@event.listens_for(_engine, "begin")
def _do_begin(conn):
    conn.exec_driver_sql("BEGIN")

_TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_engine)


@pytest.fixture(scope="session", autouse=True)
def create_test_tables():
    """Create all ORM tables once per test session in the in-memory DB."""
    Base.metadata.create_all(bind=_engine)
    yield
    Base.metadata.drop_all(bind=_engine)


@pytest.fixture()
def db() -> Session:
    """Function-scoped database session.

    Uses SQLAlchemy `join_transaction_mode='create_savepoint'` inside a single outer
    connection transaction so every `db.commit()` / `db.rollback()` stays within an
    isolated SAVEPOINT and never leaks state across tests.
    """
    connection = _engine.connect()
    transaction = connection.begin()
    session = _TestingSessionLocal(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    yield session

    session.close()
    if transaction.is_active:
        transaction.rollback()
    connection.close()


@pytest.fixture()
def client(db: Session) -> TestClient:
    """HTTP test client wired to the isolated test database session."""

    def override_get_db():
        try:
            yield db
        finally:
            pass  # session lifecycle managed by the `db` fixture

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as c:
        yield c
    app.dependency_overrides.clear()


def onboard_candidate(client: TestClient, cand_token: str, phone: str = "+919876543210"):
    """Completes mandatory candidate onboarding: uploads a valid resume and completes required profile fields."""
    import io
    headers = {"Authorization": f"Bearer {cand_token}"}
    fake_pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\nstartxref\n0\n%%EOF\nSkills: Python, React, FastAPI.\nEducation: Computer Science\nSummary: Software developer."
    client.post(
        "/api/resumes/upload",
        headers=headers,
        files={"file": ("candidate_resume.pdf", io.BytesIO(fake_pdf), "application/pdf")},
    )
    client.put(
        "/api/candidate/profile",
        headers=headers,
        json={
            "phone": phone,
            "summary": "Experienced software engineer with a track record of building robust backend microservices.",
            "college": "Engineering Institute",
            "degree": "B.Tech in Computer Science",
            "skills": ["Python", "FastAPI", "React"],
        },
    )
