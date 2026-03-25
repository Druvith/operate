"""Gemini planner + Playwright executor for the browser-first runtime."""

from __future__ import annotations

import json
import shutil
import tempfile
import textwrap
from pathlib import Path
from typing import Any, Callable, Protocol

from google import genai
from google.genai import types
from playwright.sync_api import (
    BrowserContext,
    Page,
    Playwright,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

from operate.artifacts import ArtifactLogger
from operate.config import FALLBACK_MODEL
from operate.exceptions import BrowserError, ModelError, OperateError, ValidationError
from operate.models import (
    BrowserElement,
    BrowserSessionMetadata,
    BrowserSnapshot,
    DecisionAction,
    PlannerDecision,
    PlannerRequest,
    RunConfig,
    RunError,
    RunResult,
    RunStatus,
)

SYSTEM_PROMPT = textwrap.dedent(
    """
    You are a browser automation planner operating a managed Chromium session.
    You receive a structured snapshot of the page, the objective, and recent run events.
    Return exactly one JSON object that matches the provided schema.

    Rules:
    - Use only one action per turn.
    - Prefer browser-native actions over unnecessary waits.
    - Use element_id values exactly as provided in the snapshot.
    - Use finish only when the objective is complete or impossible.
    - Finish actions must include a non-empty summary.
    - Omit unused optional fields instead of returning null values.
    - Return only the JSON object.
    - Keep rationale to one short sentence.
    """
).strip()

SNAPSHOT_SCRIPT = """
() => {
  if (!window.__operateCounter) {
    window.__operateCounter = 1;
  }
  const elements = [];
  const selectors = [
    "a[href]",
    "button",
    "input",
    "textarea",
    "select",
    "[role='button']",
    "[role='link']",
    "[contenteditable='true']"
  ];
  const nodes = document.querySelectorAll(selectors.join(","));
  for (const node of nodes) {
    const style = window.getComputedStyle(node);
    const rect = node.getBoundingClientRect();
    if (style.display === "none" || style.visibility === "hidden") {
      continue;
    }
    if (rect.width < 2 || rect.height < 2) {
      continue;
    }
    if (!node.dataset.operateId) {
      node.dataset.operateId = `op-${window.__operateCounter++}`;
    }
    const labels = node.labels ? Array.from(node.labels).map((label) => label.innerText.trim()).filter(Boolean) : [];
    const name = (
      node.getAttribute("aria-label") ||
      labels.join(" ") ||
      node.innerText ||
      node.value ||
      node.getAttribute("placeholder") ||
      node.getAttribute("name") ||
      node.id ||
      node.getAttribute("title") ||
      node.tagName
    ).trim().replace(/\\s+/g, " ");
    elements.push({
      element_id: node.dataset.operateId,
      tag: node.tagName.toLowerCase(),
      role: node.getAttribute("role") || node.tagName.toLowerCase(),
      name,
      selector: `[data-operate-id="${node.dataset.operateId}"]`,
      input_type: node.getAttribute("type"),
      placeholder: node.getAttribute("placeholder"),
      value: node.value || null,
      disabled: Boolean(node.disabled)
    });
  }
  const text = document.body ? document.body.innerText : "";
  return {
    url: window.location.href,
    title: document.title || "(untitled)",
    text_excerpt: text.replace(/\\s+/g, " ").trim().slice(0, 4000),
    elements: elements.slice(0, 60)
  };
}
"""


class Planner(Protocol):
    def decide(self, request: PlannerRequest) -> PlannerDecision:
        """Return the next action for the current browser state."""


class NullObserver:
    def on_start(self, config: RunConfig, browser: BrowserSessionMetadata) -> None:
        pass

    def on_update(
        self,
        *,
        step_index: int,
        retry_count: int,
        snapshot: BrowserSnapshot,
        events: list[dict[str, Any]],
        decision: PlannerDecision | None,
    ) -> None:
        pass

    def on_finish(self, result: RunResult) -> None:
        pass


class ScriptedPlanner:
    def __init__(self, callback: Callable[[PlannerRequest], PlannerDecision]):
        self._callback = callback

    def decide(self, request: PlannerRequest) -> PlannerDecision:
        return self._callback(request)


class GeminiBrowserPlanner:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        client: Any | None = None,
        fallback_client: Any | None = None,
        fallback_model: str | None = FALLBACK_MODEL,
    ):
        self._client = client or genai.Client(api_key=api_key)
        self._fallback_client = fallback_client or self._client
        self._model = model
        self._fallback_model = fallback_model if fallback_model and fallback_model != model else None

    def decide(self, request: PlannerRequest) -> PlannerDecision:
        prompt = json.dumps(request.model_dump(mode="json"), indent=2)
        try:
            return self._decide_with_model(self._client, self._model, prompt)
        except ModelError as primary_error:
            if self._fallback_model is None:
                raise
            try:
                return self._decide_with_model(
                    self._fallback_client,
                    self._fallback_model,
                    prompt,
                )
            except ModelError as fallback_error:
                raise ModelError(
                    str(fallback_error),
                    hint=fallback_error.hint,
                    debug_message=_merge_model_errors(
                        primary_error,
                        fallback_error,
                        self._model,
                        self._fallback_model,
                    ),
                ) from fallback_error

    def _decide_with_model(self, client: Any, model: str, prompt: str) -> PlannerDecision:
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    response_schema=PlannerDecision,
                    temperature=0.15,
                    max_output_tokens=1024,
                ),
            )
        except Exception as exc:
            raise _translate_gemini_error(exc) from exc
        parsed = getattr(response, "parsed", None)
        text = getattr(response, "text", None)
        if parsed is not None:
            try:
                payload = _normalize_planner_payload(_coerce_planner_payload(parsed))
                return PlannerDecision.model_validate(payload)
            except Exception as exc:  # pragma: no cover - exact parser errors vary
                debug_payload = _debug_planner_payload(parsed)
                raise ModelError(
                    "Gemini returned an invalid planner response.",
                    debug_message=f"Gemini returned invalid planner JSON: {debug_payload}",
                ) from exc
        if not text:
            raise ModelError("Gemini returned an empty response.")
        try:
            payload = json.loads(text)
        except Exception as exc:  # pragma: no cover - exact parser errors vary
            raise ModelError(
                "Gemini returned an invalid planner response.",
                debug_message=f"Gemini returned invalid planner JSON: {text}",
            ) from exc
        try:
            payload = _normalize_planner_payload(payload)
            return PlannerDecision.model_validate(payload)
        except Exception as exc:  # pragma: no cover - exact parser errors vary
            raise ModelError(
                "Gemini returned an invalid planner response.",
                debug_message=f"Gemini returned invalid planner JSON: {text}",
            ) from exc


