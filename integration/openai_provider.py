"""OpenAI (GPT-6 Luna) evaluation adapter - a second, independent implementation
of the exact same contract as `tf_eval.evaluation.gemini.evaluate_pdf`:

    evaluate_pdf(pdf: bytes, system_prompt: str, task: str, model: str,
                 *, max_attempts: int = 3, client=None) -> tuple[EvaluationResult, Usage]

This is a pure addition. It imports `tf_eval.evaluation.schema.EvaluationResult`
and reuses `tf_eval.evaluation.gemini.Usage` unchanged - the same rubric,
prompt, Pydantic schema, and validation apply to both providers. Nothing in
`tf_eval` is modified or aware that this module exists; `evaluate_row`'s own
`evaluator` parameter (already injectable, exactly like `fetcher`) is how this
gets used - see `integration/cli.py`.

API facts this module depends on (verified against developers.openai.com /
openai.com this session, 2026-12-22 - not assumed):
- Model id: `gpt-6-luna`. Pricing: $0.10/1M input, $0.50/1M output tokens
  (standard tier, <=272k input tokens - every real submission here is far
  below that threshold).
- PDF input: Responses API `input_file` content block with a base64
  `data:application/pdf;base64,...` `file_data` string, alongside an
  `input_text` block in the same user message.
- Structured output: `client.responses.parse(model=..., input=..., text_format=SomePydanticModel)`
  - the SDK converts the Pydantic model to a JSON schema itself.
- Usage metadata: `response.usage.input_tokens` / `.output_tokens`.

What is NOT fully verified (flagged, not assumed silently): whether OpenAI's
*strict* schema mode fully enforces every constraint on `EvaluationResult`
(e.g. `Field(min_length=...)`) server-side. This does not matter for
correctness either way - exactly like `gemini.py`, this adapter validates the
response against the real Pydantic model itself and retries with a
correction message on `ValidationError`, so client-side validation is the
actual safety net in both adapters, not a server-side guarantee.
"""

from __future__ import annotations

import base64
import os
import time

from openai import OpenAI
from pydantic import ValidationError

from tf_eval.evaluation.gemini import EvaluationFailed, Usage, retry_wait_seconds
from tf_eval.evaluation.schema import EvaluationResult

MODEL_ID = "gpt-6-luna"


def _client(api_key: str | None = None) -> OpenAI:
    return OpenAI(api_key=api_key or os.environ["OPENAI_API_KEY"])


def evaluate_pdf(
    pdf: bytes,
    system_prompt: str,
    task: str,
    model: str,
    *,
    max_attempts: int = 6,
    client: OpenAI | None = None,
) -> tuple[EvaluationResult, Usage]:
    """Same contract as `tf_eval.evaluation.gemini.evaluate_pdf`: one PDF, the
    existing system prompt and task text (built by `tf_eval`, unmodified),
    the existing `EvaluationResult` schema - returns a validated result plus
    real usage metadata, or raises `EvaluationFailed` after `max_attempts`.
    """
    client = client or _client()
    b64 = base64.b64encode(pdf).decode("ascii")
    content: list = [
        {"type": "input_file", "filename": "submission.pdf", "file_data": f"data:application/pdf;base64,{b64}"},
        {"type": "input_text", "text": task},
    ]
    input_messages: list = [{"role": "user", "content": content}]

    last_error = ""
    started = time.monotonic()
    for attempt in range(1, max_attempts + 1):
        try:
            resp = client.responses.parse(
                model=model,
                instructions=system_prompt,
                input=input_messages,
                text_format=EvaluationResult,
                # No `temperature` - verified live this session: gpt-6-luna
                # rejects it with "Unsupported parameter" (400). Unlike
                # Gemini, this model does not expose sampling-temperature
                # control via the Responses API.
            )
            parsed = resp.output_parsed
            if parsed is None:  # SDK couldn't bind to the schema; validate the raw text ourselves
                parsed = EvaluationResult.model_validate_json(resp.output_text)
            meta = resp.usage
            usage = Usage(
                model=model,
                seconds=round(time.monotonic() - started, 1),
                input_tokens=getattr(meta, "input_tokens", 0) or 0,
                output_tokens=getattr(meta, "output_tokens", 0) or 0,
                attempts=attempt,
            )
            return parsed, usage
        except ValidationError as e:  # model returned the wrong shape: tell it and retry
            last_error = f"invalid JSON shape: {str(e)[:300]}"
            correction = f"Your previous answer was rejected: {last_error}. Return corrected JSON only."
            input_messages = [{"role": "user", "content": content + [{"type": "input_text", "text": correction}]}]
        except Exception as e:  # transient API/network error: back off and retry
            last_error = f"{type(e).__name__}: {str(e)[:1500]}"
            time.sleep(retry_wait_seconds(attempt, last_error))
    raise EvaluationFailed(last_error)
