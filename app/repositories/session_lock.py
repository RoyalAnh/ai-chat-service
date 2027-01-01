import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine


def advisory_lock_keys(session_id: uuid.UUID) -> tuple[int, int]:
    """Map a UUID to two signed 32-bit PostgreSQL advisory lock keys."""
    value = session_id.int
    return _to_signed_int32(value >> 96), _to_signed_int32(value >> 64)


def _to_signed_int32(value: int) -> int:
    unsigned = value & 0xFFFFFFFF
    if unsigned >= 0x80000000:
        return unsigned - 0x100000000
    return unsigned


async def try_advisory_lock(
    connection: AsyncConnection, session_id: uuid.UUID
) -> bool:
    key1, key2 = advisory_lock_keys(session_id)
    result = await connection.execute(
        text("SELECT pg_try_advisory_lock(:key1, :key2)"),
        {"key1": key1, "key2": key2},
    )
    return bool(result.scalar())


async def release_advisory_lock(
    connection: AsyncConnection, session_id: uuid.UUID
) -> None:
    key1, key2 = advisory_lock_keys(session_id)
    await connection.execute(
        text("SELECT pg_advisory_unlock(:key1, :key2)"),
        {"key1": key1, "key2": key2},
    )


async def open_lock_connection(engine: AsyncEngine) -> AsyncConnection:
    connection = await engine.connect()
    try:
        await connection.execution_options(isolation_level="AUTOCOMMIT")
    except Exception:
        await connection.close()
        raise
    return connection
