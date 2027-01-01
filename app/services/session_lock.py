import asyncio
import logging
import uuid
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from app.repositories.session_lock import (
    open_lock_connection,
    release_advisory_lock,
    try_advisory_lock,
)

logger = logging.getLogger(__name__)

_sqlite_held_sessions: set[uuid.UUID] = set()


class SessionTurnLock(Protocol):
    async def release(self) -> None: ...


class PostgresSessionTurnLock:
    def __init__(
        self,
        connection: AsyncConnection,
        session_id: uuid.UUID,
    ):
        self._connection: AsyncConnection | None = connection
        self._session_id = session_id

    async def release(self) -> None:
        connection = self._connection
        self._connection = None
        if connection is None:
            return

        async def _release() -> None:
            try:
                await release_advisory_lock(connection, self._session_id)
            except Exception:
                logger.exception(
                    "Failed to release advisory lock for session %s",
                    self._session_id,
                )
            finally:
                await connection.close()

        task = asyncio.create_task(_release())
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            await task
            raise


class SqliteSessionTurnLock:
    def __init__(self, session_id: uuid.UUID):
        self._session_id = session_id
        self._released = False

    async def release(self) -> None:
        if self._released:
            return
        self._released = True
        _sqlite_held_sessions.discard(self._session_id)


def reset_sqlite_session_locks() -> None:
    _sqlite_held_sessions.clear()


def _session_engine(db: AsyncSession) -> AsyncEngine:
    bind = db.bind
    if bind is None:
        raise RuntimeError("Database session is not bound to an engine")
    return bind


async def try_acquire_session_turn_lock(
    db: AsyncSession, session_id: uuid.UUID
) -> SessionTurnLock | None:
    engine = _session_engine(db)
    dialect = engine.dialect.name

    if dialect == "sqlite":
        if session_id in _sqlite_held_sessions:
            return None
        _sqlite_held_sessions.add(session_id)
        return SqliteSessionTurnLock(session_id)

    if dialect != "postgresql":
        raise RuntimeError(f"Unsupported database dialect for session lock: {dialect}")

    connection = await open_lock_connection(engine)
    try:
        acquired = await try_advisory_lock(connection, session_id)
    except Exception:
        await connection.close()
        raise

    if not acquired:
        await connection.close()
        return None

    return PostgresSessionTurnLock(connection, session_id)
