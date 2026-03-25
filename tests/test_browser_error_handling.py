from __future__ import annotations

import json

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from operate.exceptions import BrowserError
from operate.gemini_browser_agent import ManagedBrowser, ScriptedPlanner, execute_run
from operate.models import (
    BrowserSnapshot,
    DecisionAction,
    ErrorCategory,
    PlannerDecision,
    RunConfig,
    RunMode,
    RunStatus,
)


def make_config(tmp_path, objective: str) -> RunConfig:
    return RunConfig(
        objective=objective,
        mode=RunMode.RUN,
        model="gemini-3-flash-preview",
        headless=True,
        fresh=True,
        isolated=True,
        cleanup_profile=False,
        profile_dir=tmp_path / "profile",
        artifact_dir=tmp_path / "artifacts",
        max_steps=10,
        timeout_ms=5_000,
    )


def test_startup_failure_returns_structured_browser_result(monkeypatch, tmp_path):
    from operate import gemini_browser_agent as agent

    class FakePlaywrightManager:
        def start(self):
            raise RuntimeError("Executable does not exist")

    monkeypatch.setattr(agent, "sync_playwright", lambda: FakePlaywrightManager())

    result = execute_run(
        config=make_config(tmp_path, "Fail during Chromium startup."),
        planner=ScriptedPlanner(
            lambda _request: PlannerDecision(
                rationale="This planner should never run.",
                action=DecisionAction.FINISH,
                summary="unreachable",
            )
        ),
    )

    assert result.status == RunStatus.FAILURE
    assert result.error is not None
    assert result.error.category == ErrorCategory.BROWSER
    assert result.summary == "Failed to launch Chromium."
    assert "Executable does not exist" in (result.error.debug_message or "")
    assert result.artifact_path is not None

    payload = json.loads(result.artifact_path.read_text())
    assert payload["error"]["category"] == "browser"
    assert payload["error"]["message"] == "Failed to launch Chromium."


def test_wait_timeout_returns_structured_browser_result(monkeypatch, tmp_path):
    from operate import gemini_browser_agent as agent

    target_url = "https://example.test/fixture"
    target_title = "Fixture Home"
    initial_snapshot = BrowserSnapshot(
        url=target_url,
        title=target_title,
        text_excerpt="Fixture body",
        elements=[],
    )

    class FakeTextLocator:
        @property
        def first(self):
            return self

        def wait_for(self, **_kwargs):
            raise PlaywrightTimeoutError("Timeout 50ms exceeded while waiting for text")

    class FakePage:
        def __init__(self):
            self.url = target_url

        def title(self):
            return target_title

        def get_by_text(self, _text):
            return FakeTextLocator()

    def fake_start(self):
        self._playwright = object()
        self._context = object()
        self._page = FakePage()

    def fake_snapshot(self):
        return initial_snapshot

    monkeypatch.setattr(agent.ManagedBrowser, "start", fake_start)
    monkeypatch.setattr(agent.ManagedBrowser, "snapshot", fake_snapshot)

    result = execute_run(
        config=make_config(tmp_path, "Wait for missing text."),
        planner=ScriptedPlanner(
            lambda _request: PlannerDecision(
                rationale="Wait for text that never appears.",
                action=DecisionAction.WAIT_FOR_TEXT,
                text="missing text",
                timeout_ms=50,
            )
        ),
    )

    assert result.status == RunStatus.FAILURE
    assert result.error is not None
    assert result.error.category == ErrorCategory.BROWSER
    assert result.final_url == target_url
    assert result.final_title == target_title
    assert result.summary == "Browser action timed out during wait_for_text."

    payload = json.loads(result.artifact_path.read_text())
    assert payload["result"]["final_url"] == target_url
    assert payload["result"]["final_title"] == target_title
    assert payload["error"]["category"] == "browser"


