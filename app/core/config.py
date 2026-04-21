"""Application configuration, loaded from environment / .env via pydantic-settings."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用全局配置。

    用途：集中声明并校验所有可外部化参数（DB、LLM、日志等）。
    解析优先级：进程环境变量 > ``.env`` 文件 > 下方默认值。
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---- Application ----
    app_name: str = Field(default="literature-extractor")
    app_env: Literal["dev", "prod"] = Field(default="dev")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(default="INFO")

    # ---- Database ----
    database_url: str = Field(default="sqlite+aiosqlite:///./literature.db")
    database_echo: bool = Field(default=False)

    # ---- LLM ----
    llm_api_key: SecretStr = Field(...)
    llm_base_url: str = Field(default="https://dashscope.aliyuncs.com/compatible-mode/v1")
    llm_model: str = Field(default="qwen-plus")
    llm_timeout: float = Field(default=60.0, ge=1.0)
    llm_max_retries: int = Field(default=3, ge=0, le=10)
    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)

    # ---- Extraction ----
    extraction_max_chars: int = Field(default=20_000, ge=500)

    # ---- OCR (fallback for scanned / image-only PDFs) ----
    ocr_enabled: bool = Field(default=True)
    ocr_dpi: int = Field(default=200, ge=72, le=600)
    ocr_max_pages: int = Field(default=15, ge=1, le=500)

    @field_validator("database_url")
    @classmethod
    def _require_async_driver(cls, v: str) -> str:
        """用途：校验 DATABASE_URL 必须使用异步驱动，防止误用同步 driver 导致运行时阻塞事件循环。"""
        if "+asyncpg" not in v and "+aiosqlite" not in v and "+aiomysql" not in v:
            raise ValueError(
                "DATABASE_URL must use an async driver "
                "(e.g. postgresql+asyncpg://, sqlite+aiosqlite:///)."
            )
        return v


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """用途：返回进程内单例 ``Settings``。

    利用 ``lru_cache`` 保证 ``.env`` 只解析一次，且所有调用方共享同一对象——
    相当于一个轻量级的依赖注入容器。
    """
    return Settings()  # type: ignore[call-arg]
