"""SQLAlchemy 2.0 async ORM models.

列表字段（``authors``、``keywords``）使用 JSON 存储，
避免依赖 Postgres 专属的 ARRAY 类型，从而在 SQLite（开发）与 Postgres（生产）间无缝切换。
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """用途：ORM 声明式基类，``metadata.create_all`` 会收集所有子类建表。"""


class LiteratureORM(Base):
    """用途：文献记录持久化实体，对应数据库表 ``literatures``。"""

    __tablename__ = "literatures"
    __table_args__ = (
        # 同标题 + 同年份不允许重复入库，作为去重主键。
        UniqueConstraint("title", "publication_year", name="uq_literature_title_year"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    title: Mapped[str] = mapped_column(String(1024), nullable=False, index=True)
    authors: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    publication_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    journal_title: Mapped[Optional[str]] = mapped_column(String(512), nullable=True, index=True)
    keywords: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    abstract: Mapped[str] = mapped_column(Text, nullable=False, default="")

    # Provenance —— 来源 PDF 的绝对路径，便于回溯。
    source_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        """用途：打印/调试时输出简洁的实体摘要，避免一长串字段刷屏。"""
        return (
            f"<LiteratureORM id={self.id} "
            f"title={self.title[:40]!r} year={self.publication_year}>"
        )