def test_generic_action_failure_returns_structured_browser_result(monkeypatch, tmp_path):
    from operate import gemini_browser_agent as agent

    target_url = "https://example.test/form"
    target_title = "Fixture Form"
    initial_snapshot = BrowserSnapshot(
        url=target_url,
        title=target_title,
        text_excerpt="Fixture form",
        elements=[],
    )

    class FakeLocator:
        @property
        def first(self):
            return self

        def count(self):
            return 1

        def scroll_into_view_if_needed(self):
            return None

        def click(self):
            raise RuntimeError("Element is not attached to the DOM")

    class FakePage:
        def __init__(self):
            self.url = target_url

        def title(self):
            return target_title

        def locator(self, _selector):
            return FakeLocator()

    def fake_start(self):
        self._playwright = object()
        self._context = object()
        self._page = FakePage()

    def fake_snapshot(self):
        return initial_snapshot

    monkeypatch.setattr(agent.ManagedBrowser, "start", fake_start)
    monkeypatch.setattr(agent.ManagedBrowser, "snapshot", fake_snapshot)

    result = execute_run(
        config=make_config(tmp_path, "Click a stale element."),
        planner=ScriptedPlanner(
            lambda _request: PlannerDecision(
                rationale="Click the stale button.",
                action=DecisionAction.CLICK,
                element_id="op-stale",
            )
        ),
    )

    assert result.status == RunStatus.FAILURE
    assert result.error is not None
    assert result.error.category == ErrorCategory.BROWSER
    assert result.final_url == target_url
    assert result.final_title == target_title
    assert result.summary == "Browser action failed during click."


def test_failure_hold_open_runs_before_browser_close(monkeypatch, tmp_path):
    from operate import gemini_browser_agent as agent

    calls: list[str] = []
    snapshot = BrowserSnapshot(url="about:blank", title="Blank", text_excerpt="", elements=[])

    def fake_start(self):
        self._playwright = object()
        self._context = object()
        self._page = object()

    def fake_snapshot(self):
        return snapshot

    def fake_execute(self, _decision):
        raise BrowserError("Synthetic browser failure.")

    def fake_hold(_config):
        calls.append("hold")

    def fake_close(self):
        calls.append("close")
        self._playwright = None
        self._context = None
        self._page = None

    monkeypatch.setattr(agent.ManagedBrowser, "start", fake_start)
    monkeypatch.setattr(agent.ManagedBrowser, "snapshot", fake_snapshot)
    monkeypatch.setattr(agent.ManagedBrowser, "execute", fake_execute)
    monkeypatch.setattr(agent.ManagedBrowser, "close", fake_close)
    monkeypatch.setattr(agent, "_hold_browser_open_if_needed", fake_hold)

    config = make_config(tmp_path, "Keep the failed browser open.")
    config.headless = False
    config.hold_open = True

    result = execute_run(
        config=config,
        planner=ScriptedPlanner(
            lambda _request: PlannerDecision(
                rationale="Trigger a browser failure.",
                action=DecisionAction.CLICK,
                element_id="op-missing",
            )
        ),
    )

    assert result.status == RunStatus.FAILURE
    assert calls == ["hold", "close"]


def test_managed_browser_translates_timeout_errors_directly(tmp_path):
    config = make_config(tmp_path, "Translate timeouts.")
    browser = ManagedBrowser(config)
    browser._page = _PageWithTimeout()

    decision = PlannerDecision(
        rationale="Wait for text that does not appear.",
        action=DecisionAction.WAIT_FOR_TEXT,
        text="missing text",
        timeout_ms=50,
    )

    try:
        browser.execute(decision)
    except BrowserError as exc:
        assert str(exc) == "Browser action timed out during wait_for_text."
        assert "Timeout 50ms exceeded" in (exc.debug_message or "")
    else:  # pragma: no cover - regression guard
        raise AssertionError("Expected BrowserError to be raised")


