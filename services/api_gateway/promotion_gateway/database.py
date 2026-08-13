from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from promotion_gateway.config import get_settings

_settings = get_settings()
_async_database_url = _settings.database_url.get_secret_value().replace(
    "postgresql+psycopg://",
    "postgresql+asyncpg://",
    1,
)
engine = create_async_engine(
    _async_database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=5,
    pool_recycle=1_800,
)
SessionFactory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionFactory() as session:
        yield session
