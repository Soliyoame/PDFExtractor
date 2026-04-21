"""OCR fallback reader for scanned / image-only PDFs.

流水线：PyMuPDF 把 PDF 每页渲染为 RGB 图像（numpy 数组） → 交给
RapidOCR (ONNX Runtime) 识别 → 逐页拼接成文本。全流程 Python-only，
无需额外系统二进制（Tesseract、Poppler 等）。
"""
from __future__ import annotations

import asyncio
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import fitz  # PyMuPDF
import numpy as np

from app.core.exceptions import PDFReadError
from app.core.logger import logger

if TYPE_CHECKING:
    from rapidocr_onnxruntime import RapidOCR


@lru_cache(maxsize=1)
def _get_engine() -> "RapidOCR":
    """用途：进程内单例化 RapidOCR 引擎；首次调用会加载 ONNX 模型。"""
    from rapidocr_onnxruntime import RapidOCR  # 延迟 import，避免测试时强制加载

    logger.info("Initializing RapidOCR engine (first call downloads/loads ONNX models)")
    return RapidOCR()


class OCRReader:
    """用途：对无文本层的 PDF 做图像识别，返回拼接后的纯文本。"""

    def __init__(self, dpi: int = 200, max_pages: int = 15) -> None:
        """用途：初始化 OCR 读取器。

        :param dpi: PDF 页面渲染分辨率，越高越准但越慢；200 通常足够。
        :param max_pages: 每个 PDF 最多 OCR 的页数，防止长扫描书拖垮整批任务。
        """
        self._dpi = dpi
        self._max_pages = max_pages

    async def extract_text(self, path: str | Path) -> str:
        """用途：对 ``path`` 指向的 PDF 执行 OCR，返回合并后的全文。

        与 :class:`PDFReader` 同构：便于在上层无分支替换。

        :raises PDFReadError: 文件缺失 / 渲染失败 / OCR 结果全空。
        """
        p = Path(path)
        if not p.is_file():
            raise PDFReadError(f"PDF not found: {p}")

        logger.info("OCR fallback activated for {}", p.name)
        try:
            text = await asyncio.to_thread(self._ocr_sync, p)
        except Exception as exc:  # noqa: BLE001 - 渲染 / OCR 引擎错误均算读取失败
            raise PDFReadError(f"OCR failed on {p}: {exc}") from exc

        if not text.strip():
            raise PDFReadError(f"OCR produced no text for {p}")
        return text

    def _ocr_sync(self, path: Path) -> str:
        """用途：同步实现——逐页渲染并 OCR，拼接页间文本。"""
        engine = _get_engine()
        parts: list[str] = []
        with fitz.open(str(path)) as doc:
            total = min(len(doc), self._max_pages)
            if len(doc) > self._max_pages:
                logger.warning(
                    "PDF {} has {} pages; OCR only first {}",
                    path.name,
                    len(doc),
                    self._max_pages,
                )
            for idx in range(total):
                page_text = self._ocr_page(engine, doc[idx], idx + 1, path.name)
                if page_text:
                    parts.append(page_text)
        return "\n".join(parts).strip()

    def _ocr_page(
        self,
        engine: "RapidOCR",
        page: "fitz.Page",
        page_no: int,
        pdf_name: str,
    ) -> str:
        """用途：渲染单页为 numpy 图像并执行 OCR，返回该页识别文本。"""
        try:
            pix = page.get_pixmap(dpi=self._dpi, alpha=False)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, pix.n)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Render failed on {} p.{}: {}", pdf_name, page_no, exc)
            return ""

        result, _elapsed = engine(img)
        if not result:
            return ""
        # RapidOCR 结果形如 [[box, text, score], ...]；只取 text。
        return "\n".join(item[1] for item in result if item and len(item) >= 2)
