"""Async database engine, sessionmaker and session-scoped dependency.

将所有与 SQLAlchemy 的交互集中到此文件，上层模块无需直接 ``import sqlalchemy``，
便于后续替换 ORM 或 migration 框架。
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings
from app.core.logger import logger
from app.models.orm import Base


@lru_cache(maxsize=1)
def get_engine() -> AsyncEngine:
    """用途：惰性创建并缓存进程级唯一的异步引擎（AsyncEngine），供 sessionmaker 复用。"""
    settings: Settings = get_settings()
    logger.debug("Creating async engine for {}", settings.database_url)
    return create_async_engine(
        settings.database_url,
        echo=settings.database_echo,
        pool_pre_ping=True,
        future=True,
    )


@lru_cache(maxsize=1)
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """用途：返回绑定到全局引擎的 async_sessionmaker，用于按需创建 AsyncSession。"""
    return async_sessionmaker(
        bind=get_engine(),
        expire_on_commit=False,
        autoflush=False,
    )


@asynccontextmanager
async def get_session() -> AsyncIterator[AsyncSession]:
    """用途：作为依赖项（DI）产出一个事务性 AsyncSession。

    语义：
    - 正常退出 → commit；
    - 抛出异常 → rollback 并向上冒泡；
    - 无论成败 → 最终 close。

    使用示例::

        async with get_session() as session:
            await service.process_pdf(pdf, session)
    """
    session_factory = get_sessionmaker()
    session = session_factory()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


async def init_db() -> None:
    """用途：依据 ORM 声明创建全部表，等价于 ``CREATE TABLE IF NOT EXISTS``。

    用于开发/首次启动自动建表；生产环境应替换为 Alembic 迁移。
    """
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database schema ensured at {}", get_settings().database_url)


async def dispose_db() -> None:
    """用途：应用关闭时释放连接池并清空 lru_cache，供下一次冷启动重建。"""
    engine = get_engine()
    await engine.dispose()
    # 清除缓存，避免下次误用已关闭的引擎；在测试中也很关键。
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()
    logger.info("Database engine disposed")
