"""Central loguru-based logger used across the application."""
from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from loguru import logger

if TYPE_CHECKING:
    from app.core.config import Settings

__all__ = ["logger", "configure_logging"]

_CONFIGURED = False


def configure_logging(settings: "Settings") -> None:
    """用途：根据配置初始化 loguru 的全局日志 sink。

    - 移除默认 handler，重新注册 stderr 彩色输出；
    - 开发环境开启 backtrace / diagnose，方便定位异常；
    - 通过模块级 ``_CONFIGURED`` 做幂等保护，重复调用（尤其测试里）安全。
    """
    global _CONFIGURED
    if _CONFIGURED:
        return

    logger.remove()
    logger.add(
        sys.stderr,
        level=settings.log_level,
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
            "<level>{message}</level>"
        ),
        backtrace=settings.app_env == "dev",
        diagnose=settings.app_env == "dev",
        enqueue=True,
    )
    _CONFIGURED = True
