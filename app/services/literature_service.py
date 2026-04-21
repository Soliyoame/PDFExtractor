"""High-level orchestration: PDF → LLM extraction → database persistence."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import PersistenceError
from app.core.logger import logger
from app.models.orm import LiteratureORM
from app.models.schemas import (
    LiteratureCreateSchema,
    LiteratureExtractionSchema,
    LiteratureReadSchema,
)
from app.services.llm_service import LLMService
from app.services.pdf_reader import PDFReader


class LiteratureService:
    """用途：业务编排器——串联 PDFReader、LLMService 与数据库层，完成单篇文献的 E2E 处理。

    服务内部只依赖协作者（构造注入），自身无状态，可在一次运行中处理多个 PDF。
    """

    def __init__(self, pdf_reader: PDFReader, llm_service: LLMService) -> None:
        """用途：保存注入的依赖对象，构成可测试的协作图。"""
        self._pdf_reader = pdf_reader
        self._llm_service = llm_service

    # ------------------------------------------------------------------ #
    # Public API                                                          #
    # ------------------------------------------------------------------ #

    async def process_pdf(self, pdf_path: str | Path, session: AsyncSession) -> LiteratureReadSchema:
        """用途：执行单个 PDF 的完整处理流水线。

        步骤：
        1. 读取 PDF 并按上限截断；
        2. 调用 LLM 产出 ``LiteratureExtractionSchema``；
        3. 补全溯源字段后，通过传入的 ``session`` 幂等写库；
        4. 返回持久化后的视图（含 id/时间戳）。
        """
        path = Path(pdf_path).resolve()
        logger.info("▶ Processing {}", path.name)

        text = await self._pdf_reader.extract_text(path)
        extraction: LiteratureExtractionSchema = await self._llm_service.extract_metadata(text)

        # LLM 可能把 title 留空（尤其对无规范标题的指南/共识类 PDF）；
        # 用文件名（不含扩展名）兜底，保证 Create 契约不违反。
        title = extraction.title or path.stem
        if not extraction.title:
            logger.warning("LLM returned empty title; falling back to filename stem «{}»", title)

        payload = LiteratureCreateSchema(
            **{**extraction.model_dump(), "title": title},
            source_path=str(path),
        )
        record = await self._persist(payload, session)
        logger.success("✔ Saved #{} «{}»", record.id, record.title[:80])
        return record

    # ------------------------------------------------------------------ #
    # Persistence                                                         #
    # ------------------------------------------------------------------ #

    async def _persist(
        self,
        data: LiteratureCreateSchema,
        session: AsyncSession,
    ) -> LiteratureReadSchema:
        """用途：以 (title, publication_year) 为自然键做 upsert，失败统一抛 PersistenceError。"""
        try:
            existing = await self._find_existing(data, session)
            if existing is not None:
                self._apply_updates(existing, data)
                logger.debug("Updating existing record id={}", existing.id)
            else:
                existing = LiteratureORM(**data.model_dump())
                session.add(existing)
                logger.debug("Inserting new record «{}»", data.title[:80])

            await session.flush()          # 取得 PK 与默认时间戳，但不提交事务
            await session.refresh(existing)
            return LiteratureReadSchema.model_validate(existing)

        except IntegrityError as exc:
            await session.rollback()
            raise PersistenceError(f"Integrity error while saving literature: {exc}") from exc
        except SQLAlchemyError as exc:
            await session.rollback()
            raise PersistenceError(f"Database error while saving literature: {exc}") from exc

    @staticmethod
    async def _find_existing(
        data: LiteratureCreateSchema,
        session: AsyncSession,
    ) -> LiteratureORM | None:
        """用途：按自然键查询已存在的记录，用于决定写入策略（insert vs update）。"""
        stmt = select(LiteratureORM).where(
            LiteratureORM.title == data.title,
            LiteratureORM.publication_year == data.publication_year,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    def _apply_updates(target: LiteratureORM, data: LiteratureCreateSchema) -> None:
        """用途：把 DTO 的字段逐一拷贝到现有 ORM 实例，实现"命中即更新"。"""
        for field, value in data.model_dump().items():
            setattr(target, field, value)
