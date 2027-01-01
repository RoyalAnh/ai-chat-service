import asyncio
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def finalize_session(session: AsyncSession, *, rollback: bool) -> None:
    """Commit or rollback, then close, even if the request task is cancelled."""

    async def _finalize() -> None:
        try:
            if rollback:
                await session.rollback()
            else:
                await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

    task = asyncio.create_task(_finalize())
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except BaseException:
            await finalize_session(session, rollback=True)
            raise
        else:
            await finalize_session(session, rollback=False)
