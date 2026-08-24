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
    pool_size=_settings.database_pool_size,
    max_overflow=_settings.database_max_overflow,
    pool_timeout=_settings.database_pool_timeout_seconds,
    pool_recycle=1_800,
    connect_args={"command_timeout": _settings.database_command_timeout_seconds},
)
SessionFactory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionFactory() as session:
        yield session