class ManagedBrowser:
    def __init__(self, config: RunConfig):
        self._config = config
        self._playwright: Playwright | None = None
        self._browser = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None

    @property
    def browser_metadata(self) -> BrowserSessionMetadata:
        return BrowserSessionMetadata(
            profile_dir=str(self._config.profile_dir),
            headless=self._config.headless,
            fresh_profile=self._config.fresh,
            isolated=self._config.isolated,
        )

    @property
    def page(self) -> Page:
        if self._page is None:
            raise BrowserError("Browser page is not available.")
        return self._page

    @property
    def is_open(self) -> bool:
        return any(
            item is not None
            for item in (self._playwright, self._browser, self._context, self._page)
        )

    def __enter__(self) -> "ManagedBrowser":
        self.start()
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def start(self) -> None:
        try:
            self._config.profile_dir.mkdir(parents=True, exist_ok=True)
            self._playwright = sync_playwright().start()
            if self._config.isolated:
                self._browser = self._playwright.chromium.launch(headless=self._config.headless)
                self._context = self._browser.new_context()
            else:
                self._context = self._playwright.chromium.launch_persistent_context(
                    str(self._config.profile_dir),
                    headless=self._config.headless,
                )
            self._context.set_default_timeout(self._config.timeout_ms)
            self._context.on("page", self._handle_new_page)
            self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
            if self.page.url == "about:blank":
                self.page.goto("about:blank")
        except OperateError:
            self._safe_close()
            raise
        except Exception as exc:
            self._safe_close()
            raise _translate_browser_error(exc, context="startup") from exc

    def close(self) -> None:
        if self._context is not None:
            self._context.close()
        if self._browser is not None:
            self._browser.close()
        if self._playwright is not None:
            self._playwright.stop()
        self._context = None
        self._browser = None
        self._playwright = None
        self._page = None

    def snapshot(self) -> BrowserSnapshot:
        try:
            data = self.page.evaluate(SNAPSHOT_SCRIPT)
            return BrowserSnapshot.model_validate(data)
        except OperateError:
            raise
        except Exception as exc:
            raise _translate_browser_error(exc, context="snapshot") from exc

    def execute(self, decision: PlannerDecision) -> BrowserSnapshot:
        try:
            if decision.action == DecisionAction.NAVIGATE:
                self.page.goto(decision.url or "", wait_until="domcontentloaded")
                return self._snapshot_after_action()
            if decision.action == DecisionAction.CLICK:
                locator = self._locator(decision.element_id or "")
                locator.scroll_into_view_if_needed()
                locator.click()
                return self._snapshot_after_action()
            if decision.action == DecisionAction.TYPE:
                locator = self._locator(decision.element_id or "")
                locator.scroll_into_view_if_needed()
                tag_name = locator.evaluate("node => node.tagName.toLowerCase()")
                if tag_name in {"input", "textarea"}:
                    if decision.clear_first:
                        locator.fill("")
                    locator.fill(decision.text or "")
                else:
                    locator.click()
                    if decision.clear_first:
                        self.page.keyboard.press("Meta+A")
                    self.page.keyboard.type(decision.text or "")
                return self._snapshot_after_action()
            if decision.action == DecisionAction.PRESS:
                self.page.keyboard.press(decision.key or "")
                return self._snapshot_after_action()
            if decision.action == DecisionAction.WAIT_FOR_TEXT:
                self.page.get_by_text(decision.text or "").first.wait_for(
                    state="visible", timeout=decision.timeout_ms
                )
                return self._snapshot_after_action()
            if decision.action == DecisionAction.WAIT_FOR_URL:
                self.page.wait_for_function(
                    "needle => window.location.href.includes(needle)",
                    arg=decision.text or "",
                    timeout=decision.timeout_ms,
                )
                return self._snapshot_after_action()
            raise ValidationError(f"Unsupported action: {decision.action.value}")
        except OperateError:
            raise
        except Exception as exc:
            raise _translate_browser_error(exc, context=decision.action.value) from exc

    def _handle_new_page(self, page: Page) -> None:
        self._page = page

    def _locator(self, element_id: str):
        selector = f'[data-operate-id="{element_id}"]'
        locator = self.page.locator(selector).first
        if locator.count() == 0:
            raise BrowserError(f"Could not find browser element '{element_id}'.")
        return locator

    def _settle(self) -> None:
        try:
            self.page.wait_for_load_state("domcontentloaded", timeout=1_500)
        except PlaywrightTimeoutError:
            pass
        except Exception as exc:
            if not _is_transient_navigation_error(exc):
                raise _translate_browser_error(exc, context="settle") from exc
        try:
            self.page.wait_for_timeout(150)
        except Exception as exc:
            if not _is_transient_navigation_error(exc):
                raise _translate_browser_error(exc, context="settle") from exc

    def _safe_close(self) -> None:
        try:
            self.close()
        except Exception:
            self._context = None
            self._browser = None
            self._playwright = None
            self._page = None

    def _snapshot_after_action(self) -> BrowserSnapshot:
        last_error: BrowserError | None = None
        for _ in range(3):
            self._settle()
            try:
                return self.snapshot()
            except BrowserError as exc:
                if not _is_transient_snapshot_error(exc):
                    raise
                last_error = exc
        if last_error is not None:
            raise last_error
        raise BrowserError(
            "Failed to capture the browser snapshot.",
            hint="Retry the run and inspect the artifact for the last successful browser state.",
        )


