"""Pydantic schemas that form the contract between layers.

- ``LiteratureExtractionSchema``：LLM 的输出契约（wire format）。
- ``LiteratureCreateSchema``：服务层交给仓储层的写入 payload。
- ``LiteratureReadSchema``：对外返回（API / 调用方）的读模型。
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LiteratureExtractionSchema(BaseModel):
    """用途：约束大模型返回的 JSON 结构；字段宽松以容忍 LLM 的不完美输出，
    由服务层进一步补全默认值再交给 ``LiteratureCreateSchema`` 做严格校验。"""

    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    # title 允许为空/None：LLM 偶尔在无明确标题时返回 null；
    # 由 LiteratureService 用文件名 stem 兜底再进入 Create 层。
    title: Optional[str] = Field(None, max_length=1024, description="Literature title")
    authors: list[str] = Field(default_factory=list, description="Ordered list of authors")
    publication_year: Optional[int] = Field(
        None, ge=1800, le=2100, description="Year of publication; null if unknown"
    )
    journal_title: Optional[str] = Field(
        None, max_length=512, description="Journal name; null for theses / dissertations"
    )
    keywords: list[str] = Field(default_factory=list, description="Author-supplied keywords")
    abstract: str = Field(default="", description="Abstract / summary paragraph")

    @field_validator("title", "journal_title", mode="before")
    @classmethod
    def _empty_string_to_none(cls, v: object) -> object:
        """用途：把 LLM 返回的空串或纯空白统一归一化为 None，便于服务层判空。"""
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("abstract", mode="before")
    @classmethod
    def _none_to_empty_string(cls, v: object) -> object:
        """用途：LLM 偶尔把可空字符串字段写成 null，这里统一降级为空串，避免 str 校验失败。"""
        if v is None:
            return ""
        return v

    @field_validator("authors", "keywords", mode="before")
    @classmethod
    def _coerce_string_to_list(cls, v: object) -> object:
        """用途：容错处理——LLM 偶尔会把数组写成"用逗号/分号分隔的单字符串"，此处统一切成 list。"""
        if v is None:
            return []
        if isinstance(v, str):
            for sep in (";", "；", ",", "，"):
                if sep in v:
                    return [item.strip() for item in v.split(sep) if item.strip()]
            return [v.strip()] if v.strip() else []
        return v

    @field_validator("authors", "keywords")
    @classmethod
    def _strip_and_dedup(cls, v: list[str]) -> list[str]:
        """用途：对列表项去除空白、过滤空字符串并保持顺序地去重。"""
        seen: set[str] = set()
        cleaned: list[str] = []
        for item in v:
            s = str(item).strip()
            if s and s not in seen:
                seen.add(s)
                cleaned.append(s)
        return cleaned


class LiteratureCreateSchema(LiteratureExtractionSchema):
    """用途：服务层写库前的严格契约——在 Extraction 基础上要求 title 必须非空，并附溯源字段。"""

    # 覆盖父类的 Optional title，强制非空——保证落库记录可读。
    title: str = Field(..., min_length=1, max_length=1024)
    source_path: Optional[str] = Field(None, description="Absolute path of the source PDF")


class LiteratureReadSchema(LiteratureCreateSchema):
    """用途：返回给上层的只读视图，携带主键和时间戳，供 API 序列化。"""

    model_config = ConfigDict(from_attributes=True, extra="ignore")

    id: int
    created_at: datetime
    updated_at: datetime
