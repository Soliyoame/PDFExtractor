"""LLM client for literature metadata extraction.

面向 DashScope 暴露的 OpenAI 兼容接口，因此同一份代码可直接跑
Qwen3-Flash / Qwen-Plus 以及任何实现相同协议的供应商。具备：

* JSON 模式 (``response_format={"type": "json_object"}``)
* tenacity 指数退避重试
* pydantic 严格校验，非法负载抛 ``ExtractionError``
"""
from __future__ import annotations

import json
from typing import Final

from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)
from pydantic import ValidationError
from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import Settings
from app.core.exceptions import ExtractionError, LLMError
from app.core.logger import logger
from app.models.schemas import LiteratureExtractionSchema


_SYSTEM_PROMPT: Final[str] = (
    "You are a meticulous bibliographic assistant. "
    "Given the first pages of a scholarly document (journal article, thesis, "
    "conference paper, guideline, etc.), extract its metadata and return it "
    "strictly as a single JSON object that conforms to the schema provided "
    "by the user. Do not include commentary, markdown fences or any text "
    "outside the JSON. When a field cannot be determined from the text, use "
    "null for scalars or an empty list for arrays — never fabricate values."
)

# 将 schema 嵌入 user prompt，让模型在生成时同时看到指令与契约。
_USER_PROMPT_TEMPLATE: Final[str] = """Extract the following fields into a JSON object:

- title (string): Full title of the document. ALWAYS provide your best inference; if the
  document has no explicit title, synthesize a concise descriptive one from the running
  headers or opening paragraph. Do NOT return null for this field.
- authors (array of strings): Ordered list of author names exactly as written.
- publication_year (integer or null): 4-digit year of publication. Null if unknown.
- journal_title (string or null): The journal name. Null for theses / dissertations.
- keywords (array of strings): Author-supplied keywords. Empty list if none.
- abstract (string): The abstract paragraph, verbatim. Empty string if absent.

Rules:
1. Output ONLY the JSON object, with no surrounding text or code fences.
2. Preserve the document's original language for string values.
3. Do not invent authors, journals, or years — use null / empty list when unsure
   (EXCEPT for title, which must always be a non-empty string).

=== BEGIN DOCUMENT TEXT ===
{document_text}
=== END DOCUMENT TEXT ==="""


class LLMService:
    """用途：封装对大模型 chat.completions 的异步调用，产出校验过的提取结果。"""

    def __init__(self, settings: Settings) -> None:
        """用途：基于配置构建 AsyncOpenAI 客户端；关闭 SDK 内建重试，改由 tenacity 统一接管。"""
        self._settings = settings
        self._client = AsyncOpenAI(
            api_key=settings.llm_api_key.get_secret_value(),
            base_url=settings.llm_base_url,
            timeout=settings.llm_timeout,
            max_retries=0,
        )

    async def extract_metadata(self, document_text: str) -> LiteratureExtractionSchema:
        """用途：核心对外入口——把文献文本喂给 LLM，拿回结构化 ``LiteratureExtractionSchema``。

        失败分类：
        :raises LLMError: 网络 / 鉴权 / 超时 / 重试耗尽。
        :raises ExtractionError: 响应不是合法 JSON，或无法通过 Pydantic 校验。
        """
        if not document_text.strip():
            raise ExtractionError("Cannot extract metadata from empty document text")

        user_prompt = _USER_PROMPT_TEMPLATE.format(document_text=document_text)
        raw = await self._call_with_retry(user_prompt)

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.error("LLM returned non-JSON response: {}", raw[:500])
            raise ExtractionError(f"LLM output is not valid JSON: {exc}") from exc

        try:
            return LiteratureExtractionSchema.model_validate(payload)
        except ValidationError as exc:
            logger.error("LLM output failed schema validation: {}", exc)
            raise ExtractionError(f"LLM output does not match schema: {exc}") from exc

    async def _call_with_retry(self, user_prompt: str) -> str:
        """用途：带指数退避的 chat.completions 调用。

        重试策略：仅对"瞬时错误"重试（限流 / 网络 / 超时 / 5xx），
        客户端 4xx（如 401/404/400）直接抛出，避免对配置错误做无用功。
        所有最终失败都被包装为 :class:`LLMError`，使上层可统一捕获。
        """
        retriable = (
            RateLimitError,
            APIConnectionError,
            APITimeoutError,
            InternalServerError,
        )
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self._settings.llm_max_retries + 1),
                wait=wait_exponential(multiplier=1, min=1, max=20),
                retry=retry_if_exception_type(retriable),
                reraise=True,
            ):
                with attempt:
                    logger.debug(
                        "Calling LLM model={} attempt={}",
                        self._settings.llm_model,
                        attempt.retry_state.attempt_number,
                    )
                    response = await self._client.chat.completions.create(
                        model=self._settings.llm_model,
                        temperature=self._settings.llm_temperature,
                        response_format={"type": "json_object"},
                        messages=[
                            {"role": "system", "content": _SYSTEM_PROMPT},
                            {"role": "user", "content": user_prompt},
                        ],
                    )
        except RetryError as exc:  # 重试耗尽
            raise LLMError(f"LLM call failed after retries: {exc.last_attempt.exception()}") from exc
        except APIError as exc:    # 不可重试的 4xx（鉴权 / 404 模型名 / 参数错误等）
            raise LLMError(f"LLM API error: {exc}") from exc
        except Exception as exc:   # noqa: BLE001 - 兜底
            raise LLMError(f"LLM call failed: {exc}") from exc

        content = response.choices[0].message.content
        if not content:
            raise LLMError("LLM returned an empty response")
        return content

    async def aclose(self) -> None:
        """用途：在应用退出时释放底层 httpx 连接池，避免 warning / 泄漏。"""
        await self._client.close()