def prepare_profile_dir(
    *,
    profile_root: Path,
    profile_root_explicit: bool,
    fresh: bool,
    isolated: bool,
) -> tuple[Path, bool]:
    profile_root.mkdir(parents=True, exist_ok=True)
    if fresh or isolated:
        return Path(tempfile.mkdtemp(prefix="operate-", dir=profile_root)), True
    if profile_root_explicit:
        return profile_root, False
    return profile_root / "default", False


def execute_run(
    *,
    config: RunConfig,
    planner: Planner,
    observer: Any | None = None,
) -> RunResult:
    observer = observer or NullObserver()
    profile_should_cleanup = config.cleanup_profile
    retries = 0
    executed_steps = 0
    last_url = ""
    last_title = ""
    browser = ManagedBrowser(config)
    logger = ArtifactLogger(config, browser.browser_metadata)
    browser_started = False

    try:
        browser.start()
        browser_started = True
        logger.log("run.started", "Managed Chromium launched.")
        snapshot = browser.snapshot()
        last_url, last_title = snapshot.url, snapshot.title
        observer.on_start(config, browser.browser_metadata)
        observer.on_update(
            step_index=0,
            retry_count=0,
            snapshot=snapshot,
            events=_event_dicts(logger.events),
            decision=None,
        )

        for step_index in range(1, config.max_steps + 1):
            request = PlannerRequest(
                objective=config.objective,
                step_index=step_index,
                max_steps=config.max_steps,
                current_url=snapshot.url,
                snapshot=snapshot,
                recent_events=_event_dicts(logger.events[-6:]),
            )
            logger.log(
                "planner.requested",
                f"Planning step {step_index}",
                {"url": snapshot.url, "title": snapshot.title},
            )
            decision, retry_count = _decide_with_retries(planner, request, logger)
            retries += retry_count
            logger.log(
                "planner.decided",
                decision.rationale,
                decision.model_dump(mode="json"),
            )
            observer.on_update(
                step_index=step_index,
                retry_count=retries,
                snapshot=snapshot,
                events=_event_dicts(logger.events),
                decision=decision,
            )

            if decision.action == DecisionAction.FINISH:
                artifact_path = logger.preview_path()
                result = RunResult(
                    status=RunStatus.SUCCESS,
                    summary=decision.summary or "Objective completed.",
                    final_url=snapshot.url,
                    final_title=snapshot.title,
                    step_count=executed_steps,
                    retry_count=retries,
                )
                logger.log(
                    "run.finished",
                    result.summary,
                    {"artifact_path": str(artifact_path)},
                )
                artifact_path = logger.write(result)
                result.artifact_path = artifact_path
                observer.on_finish(result)
                if browser_started and browser.is_open:
                    _hold_browser_open_if_needed(config)
                return result

            try:
                snapshot = browser.execute(decision)
            except OperateError:
                last_url, last_title = _current_page_metadata(
                    browser,
                    fallback_url=last_url,
                    fallback_title=last_title,
                )
                raise
            executed_steps += 1
            last_url, last_title = snapshot.url, snapshot.title
            logger.log(
                "browser.executed",
                f"Executed {decision.action.value}",
                {
                    "action": decision.action.value,
                    "url": snapshot.url,
                    "title": snapshot.title,
                },
            )
            observer.on_update(
                step_index=step_index,
                retry_count=retries,
                snapshot=snapshot,
                events=_event_dicts(logger.events),
                decision=decision,
            )

        raise ValidationError(
            f"Planner did not finish within {config.max_steps} steps."
        )
    except OperateError as exc:
        retries = max(retries, getattr(exc, "retry_count", retries))
        logger.log(
            "run.failed",
            str(exc),
            {
                "category": exc.category.value,
                "hint": exc.hint,
                "debug_message": exc.debug_message,
            },
        )
        result = RunResult(
            status=RunStatus.FAILURE,
            summary=str(exc),
            final_url=last_url,
            final_title=last_title,
            step_count=executed_steps,
            retry_count=retries,
            error=RunError(
                category=exc.category,
                message=str(exc),
                hint=exc.hint,
                debug_message=exc.debug_message,
            ),
        )
        artifact_path = logger.write(result, result.error)
        result.artifact_path = artifact_path
        observer.on_finish(result)
        if browser_started and browser.is_open:
            _hold_browser_open_if_needed(config)
        return result
    finally:
        if browser_started and browser.is_open:
            try:
                browser.close()
            except Exception:
                pass
        if profile_should_cleanup:
            shutil.rmtree(config.profile_dir, ignore_errors=True)


