"""Async PDF text extraction with optional OCR fallback.

``pypdf`` 是同步库，这里通过 ``asyncio.to_thread`` 将解析卸载到工作线程，
避免在批量处理 PDF 时阻塞事件循环。若原生抽取拿不到文本（扫描件 / 图片型 PDF）
且注入了 ``OCRReader`` 兜底，会自动回退到 OCR 流程。
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError as PypdfError

from app.core.exceptions import PDFReadError
from app.core.logger import logger
from app.services.ocr_reader import OCRReader


class PDFReader:
    """用途：将 PDF 文件解析为纯文本；原生抽取失败时可透明回退到 OCR。"""

    def __init__(
        self,
        max_chars: int | None = None,
        ocr_fallback: OCRReader | None = None,
    ) -> None:
        """用途：构造 PDFReader。

        :param max_chars: 最终返回文本长度上限，超过则截断。
        :param ocr_fallback: 可选的 OCR 读取器；注入后遇到"无文本层"自动兜底。
        """
        self._max_chars = max_chars
        self._ocr = ocr_fallback

    async def extract_text(self, path: str | Path) -> str:
        """用途：对外统一入口——先走 pypdf 原生抽取，失败再尝试 OCR；最终按 max_chars 截断。"""
        p = Path(path)
        if not p.is_file():
            raise PDFReadError(f"PDF not found: {p}")

        text = await self._native_extract(p)

        if not text.strip():
            if self._ocr is None:
                raise PDFReadError(
                    f"PDF contains no extractable text (no OCR configured): {p}"
                )
            logger.info("Native PDF text empty; falling back to OCR for {}", p.name)
            text = await self._ocr.extract_text(p)

        if self._max_chars is not None and len(text) > self._max_chars:
            logger.debug("Truncating text from {} to {} chars", len(text), self._max_chars)
            text = text[: self._max_chars]
        return text

    async def _native_extract(self, p: Path) -> str:
        """用途：调用 pypdf 做原生文本抽取；失败返回空字符串而非抛错，让上层决定是否 OCR。"""
        logger.debug("Reading PDF natively: {}", p)
        try:
            return await asyncio.to_thread(self._read_sync, p)
        except PypdfError as exc:
            logger.warning("pypdf parse failed on {}: {}", p.name, exc)
            return ""
        except Exception as exc:  # 加密 / 损坏 / 编码异常
            logger.warning("Unexpected native read error on {}: {}", p.name, exc)
            return ""

    @staticmethod
    def _read_sync(path: Path) -> str:
        """用途：真正执行同步 PDF 解析；逐页抽取并拼接。

        单页失败不阻断整体；同一错误在单个 PDF 内只记录一次，
        最后再汇总"跳过 N 页"，避免日志被刷屏。
        """
        reader = PdfReader(str(path))
        parts: list[str] = []
        seen_msgs: set[str] = set()
        skipped = 0
        for page in reader.pages:
            try:
                parts.append(page.extract_text() or "")
            except Exception as exc:  # noqa: BLE001 - 单页失败不应影响整本
                skipped += 1
                msg = str(exc)
                if msg not in seen_msgs:
                    seen_msgs.add(msg)
                    logger.warning("Page error in {}: {}", path.name, msg)
        if skipped:
            logger.warning("Skipped {} page(s) in {}", skipped, path.name)
        return "\n".join(parts).strip()
