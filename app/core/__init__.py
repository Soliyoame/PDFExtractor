"""Core cross-cutting infrastructure: config, logging, exceptions."""
from __future__ import annotations

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    ExtractionError,
    LLMError,
    PDFReadError,
    PersistenceError,
)
from app.core.logger import configure_logging, logger

__all__ = [
    "Settings",
    "get_settings",
    "configure_logging",
    "logger",
    "ExtractionError",
    "LLMError",
    "PDFReadError",
    "PersistenceError",
]
