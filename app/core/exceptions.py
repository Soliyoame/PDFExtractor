"""Typed domain exceptions.

项目内所有自抛异常都继承自 :class:`AppError`，
便于入口处用一个 ``except AppError`` 捕获业务错误，
而不误吞系统级异常（KeyboardInterrupt / MemoryError 等）。
"""
from __future__ import annotations


class AppError(Exception):
    """用途：所有应用级异常的根基类，入口层据此做统一兜底处理。"""


class PDFReadError(AppError):
    """用途：PDF 文件不存在、加密或无法解码时抛出。"""


class LLMError(AppError):
    """用途：调用大模型 API 失败（网络、鉴权、超时）或返回为空时抛出。"""


class ExtractionError(AppError):
    """用途：LLM 返回内容无法解析为 JSON 或不符合 Pydantic 契约时抛出。"""


class PersistenceError(AppError):
    """用途：数据库写入失败（约束冲突、连接错误等）时抛出。"""