def _decide_with_retries(
    planner: Planner,
    request: PlannerRequest,
    logger: ArtifactLogger,
) -> tuple[PlannerDecision, int]:
    last_error: Exception | None = None
    retries = 0
    for attempt in range(3):
        try:
            return planner.decide(request), retries
        except ModelError as exc:
            last_error = exc
            if attempt < 2:
                retries += 1
                logger.log(
                    "planner.retry",
                    "Planner call failed and will be retried.",
                    {
                        "error": exc.debug_message or str(exc),
                        "user_message": str(exc),
                        "retry_count": retries,
                    },
                )
    if last_error is not None:
        setattr(last_error, "retry_count", retries)
        raise last_error
    raise ModelError(
        "Gemini request failed.",
        hint="Retry the run and inspect the artifact for details.",
    )


def _translate_gemini_error(exc: Exception) -> ModelError:
    detail = f"{type(exc).__name__}: {exc}"
    lowered = detail.lower()
    if any(token in lowered for token in ("api key", "unauthorized", "permission denied", "forbidden", "auth")):
        return ModelError(
            "Gemini rejected the API key.",
            hint="Check GEMINI_API_KEY and confirm the key has Gemini API access.",
            debug_message=detail,
        )
    if any(
        token in lowered
        for token in ("rate limit", "quota", "resource exhausted", "too many requests", "429")
    ):
        return ModelError(
            "Gemini is temporarily unavailable due to rate limits.",
            hint="Wait and retry, or switch to another supported Gemini model.",
            debug_message=detail,
        )
    if any(token in lowered for token in ("unsupported model", "invalid model", "model not found", "unknown model")):
        return ModelError(
            "This Gemini model is not supported.",
            hint="Use a supported model configured by Operate.",
            debug_message=detail,
        )
    return ModelError(
        "Gemini request failed.",
        hint="Retry the run and inspect the artifact for details.",
        debug_message=detail,
    )