def test_click_recovers_from_transient_snapshot_navigation_error(tmp_path):
    config = make_config(tmp_path, "Recover after click navigation.")
    browser = ManagedBrowser(config)
    browser._page = _PageWithTransientNavigation(
        initial_url="https://example.test/search",
        initial_title="Search",
        destination_url="https://example.test/salon",
        destination_title="Play Salon",
    )

    decision = PlannerDecision(
        rationale="Open the salon page.",
        action=DecisionAction.CLICK,
        element_id="op-1",
    )

    snapshot = browser.execute(decision)

    assert snapshot.url == "https://example.test/salon"
    assert snapshot.title == "Play Salon"
    assert browser.page.url == "https://example.test/salon"


def test_navigate_recovers_from_transient_snapshot_navigation_error(tmp_path):
    config = make_config(tmp_path, "Recover after navigation.")
    browser = ManagedBrowser(config)
    browser._page = _PageWithTransientNavigate(
        initial_url="about:blank",
        initial_title="Blank",
        destination_url="https://example.test/destination",
        destination_title="Destination Page",
    )

    decision = PlannerDecision(
        rationale="Navigate to the destination page.",
        action=DecisionAction.NAVIGATE,
        url="https://example.test/destination",
    )

    snapshot = browser.execute(decision)

    assert snapshot.url == "https://example.test/destination"
    assert snapshot.title == "Destination Page"


def test_snapshot_failure_after_repeated_navigation_context_loss_is_structured(tmp_path):
    config = make_config(tmp_path, "Fail after repeated navigation churn.")
    browser = ManagedBrowser(config)
    browser._page = _PageWithPersistentTransientNavigation()

    decision = PlannerDecision(
        rationale="Open the destination page.",
        action=DecisionAction.CLICK,
        element_id="op-1",
    )

    try:
        browser.execute(decision)
    except BrowserError as exc:
        assert str(exc) == "Failed to capture the browser snapshot."
        assert "execution context was destroyed" in (exc.debug_message or "").lower()
    else:  # pragma: no cover - regression guard
        raise AssertionError("Expected BrowserError to be raised")


class _PageWithTimeout:
    def get_by_text(self, _text):
        return _TimeoutTextLocator()


class _TimeoutTextLocator:
    @property
    def first(self):
        return self

    def wait_for(self, **_kwargs):
        raise PlaywrightTimeoutError("Timeout 50ms exceeded while waiting for text")


class _ClickableLocator:
    def __init__(self, page):
        self._page = page

    @property
    def first(self):
        return self

    def count(self):
        return 1

    def scroll_into_view_if_needed(self):
        return None

    def click(self):
        self._page._navigate()


class _PageWithTransientNavigation:
    def __init__(self, *, initial_url: str, initial_title: str, destination_url: str, destination_title: str):
        self.url = initial_url
        self._title = initial_title
        self._destination_url = destination_url
        self._destination_title = destination_title
        self._pending_snapshot_failure = False

    def title(self):
        return self._title

    def locator(self, _selector):
        return _ClickableLocator(self)

    def wait_for_load_state(self, *_args, **_kwargs):
        return None

    def wait_for_timeout(self, *_args, **_kwargs):
        return None

    def evaluate(self, _script):
        if self._pending_snapshot_failure:
            self._pending_snapshot_failure = False
            raise RuntimeError("Execution context was destroyed, most likely because of a navigation")
        return {
            "url": self.url,
            "title": self._title,
            "text_excerpt": "Destination content",
            "elements": [],
        }

    def _navigate(self):
        self.url = self._destination_url
        self._title = self._destination_title
        self._pending_snapshot_failure = True


class _PageWithTransientNavigate(_PageWithTransientNavigation):
    def goto(self, url, **_kwargs):
        self.url = url
        self._title = self._destination_title
        self._pending_snapshot_failure = True


class _PageWithPersistentTransientNavigation:
    url = "https://example.test/search"

    def title(self):
        return "Search"

    def locator(self, _selector):
        return _ClickableLocator(self)

    def wait_for_load_state(self, *_args, **_kwargs):
        return None

    def wait_for_timeout(self, *_args, **_kwargs):
        return None

    def evaluate(self, _script):
        raise RuntimeError("Execution context was destroyed, most likely because of a navigation")

    def _navigate(self):
        return None
