"""Batch resilience harness around the core browser runtime."""

from __future__ import annotations

import json
import subprocess
import time
from collections import Counter
from datetime import datetime
from importlib import resources
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from operate.config import load_api_key_pool
from operate.gemini_browser_agent import GeminiBrowserPlanner, execute_run, prepare_profile_dir
from operate.models import RunConfig, RunMode, RunStatus, utc_now

DEFAULT_PAUSE_MS = 1_000


class ResilienceScenario(BaseModel):
    id: str
    objective: str
    tags: list[str] = Field(default_factory=list)
    site_class: str | None = None
    expected_difficulty: str | None = None
    repeat_count: int = Field(default=1, ge=1)
    enabled: bool = True


class ResilienceRunRecord(BaseModel):
    scenario_id: str
    objective: str
    tags: list[str] = Field(default_factory=list)
    repeat_index: int
    key_slot: str
    model: str
    artifact_path: str
    status: str
    step_count: int
    retry_count: int
    final_url: str
    final_title: str
    error_category: str | None = None
    error_message: str | None = None
    failure_bucket: str | None = None
    failure_signature: str | None = None


class ResilienceBatchManifest(BaseModel):
    batch_id: str
    started_at: datetime
    finished_at: datetime
    batch_dir: str
    artifact_dir: str
    scenario_file: str
    model: str
    headless: bool
    max_steps: int
    timeout_ms: int
    pause_ms: int
    git_branch: str | None = None
    git_commit: str | None = None
    runs: list[ResilienceRunRecord] = Field(default_factory=list)


class ResilienceBatchSummary(BaseModel):
    batch_id: str
    batch_dir: str
    manifest_path: str
    summary_json_path: str
    summary_markdown_path: str
    scenario_count: int
    run_count: int
    success_count: int
    failure_count: int
    flaky_count: int
    failures_by_category: dict[str, int]
    failures_by_bucket: dict[str, int]
    failures_by_signature: dict[str, int]
    flaky_scenarios: list[str] = Field(default_factory=list)
    runs: list[ResilienceRunRecord] = Field(default_factory=list)


def default_scenario_path() -> Path:
    return Path(resources.files("operate").joinpath("fixtures", "resilience_scenarios.json"))


def load_resilience_scenarios(path: Path | None = None) -> list[ResilienceScenario]:
    scenario_path = path or default_scenario_path()
    payload = json.loads(scenario_path.read_text())
    scenarios = [ResilienceScenario.model_validate(item) for item in payload]
    return [scenario for scenario in scenarios if scenario.enabled]


def run_resilience_batch(
    *,
    model: str,
    artifact_root: Path,
    profile_root: Path,
    scenario_path: Path | None = None,
    headless: bool = True,
    max_steps: int = 12,
    timeout_ms: int = 7_500,
    pause_ms: int = DEFAULT_PAUSE_MS,
    limit: int | None = None,
    planner_factory=None,
    execute_fn=execute_run,
    sleep_fn=time.sleep,
) -> ResilienceBatchSummary:
    scenarios = load_resilience_scenarios(scenario_path)
    expanded = _expand_scenarios(scenarios, limit=limit)
    key_pool = load_api_key_pool(require_api_key=True)
    batch_id = utc_now().strftime("%Y%m%d-%H%M%S")
    batch_dir = artifact_root / "resilience" / batch_id
    run_artifact_dir = batch_dir / "artifacts"
    run_artifact_dir.mkdir(parents=True, exist_ok=True)
    started_at = utc_now()
    planner_factory = planner_factory or _default_planner_factory
    runs: list[ResilienceRunRecord] = []

    for index, scheduled in enumerate(expanded):
        key_slot, api_key = key_pool[index % len(key_pool)]
        profile_dir, cleanup_profile = prepare_profile_dir(
            profile_root=profile_root,
            profile_root_explicit=True,
            fresh=True,
            isolated=True,
        )
        config = RunConfig(
            objective=scheduled.objective,
            mode=RunMode.RUN,
            model=model,
            headless=headless,
            fresh=True,
            isolated=True,
            cleanup_profile=cleanup_profile,
            hold_open=False,
            profile_dir=profile_dir,
            artifact_dir=run_artifact_dir,
            max_steps=max_steps,
            timeout_ms=timeout_ms,
        )
        planner = planner_factory(api_key, model)
        result = execute_fn(config=config, planner=planner)
        record = _build_run_record(
            scenario=scheduled,
            repeat_index=scheduled.repeat_count,
            key_slot=key_slot,
            model=model,
            artifact_path=result.artifact_path or Path(""),
        )
        artifact_payload = json.loads(Path(record.artifact_path).read_text())
        record.status = result.status.value
        record.step_count = result.step_count
        record.retry_count = result.retry_count
        record.final_url = result.final_url
        record.final_title = result.final_title
        if result.error is not None:
            record.error_category = result.error.category.value
            record.error_message = result.error.message
        bucket, signature = classify_artifact(artifact_payload)
        record.failure_bucket = bucket
        record.failure_signature = signature
        runs.append(record)
        if index < len(expanded) - 1 and pause_ms > 0:
            sleep_fn(pause_ms / 1000)

    finished_at = utc_now()
    manifest = ResilienceBatchManifest(
        batch_id=batch_id,
        started_at=started_at,
        finished_at=finished_at,
        batch_dir=str(batch_dir),
        artifact_dir=str(run_artifact_dir),
        scenario_file=str((scenario_path or default_scenario_path()).resolve()),
        model=model,
        headless=headless,
        max_steps=max_steps,
        timeout_ms=timeout_ms,
        pause_ms=pause_ms,
        git_branch=_git_rev_parse("--abbrev-ref", "HEAD"),
        git_commit=_git_rev_parse("HEAD"),
        runs=runs,
    )
    manifest_path = batch_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest.model_dump(mode="json"), indent=2) + "\n")
    return analyze_resilience_batch(manifest_path)


