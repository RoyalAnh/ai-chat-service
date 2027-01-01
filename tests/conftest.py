import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

TEST_JWT_SECRET = "test-jwt-secret-must-be-at-least-32-chars"
os.environ["JWT_SECRET"] = TEST_JWT_SECRET

from app.config import settings
from app.database import Base, finalize_session, get_db
from app.main import app
from app.services.session_lock import reset_sqlite_session_locks

TEST_DB_URL = "sqlite+aiosqlite:///./test.db"
TEST_JWT_ALGORITHM = "HS256"


def create_test_token(
    sub: str,
    *,
    secret: str | None = None,
    expires_delta: timedelta | None = None,
    algorithm: str = TEST_JWT_ALGORITHM,
    extra_claims: dict | None = None,
    omit_claims: tuple[str, ...] = (),
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "iat": now,
        "exp": now + (expires_delta or timedelta(hours=1)),
    }
    if extra_claims:
        payload.update(extra_claims)
    for claim in omit_claims:
        payload.pop(claim, None)
    return jwt.encode(payload, secret or settings.JWT_SECRET, algorithm=algorithm)


def auth_header(sub: str, **token_kwargs) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_test_token(sub, **token_kwargs)}"}


def _configure_sqlite(engine) -> None:
    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


@pytest_asyncio.fixture(scope="function")
async def test_engine():
    reset_sqlite_session_locks()
    engine = create_async_engine(TEST_DB_URL, echo=False)
    _configure_sqlite(engine)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()
    reset_sqlite_session_locks()


@pytest_asyncio.fixture(scope="function")
async def db_session(test_engine):
    TestSessionLocal = async_sessionmaker(
        test_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with TestSessionLocal() as session:
        yield session


def _override_get_db(test_engine):
    TestSessionLocal = async_sessionmaker(
        test_engine, class_=AsyncSession, expire_on_commit=False
    )

    async def override_get_db():
        async with TestSessionLocal() as session:
            try:
                yield session
            except BaseException:
                await finalize_session(session, rollback=True)
                raise
            else:
                await finalize_session(session, rollback=False)

    return override_get_db


@pytest_asyncio.fixture(scope="function")
async def client(test_engine, sample_user_id):
    app.dependency_overrides[get_db] = _override_get_db(test_engine)
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers=auth_header(sample_user_id),
    ) as ac:
        yield ac
    app.dependency_overrides.clear()
    reset_sqlite_session_locks()


@pytest_asyncio.fixture(scope="function")
async def anon_client(test_engine):
    app.dependency_overrides[get_db] = _override_get_db(test_engine)
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac
    app.dependency_overrides.clear()
    reset_sqlite_session_locks()


@pytest.fixture
def sample_session_id():
    return uuid.uuid4()


@pytest.fixture
def sample_user_id():
    return "test-user-123"


@pytest.fixture
def other_user_id():
    return "other-user-999"


@pytest.fixture
def auth_headers(sample_user_id):
    return auth_header(sample_user_id)


@pytest.fixture
def other_auth_headers(other_user_id):
    return auth_header(other_user_id)