def _translate_browser_error(exc: Exception, *, context: str) -> BrowserError:
    detail = f"{type(exc).__name__}: {exc}"
    lowered = detail.lower()
    is_timeout = isinstance(exc, PlaywrightTimeoutError) or "timeout" in lowered

    if context == "startup":
        if is_timeout:
            return BrowserError(
                "Chromium did not become ready in time.",
                hint="Run `uv run playwright install chromium`, then retry or increase the timeout on slower hosts.",
                debug_message=detail,
            )
        return BrowserError(
            "Failed to launch Chromium.",
            hint="Run `uv run playwright install chromium` and confirm the host allows Chromium to launch.",
            debug_message=detail,
        )

    if context == "snapshot":
        return BrowserError(
            "Failed to capture the browser snapshot.",
            hint="Retry the run and inspect the artifact for the last successful browser state.",
            debug_message=detail,
        )

    if is_timeout:
        return BrowserError(
            f"Browser action timed out during {context}.",
            hint="Retry the run, increase `--timeout-ms`, or inspect the artifact for the last successful browser state.",
            debug_message=detail,
        )

    return BrowserError(
        f"Browser action failed during {context}.",
        hint="Retry the run and inspect the artifact for details.",
        debug_message=detail,
    )


def _is_transient_navigation_error(exc: Exception) -> bool:
    detail = f"{type(exc).__name__}: {exc}".lower()
    return any(
        token in detail
        for token in (
            "execution context was destroyed",
            "cannot find context with specified id",
            "most likely because of a navigation",
        )
    )


def _is_transient_snapshot_error(exc: BrowserError) -> bool:
    detail = (exc.debug_message or str(exc)).lower()
    return any(
        token in detail
        for token in (
            "execution context was destroyed",
            "cannot find context with specified id",
            "most likely because of a navigation",
        )
    )


