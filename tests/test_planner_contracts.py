from __future__ import annotations

import pytest

from operate.gemini_browser_agent import GeminiBrowserPlanner
from operate.exceptions import ModelError
from operate.models import BrowserSnapshot, PlannerRequest


class FakeResponse:
    def __init__(self, text: str | None, parsed=None):
        self.text = text
        self.parsed = parsed


class FakeModels:
    def __init__(self, response: FakeResponse | None = None, error: Exception | None = None):
        self._response = response
        self._error = error

    def generate_content(self, **kwargs):
        if self._error is not None:
            raise self._error
        return self._response


class FakeClient:
    def __init__(self, response: FakeResponse | None = None, error: Exception | None = None):
        self.models = FakeModels(response, error)


def sample_request() -> PlannerRequest:
    return PlannerRequest(
        objective="Open the dashboard",
        step_index=1,
        max_steps=8,
        current_url="about:blank",
        snapshot=BrowserSnapshot(url="about:blank", title="Blank", text_excerpt="", elements=[]),
    )


def test_gemini_planner_parses_valid_json():
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3-flash-preview",
        client=FakeClient(
            FakeResponse(
                '{"rationale":"Navigate first","action":"navigate","url":"https://example.com"}'
            )
        ),
    )
    decision = planner.decide(sample_request())
    assert decision.action.value == "navigate"
    assert decision.url == "https://example.com"


def test_gemini_planner_prefers_parsed_payload():
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3.1-flash-lite-preview",
        client=FakeClient(
            FakeResponse(
                None,
                parsed={"rationale": "Navigate first", "action": "navigate", "url": "https://example.com"},
            )
        ),
    )
    decision = planner.decide(sample_request())
    assert decision.action.value == "navigate"
    assert decision.url == "https://example.com"


def test_gemini_planner_rejects_invalid_parsed_payload():
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3.1-flash-lite-preview",
        client=FakeClient(
            FakeResponse(
                None,
                parsed={"rationale": "Missing required fields"},
            )
        ),
    )
    with pytest.raises(ModelError) as exc_info:
        planner.decide(sample_request())
    assert str(exc_info.value) == "Gemini returned an invalid planner response."
    assert "Missing required fields" in (exc_info.value.debug_message or "")


def test_gemini_planner_normalizes_finish_without_summary():
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3-flash-preview",
        client=FakeClient(
            FakeResponse(
                '{"rationale":"The page is already open.","action":"finish"}'
            )
        ),
    )
    decision = planner.decide(sample_request())
    assert decision.action.value == "finish"
    assert decision.summary == "The page is already open."


def test_gemini_planner_accepts_finish_with_null_timeout():
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3-flash-preview",
        client=FakeClient(
            FakeResponse(
                '{"rationale":"The page is already open.","action":"finish","summary":"Opened the page.","timeout_ms":null}'
            )
        ),
    )
    decision = planner.decide(sample_request())
    assert decision.action.value == "finish"
    assert decision.summary == "Opened the page."


def test_gemini_planner_rejects_invalid_json():
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3-flash-preview",
        client=FakeClient(FakeResponse("not json")),
    )
    with pytest.raises(ModelError) as exc_info:
        planner.decide(sample_request())
    assert str(exc_info.value) == "Gemini returned an invalid planner response."
    assert "not json" in (exc_info.value.debug_message or "")


def test_gemini_planner_uses_text_fallback_when_parsed_is_absent():
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3.1-flash-lite-preview",
        client=FakeClient(
            FakeResponse(
                '{"rationale":"Navigate first","action":"navigate","url":"https://example.com"}',
                parsed=None,
            )
        ),
    )
    decision = planner.decide(sample_request())
    assert decision.action.value == "navigate"
    assert decision.url == "https://example.com"


def test_gemini_planner_rejects_empty_response():
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3-flash-preview",
        client=FakeClient(FakeResponse(None)),
    )
    with pytest.raises(ModelError) as exc_info:
        planner.decide(sample_request())
    assert str(exc_info.value) == "Gemini returned an empty response."


def test_gemini_planner_simplifies_auth_failures():
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3-flash-preview",
        client=FakeClient(error=RuntimeError("401 Unauthorized: invalid API key")),
    )
    with pytest.raises(ModelError) as exc_info:
        planner.decide(sample_request())
    assert str(exc_info.value) == "Gemini rejected the API key."
    assert exc_info.value.hint == "Check GEMINI_API_KEY and confirm the key has Gemini API access."
    assert "invalid API key" in (exc_info.value.debug_message or "")


def test_gemini_planner_simplifies_rate_limit_failures():
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3-flash-preview",
        client=FakeClient(error=RuntimeError("429 Too Many Requests: rate limit exceeded")),
    )
    with pytest.raises(ModelError) as exc_info:
        planner.decide(sample_request())
    assert str(exc_info.value) == "Gemini is temporarily unavailable due to rate limits."
    assert exc_info.value.hint == "Wait and retry, or switch to another supported Gemini model."


def test_gemini_planner_falls_back_to_generic_error():
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3-flash-preview",
        client=FakeClient(error=RuntimeError("socket hung up")),
    )
    with pytest.raises(ModelError) as exc_info:
        planner.decide(sample_request())
    assert str(exc_info.value) == "Gemini request failed."
    assert exc_info.value.hint == "Retry the run and inspect the artifact for details."


def test_gemini_planner_falls_back_to_flash_preview():
    primary = FakeClient(error=RuntimeError("503 service unavailable"))
    fallback = FakeClient(
        FakeResponse(
            '{"rationale":"Fallback worked","action":"navigate","url":"https://example.com"}'
        )
    )
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3.1-flash-lite-preview",
        client=primary,
        fallback_client=fallback,
        fallback_model="gemini-3-flash-preview",
    )
    decision = planner.decide(sample_request())
    assert decision.action.value == "navigate"
    assert decision.url == "https://example.com"


def test_gemini_planner_reports_new_model_names_in_fallback_debug():
    primary = FakeClient(error=RuntimeError("socket hung up"))
    fallback = FakeClient(error=RuntimeError("model not found"))
    planner = GeminiBrowserPlanner(
        api_key="test-key",
        model="gemini-3.1-flash-lite-preview",
        client=primary,
        fallback_client=fallback,
        fallback_model="gemini-3-flash-preview",
    )
    with pytest.raises(ModelError) as exc_info:
        planner.decide(sample_request())
    debug_message = exc_info.value.debug_message or ""
    assert "Primary model gemini-3.1-flash-lite-preview failed" in debug_message
    assert "Fallback model gemini-3-flash-preview failed" in debug_message
