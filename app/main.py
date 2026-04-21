"""Application entry point.

Usage::

    python -m app.main <path>

``<path>`` 可以是单个 PDF 文件，也可以是一个目录（将递归遍历 ``*.pdf``）。
未传参时默认使用 ``./dataset``。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.logger import configure_logging, logger
from app.database import dispose_db, get_session, init_db
from app.services.literature_service import LiteratureService
from app.services.llm_service import LLMService
from app.services.ocr_reader import OCRReader
from app.services.pdf_reader import PDFReader


# --------------------------------------------------------------------------- #
# Helpers                                                                     #
# --------------------------------------------------------------------------- #


def _collect_pdfs(target: Path) -> list[Path]:
    """用途：把用户传入的路径归一化成 PDF 文件列表。

    - 文件 → 返回单元素列表（若扩展名非 .pdf 则返回空）；
    - 目录 → 递归搜集所有 ``*.pdf``，按路径排序保证可复现；
    - 不存在 → 抛 FileNotFoundError，便于上层给出清晰报错。
    """
    if target.is_file():
        return [target] if target.suffix.lower() == ".pdf" else []
    if target.is_dir():
        return sorted(target.rglob("*.pdf"))
    raise FileNotFoundError(f"Path does not exist: {target}")


def _build_service(settings: Settings) -> tuple[LiteratureService, LLMService]:
    """用途：按依赖注入方式组装服务图，并把 LLMService 单独返回便于外部关闭其连接池。"""
    ocr_reader: OCRReader | None = None
    if settings.ocr_enabled:
        ocr_reader = OCRReader(dpi=settings.ocr_dpi, max_pages=settings.ocr_max_pages)
    pdf_reader = PDFReader(
        max_chars=settings.extraction_max_chars,
        ocr_fallback=ocr_reader,
    )
    llm = LLMService(settings=settings)
    service = LiteratureService(pdf_reader=pdf_reader, llm_service=llm)
    return service, llm


# --------------------------------------------------------------------------- #
# Async entry                                                                 #
# --------------------------------------------------------------------------- #


async def run(target_path: Path) -> int:
    """用途：异步主流程——初始化日志/DB、批量处理 PDF、聚合统计并返回退出码。

    退出码约定：0 = 全部成功；1 = 至少 1 篇失败（失败原因已记录日志）。
    """
    settings = get_settings()
    configure_logging(settings)

    pdfs = _collect_pdfs(target_path)
    if not pdfs:
        logger.warning("No PDF files found under {}", target_path)
        return 0
    logger.info("Discovered {} PDF file(s) under {}", len(pdfs), target_path)

    await init_db()
    service, llm = _build_service(settings)

    failures = 0
    try:
        for pdf in pdfs:
            try:
                # 每篇 PDF 使用独立事务，单篇失败不影响其他记录入库
                async with get_session() as session:
                    await service.process_pdf(pdf, session)
            except AppError as exc:
                failures += 1
                logger.error("✖ {}: {}", pdf.name, exc)
            except Exception as exc:  # noqa: BLE001 —— 兜底保证主循环不中断
                failures += 1
                logger.exception("✖ Unexpected error processing {}: {}", pdf.name, exc)
    finally:
        await llm.aclose()
        await dispose_db()

    total = len(pdfs)
    logger.info("Finished: {}/{} succeeded, {} failed", total - failures, total, failures)
    return 1 if failures else 0


# --------------------------------------------------------------------------- #
# Sync CLI wrapper                                                            #
# --------------------------------------------------------------------------- #


def cli() -> None:
    """用途：同步 CLI 包装器——解析命令行参数，用 ``asyncio.run`` 启动 ``run``，并翻译退出码。

    已在 pyproject.toml 注册为控制台脚本 ``literature-extract``。
    """
    if len(sys.argv) > 2:
        print("Usage: python -m app.main [<pdf-or-dir>]", file=sys.stderr)
        sys.exit(2)

    target = Path(sys.argv[1]) if len(sys.argv) == 2 else Path("./dataset")
    try:
        exit_code = asyncio.run(run(target.resolve()))
    except KeyboardInterrupt:
        logger.warning("Interrupted by user")
        exit_code = 130
    sys.exit(exit_code)


if __name__ == "__main__":
    cli()