def analyze_resilience_batch(manifest_path: Path) -> ResilienceBatchSummary:
    manifest = ResilienceBatchManifest.model_validate_json(manifest_path.read_text())
    runs = manifest.runs
    failures_by_category = Counter(
        run.error_category for run in runs if run.error_category is not None
    )
    failures_by_bucket = Counter(
        run.failure_bucket for run in runs if run.failure_bucket is not None
    )
    failures_by_signature = Counter(
        run.failure_signature for run in runs if run.failure_signature is not None
    )
    scenario_statuses: dict[str, set[str]] = {}
    for run in runs:
        scenario_statuses.setdefault(run.scenario_id, set()).add(run.status)
    flaky_scenarios = sorted(
        scenario_id
        for scenario_id, statuses in scenario_statuses.items()
        if RunStatus.SUCCESS.value in statuses and RunStatus.FAILURE.value in statuses
    )
    batch_dir = Path(manifest.batch_dir)
    summary = ResilienceBatchSummary(
        batch_id=manifest.batch_id,
        batch_dir=manifest.batch_dir,
        manifest_path=str(manifest_path),
        summary_json_path=str(batch_dir / "summary.json"),
        summary_markdown_path=str(batch_dir / "summary.md"),
        scenario_count=len({run.scenario_id for run in runs}),
        run_count=len(runs),
        success_count=sum(run.status == RunStatus.SUCCESS.value for run in runs),
        failure_count=sum(run.status == RunStatus.FAILURE.value for run in runs),
        flaky_count=len(flaky_scenarios),
        failures_by_category=dict(sorted(failures_by_category.items())),
        failures_by_bucket=dict(sorted(failures_by_bucket.items())),
        failures_by_signature=dict(sorted(failures_by_signature.items())),
        flaky_scenarios=flaky_scenarios,
        runs=runs,
    )
    Path(summary.summary_json_path).write_text(json.dumps(summary.model_dump(mode="json"), indent=2) + "\n")
    Path(summary.summary_markdown_path).write_text(render_markdown_summary(summary) + "\n")
    return summary


