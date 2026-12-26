"""Unit tests for integration/openai_provider.py.

All tests use a fake OpenAI client - no real network call, no API key needed,
no cost. Mirrors the style of tf_eval's own test_pipeline.py mocking of
evaluate_pdf (the real Gemini adapter already has its own tests this way).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from tf_eval.evaluation.gemini import EvaluationFailed
from tf_eval.evaluation.schema import EvaluationResult

from integration.openai_provider import MODEL_ID, evaluate_pdf

VALID_RESULT = EvaluationResult.model_validate({
    "criteria": [{"id": "q1", "rating": "Good", "evidence": "p1: \"quote\"", "reasoning": "Reasonable."}],
    "platform_alignment": "Strong alignment", "alignment_note": "ok", "evidence_limitations": [],
    "student_feedback": "You did a solid job describing the problem and the users you talked to.",
    "remark": "Good start overall", "decision": "ACCEPT", "decision_reason": "x",
})


def _fake_resp(output_parsed=None, output_text=None, input_tokens=100, output_tokens=50):
    return SimpleNamespace(
        output_parsed=output_parsed, output_text=output_text,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


class _FakeResponses:
    def __init__(self, side_effects):
        self.side_effects = list(side_effects)
        self.calls: list[dict] = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        effect = self.side_effects.pop(0)
        if isinstance(effect, Exception):
            raise effect
        return effect


class _FakeClient:
    def __init__(self, side_effects):
        self.responses = _FakeResponses(side_effects)


def test_evaluate_pdf_success_builds_correct_request_and_returns_usage():
    client = _FakeClient([_fake_resp(output_parsed=VALID_RESULT, input_tokens=321, output_tokens=65)])

    result, usage = evaluate_pdf(b"%PDF-1.4 fake bytes", "system prompt text", "task text", MODEL_ID, client=client)

    assert result == VALID_RESULT
    assert usage.model == MODEL_ID
    assert usage.input_tokens == 321 and usage.output_tokens == 65
    assert usage.attempts == 1

    call = client.responses.calls[0]
    assert call["model"] == MODEL_ID
    assert call["instructions"] == "system prompt text"
    assert call["text_format"] is EvaluationResult
    content = call["input"][0]["content"]
    assert content[0]["type"] == "input_file"
    assert content[0]["file_data"].startswith("data:application/pdf;base64,")
    assert content[1] == {"type": "input_text", "text": "task text"}


def test_evaluate_pdf_falls_back_to_raw_text_when_output_parsed_is_none():
    client = _FakeClient([_fake_resp(output_parsed=None, output_text=VALID_RESULT.model_dump_json())])

    result, usage = evaluate_pdf(b"%PDF-", "s", "t", MODEL_ID, client=client)

    assert result == VALID_RESULT
    assert usage.attempts == 1


def test_evaluate_pdf_retries_with_correction_on_invalid_shape():
    client = _FakeClient([
        _fake_resp(output_parsed=None, output_text=json.dumps({"not": "a valid EvaluationResult"})),
        _fake_resp(output_parsed=VALID_RESULT),
    ])

    result, usage = evaluate_pdf(b"%PDF-", "s", "t", MODEL_ID, client=client)

    assert result == VALID_RESULT
    assert usage.attempts == 2
    # the second request must include a correction message, proving the retry loop actually adapts
    second_call_content = client.responses.calls[1]["input"][0]["content"]
    assert any("rejected" in block.get("text", "") for block in second_call_content if block["type"] == "input_text")


def test_evaluate_pdf_retries_with_backoff_on_transient_error(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))
    client = _FakeClient([RuntimeError("503 UNAVAILABLE"), _fake_resp(output_parsed=VALID_RESULT)])

    result, usage = evaluate_pdf(b"%PDF-", "s", "t", MODEL_ID, client=client)

    assert result == VALID_RESULT
    assert usage.attempts == 2
    assert sleeps == [10.0]  # "503 UNAVAILABLE" means busy: wait 10 s first (see retry_wait_seconds)


def test_evaluate_pdf_raises_evaluation_failed_after_max_attempts(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    client = _FakeClient([RuntimeError("boom")] * 3)

    with pytest.raises(EvaluationFailed):
        evaluate_pdf(b"%PDF-", "s", "t", MODEL_ID, client=client, max_attempts=3)


def test_both_providers_receive_identical_pdf_system_prompt_and_task(tmp_path):
    """The architectural guarantee behind 'both models must receive identical
    inputs': evaluate_row calls `evaluator(fetched.data, system_prompt, task, model)`
    positionally, regardless of which evaluator is injected - so whatever one
    provider receives, the other receives byte-for-byte identical, as long as
    both are invoked from the same evaluate_row call with the same row/fetcher.
    This test proves it directly rather than trusting the architecture by
    inspection alone.
    """
    import pymupdf
    from tf_eval.access.drive import OK, FetchResult
    from tf_eval.evaluation.gemini import Usage
    from tf_eval.evaluation.pipeline import evaluate_row
    from tf_eval.importing import columns as C
    from tf_eval.importing.excel_reader import SourceRow
    from tf_eval.knowledge.rubric import load_rubric

    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(40, 40, 550, 800), "Some real submission text. " * 20, fontsize=10)
    pdf_bytes = doc.tobytes()
    doc.close()

    vals = {c: "" for c in C.SOURCE_COLUMNS}
    vals.update({C.TEAM_NAME: "Team X", C.PS_NAME: "Crop Monitoring", C.PS_ID: "fc98",
                 C.SUBMISSION_NAME: "Submission 1: Introduction to Design Thinking",
                 C.SUBMITTED_LINK: "https://drive.google.com/file/d/abc/view"})
    row = SourceRow(row_number=7, values=vals)
    fetcher = lambda url: FetchResult(OK, "application/pdf", pdf_bytes)
    rubric = load_rubric(1)
    captured: dict[str, list] = {"gemini": [], "openai": []}

    def make_spy(name):
        def spy(pdf, system_prompt, task, model):
            captured[name].append((pdf, system_prompt, task))
            result = EvaluationResult.model_validate({
                "criteria": [{"id": q.id, "rating": "Good", "evidence": 'p1: "x"', "reasoning": "y"} for q in rubric.questions],
                "platform_alignment": "Strong alignment", "alignment_note": "ok", "evidence_limitations": [],
                "student_feedback": "You did a solid job describing the problem and the users you talked to.",
                "remark": "Good start overall", "decision": "ACCEPT", "decision_reason": "x",
            })
            return result, Usage(model, 1.0, 10, 10, 1)
        return spy

    evaluate_row(row, model="gemini-x", system_prompt="SYS", cache_dir=tmp_path / "g", fetcher=fetcher,
                 evaluator=make_spy("gemini"))
    evaluate_row(row, model="openai-x", system_prompt="SYS", cache_dir=tmp_path / "o", fetcher=fetcher,
                 evaluator=make_spy("openai"))

    g_pdf, g_sys, g_task = captured["gemini"][0]
    o_pdf, o_sys, o_task = captured["openai"][0]
    assert g_pdf == o_pdf == pdf_bytes
    assert g_sys == o_sys == "SYS"
    assert g_task == o_task  # same rubric + problem statement + team name + feedback-style instruction
