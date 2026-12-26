"""Gemini adapter: send one PDF plus the prompt, get a validated EvaluationResult back.

This is the only module that knows about Gemini. To switch provider later, write another
function with the same signature.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

from google import genai
from google.genai import types
from pydantic import ValidationError

from .schema import EvaluationResult

INLINE_LIMIT = 15_000_000  # larger PDFs go through the Files API


@dataclass(frozen=True)
class Usage:
    model: str
    seconds: float
    input_tokens: int
    output_tokens: int
    attempts: int


_BUSY_MARKERS = ("429", "resource_exhausted", "rate limit", "quota", "503", "unavailable", "overloaded", "500", "internal")


def retry_wait_seconds(attempt: int, error_text: str) -> float:
    """Seconds to wait before trying again. Ordinary hiccups: 2, 4, 8 ... When the provider says we are going too fast or
    it is busy (per-minute limits need about a minute to clear): 10, 20, 40, then 60 seconds."""
    if any(marker in error_text.lower() for marker in _BUSY_MARKERS):
        return min(60.0, 10.0 * 2 ** (attempt - 1))
    return float(2 ** attempt)


class EvaluationFailed(RuntimeError):
    pass


def _client(api_key: str | None = None) -> genai.Client:
    return genai.Client(api_key=api_key or os.environ["GEMINI_API_KEY"])


def evaluate_pdf(
    pdf: bytes,
    system_prompt: str,
    task: str,
    model: str,
    *,
    max_attempts: int = 6,
    client: genai.Client | None = None,
) -> tuple[EvaluationResult, Usage]:
    client = client or _client()
    uploaded = None
    if len(pdf) > INLINE_LIMIT:
        import io
        uploaded = client.files.upload(file=io.BytesIO(pdf), config={"mime_type": "application/pdf"})
        pdf_part = uploaded
    else:
        pdf_part = types.Part.from_bytes(data=pdf, mime_type="application/pdf")

    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        response_mime_type="application/json",
        response_schema=EvaluationResult,
        temperature=0.2,
    )
    contents: list = [pdf_part, task]
    last_error = ""
    started = time.monotonic()
    try:
        for attempt in range(1, max_attempts + 1):
            try:
                resp = client.models.generate_content(model=model, contents=contents, config=config)
                result = EvaluationResult.model_validate_json(resp.text)
                meta = resp.usage_metadata
                usage = Usage(
                    model=model,
                    seconds=round(time.monotonic() - started, 1),
                    input_tokens=getattr(meta, "prompt_token_count", 0) or 0,
                    output_tokens=(getattr(meta, "candidates_token_count", 0) or 0)
                    + (getattr(meta, "thoughts_token_count", 0) or 0),
                    attempts=attempt,
                )
                return result, usage
            except ValidationError as e:  # model returned the wrong shape: tell it and retry
                last_error = f"invalid JSON shape: {str(e)[:300]}"
                contents = [pdf_part, task, f"Your previous answer was rejected: {last_error}. Return corrected JSON only."]
            except Exception as e:  # transient API/network error: back off and retry
                last_error = f"{type(e).__name__}: {str(e)[:1500]}"
                time.sleep(retry_wait_seconds(attempt, last_error))
        raise EvaluationFailed(last_error)
    finally:
        if uploaded is not None:
            try:
                client.files.delete(name=uploaded.name)
            except Exception:
                pass