def render_markdown_summary(summary: ResilienceBatchSummary) -> str:
    lines = [
        f"# Resilience Batch {summary.batch_id}",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Scenarios | {summary.scenario_count} |",
        f"| Runs | {summary.run_count} |",
        f"| Successes | {summary.success_count} |",
        f"| Failures | {summary.failure_count} |",
        f"| Flaky scenarios | {summary.flaky_count} |",
        "",
        "## Failure Buckets",
        "",
        "| Bucket | Count |",
        "|---|---:|",
    ]
    if summary.failures_by_bucket:
        for bucket, count in summary.failures_by_bucket.items():
            lines.append(f"| {bucket} | {count} |")
    else:
        lines.append("| none | 0 |")
    lines.extend(
        [
            "",
            "## Runs",
            "",
            "| Scenario | Status | Bucket | Signature | Final URL | Retries |",
            "|---|---|---|---|---|---:|",
        ]
    )
    for run in summary.runs:
        bucket = run.failure_bucket or "-"
        signature = run.failure_signature or "-"
        final_url = run.final_url or "-"
        lines.append(
            f"| {run.scenario_id} | {run.status} | {bucket} | {signature} | {final_url} | {run.retry_count} |"
        )
    return "\n".join(lines)


def classify_artifact(payload: dict) -> tuple[str | None, str | None]:
    result = payload.get("result", {})
    error = payload.get("error") or {}
    final_url = result.get("final_url") or ""
    final_title = result.get("final_title") or ""
    domain = _extract_domain(final_url)
    combined = " ".join(
        part
        for part in (
            error.get("message"),
            error.get("debug_message"),
            final_url,
            final_title,
        )
        if part
    ).lower()
    if result.get("status") == RunStatus.SUCCESS.value:
        return None, None
    if _is_anti_bot_signal(combined):
        return "site.anti_bot", _signature("site.anti_bot", domain)
    category = error.get("category") or "unknown"
    if category == "model":
        if any(token in combined for token in ("resource_exhausted", "too many requests", "quota", "429")):
            return "model.quota", "model.quota"
        if "invalid planner response" in combined:
            return "model.invalid_planner_response", "model.invalid_planner_response"
        if "not found" in combined and "fallback model" in combined:
            return "model.fallback_not_found", "model.fallback_not_found"
        return "model.other", "model.other"
    if category == "browser":
        if "execution context was destroyed" in combined:
            return "browser.navigation_transition", _signature("browser.navigation_transition", domain)
        if "could not find browser element" in combined:
            return "browser.missing_element", _signature("browser.missing_element", domain)
        if "timeout" in combined or "timed out" in combined:
            return "browser.timeout", _signature("browser.timeout", domain)
        return "browser.other", _signature("browser.other", domain)
    if category == "validation":
        if "did not finish within" in combined:
            return "validation.max_steps", "validation.max_steps"
        return "validation.other", "validation.other"
    if category == "config":
        return "config.error", "config.error"
    return f"{category}.other", f"{category}.other"


def _expand_scenarios(
    scenarios: list[ResilienceScenario],
    *,
    limit: int | None,
) -> list[ResilienceScenario]:
    expanded: list[ResilienceScenario] = []
    for scenario in scenarios:
        for repeat_index in range(1, scenario.repeat_count + 1):
            expanded.append(
                scenario.model_copy(
                    update={
                        "repeat_count": repeat_index,
                    }
                )
            )
            if limit is not None and len(expanded) >= limit:
                return expanded
    return expanded


def _default_planner_factory(api_key: str, model: str):
    return GeminiBrowserPlanner(api_key=api_key, model=model)


def _build_run_record(
    *,
    scenario: ResilienceScenario,
    repeat_index: int,
    key_slot: str,
    model: str,
    artifact_path: Path,
) -> ResilienceRunRecord:
    return ResilienceRunRecord(
        scenario_id=scenario.id,
        objective=scenario.objective,
        tags=scenario.tags,
        repeat_index=repeat_index,
        key_slot=key_slot,
        model=model,
        artifact_path=str(artifact_path),
        status=RunStatus.FAILURE.value,
        step_count=0,
        retry_count=0,
        final_url="",
        final_title="",
    )


def _git_rev_parse(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", *args],
            check=True,
            capture_output=True,
            text=True,
        )
    except Exception:
        return None
    value = result.stdout.strip()
    return value or None


def _extract_domain(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    return parsed.netloc.lower()


def _signature(bucket: str, domain: str) -> str:
    return f"{bucket}:{domain}" if domain else bucket


def _is_anti_bot_signal(text: str) -> bool:
    tokens = (
        "captcha",
        "unusual traffic",
        "/sorry/",
        "verify you are human",
        "robot or human",
        "consent.google.com",
        "before you continue",
    )
    return any(token in text for token in tokens)