def _merge_model_errors(
    primary_error: ModelError,
    fallback_error: ModelError,
    primary_model: str,
    fallback_model: str,
) -> str:
    primary_detail = primary_error.debug_message or str(primary_error)
    fallback_detail = fallback_error.debug_message or str(fallback_error)
    return (
        f"Primary model {primary_model} failed: {primary_detail} | "
        f"Fallback model {fallback_model} failed: {fallback_detail}"
    )


def _hold_browser_open_if_needed(config: RunConfig) -> None:
    if not config.hold_open:
        return
    try:
        input("\nRun finished. Press Enter to close the browser...")
    except EOFError:
        return


def _event_dicts(events) -> list[dict[str, Any]]:
    return [event.model_dump(mode="json") for event in events]


def _current_page_metadata(
    browser: ManagedBrowser,
    *,
    fallback_url: str,
    fallback_title: str,
) -> tuple[str, str]:
    if browser._page is None:
        return fallback_url, fallback_title
    url = fallback_url
    title = fallback_title
    try:
        url = browser.page.url
    except Exception:
        pass
    try:
        title = browser.page.title()
    except Exception:
        pass
    return url, title


def _normalize_planner_payload(payload: Any) -> Any:
    if not isinstance(payload, dict):
        return payload

    action = payload.get("action")
    if action == DecisionAction.FINISH.value:
        if not payload.get("summary") and payload.get("rationale"):
            payload["summary"] = payload["rationale"]
        if payload.get("timeout_ms") is None:
            payload.pop("timeout_ms", None)

    return payload


def _coerce_planner_payload(payload: Any) -> Any:
    if isinstance(payload, PlannerDecision):
        return payload.model_dump(mode="json")
    model_dump = getattr(payload, "model_dump", None)
    if callable(model_dump):
        return model_dump(mode="json")
    return payload


def _debug_planner_payload(payload: Any) -> str:
    coerced = _coerce_planner_payload(payload)
    if isinstance(coerced, str):
        return coerced
    try:
        return json.dumps(coerced, ensure_ascii=False)
    except TypeError:
        return repr(coerced)


def build_smoke_planner(smoke_url: str) -> ScriptedPlanner:
    def decide(request: PlannerRequest) -> PlannerDecision:
        snapshot = request.snapshot
        if snapshot.url == "about:blank":
            return PlannerDecision(
                rationale="Open the packaged smoke test page.",
                action=DecisionAction.NAVIGATE,
                url=smoke_url,
            )
        if "Smoke test passed" in snapshot.text_excerpt:
            return PlannerDecision(
                rationale="The confirmation is visible.",
                action=DecisionAction.FINISH,
                summary="Smoke test passed.",
            )
        if not snapshot.url.startswith(smoke_url):
            return PlannerDecision(
                rationale="Recover to the smoke page.",
                action=DecisionAction.NAVIGATE,
                url=smoke_url,
            )
        name_input = find_element(snapshot, tag="input", name_substring="name")
        if name_input and name_input.value != "Codex":
            return PlannerDecision(
                rationale="Fill the name field before submitting.",
                action=DecisionAction.TYPE,
                element_id=name_input.element_id,
                text="Codex",
            )
        submit_button = find_element(snapshot, role="button", name_substring="submit")
        if submit_button:
            return PlannerDecision(
                rationale="Submit the smoke test form.",
                action=DecisionAction.CLICK,
                element_id=submit_button.element_id,
            )
        return PlannerDecision(
            rationale="Wait for the success text to appear.",
            action=DecisionAction.WAIT_FOR_TEXT,
            text="Smoke test passed",
            timeout_ms=5_000,
        )

    return ScriptedPlanner(decide)


def find_element(
    snapshot: BrowserSnapshot,
    *,
    role: str | None = None,
    tag: str | None = None,
    name_substring: str | None = None,
) -> BrowserElement | None:
    needle = name_substring.lower() if name_substring else None
    for element in snapshot.elements:
        if role and element.role.lower() != role.lower():
            continue
        if tag and element.tag.lower() != tag.lower():
            continue
        if needle and needle not in element.name.lower():
            continue
        return element
    return None
