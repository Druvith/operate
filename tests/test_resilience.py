from __future__ import annotations

import json
from pathlib import Path

from operate.artifacts import ArtifactLogger
from operate.models import BrowserSessionMetadata, ErrorCategory, RunConfig, RunError, RunMode, RunResult, RunStatus
from operate.resilience import classify_artifact, load_resilience_scenarios, run_resilience_batch


def test_load_resilience_scenarios_filters_disabled_entries(tmp_path):
    scenario_file = tmp_path / "scenarios.json"
    scenario_file.write_text(
        json.dumps(
            [
                {"id": "alpha", "objective": "Open alpha", "enabled": True},
                {"id": "beta", "objective": "Open beta", "enabled": False},
            ]
        )
    )

    scenarios = load_resilience_scenarios(scenario_file)

    assert [scenario.id for scenario in scenarios] == ["alpha"]


def test_run_resilience_batch_rotates_keys_and_marks_flaky(monkeypatch, tmp_path):
    scenario_file = tmp_path / "scenarios.json"
    scenario_file.write_text(
        json.dumps(
            [
                {"id": "alpha", "objective": "Open alpha", "repeat_count": 2},
                {"id": "beta", "objective": "Open beta"},
            ]
        )
    )
    monkeypatch.setattr("operate.config.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("GEMINI_API_KEY", "key-a")
    monkeypatch.setenv("GEMINI_API_KEY_FALLBACK_1", "key-b")
    monkeypatch.setenv("GEMINI_API_KEY_FALLBACK_2", "key-c")

    observed_keys: list[str] = []
    calls: dict[str, int] = {}

    def fake_planner_factory(api_key: str, _model: str):
        observed_keys.append(api_key)
        return {"api_key": api_key}

    def fake_execute(*, config, planner):
        calls[config.objective] = calls.get(config.objective, 0) + 1
        count = calls[config.objective]
        browser = BrowserSessionMetadata(
            profile_dir=str(config.profile_dir),
            headless=config.headless,
            fresh_profile=config.fresh,
            isolated=config.isolated,
        )
        logger = ArtifactLogger(config, browser)
        logger.log("planner.decided", "Used fake planner.", {"planner": planner})
        if config.objective == "Open alpha" and count == 2:
            result = RunResult(
                status=RunStatus.FAILURE,
                summary="Gemini returned an invalid planner response.",
                final_url="https://www.google.com/search?q=alpha",
                final_title="Google Search",
                step_count=2,
                retry_count=1,
                error=RunError(
                    category=ErrorCategory.MODEL,
                    message="Gemini returned an invalid planner response.",
                    debug_message="Gemini returned invalid planner JSON: {",
                ),
            )
            logger.write(result, result.error)
            return result
        result = RunResult(
            status=RunStatus.SUCCESS,
            summary="Completed run.",
            final_url=f"https://example.com/{config.objective.split()[-1].lower()}",
            final_title="Example",
            step_count=1,
            retry_count=0,
        )
        logger.write(result)
        return result

    summary = run_resilience_batch(
        model="gemini-3.1-flash-lite-preview",
        artifact_root=tmp_path / "artifacts-root",
        profile_root=tmp_path / "profiles",
        scenario_path=scenario_file,
        pause_ms=0,
        planner_factory=fake_planner_factory,
        execute_fn=fake_execute,
        sleep_fn=lambda _: None,
    )

    assert observed_keys == ["key-a", "key-b", "key-c"]
    assert summary.run_count == 3
    assert summary.success_count == 2
    assert summary.failure_count == 1
    assert summary.flaky_scenarios == ["alpha"]
    assert summary.failures_by_bucket == {"model.invalid_planner_response": 1}
    assert Path(summary.manifest_path).exists()
    assert Path(summary.summary_json_path).exists()
    assert Path(summary.summary_markdown_path).exists()


def test_classify_artifact_prioritizes_antibot_and_navigation_signals():
    anti_bot_payload = {
        "result": {
            "status": "failure",
            "final_url": "https://www.google.com/sorry/index",
            "final_title": "Sorry...",
        },
        "error": {
            "category": "browser",
            "message": "Browser action failed.",
            "debug_message": "Page content shows unusual traffic notice.",
        },
    }
    bucket, signature = classify_artifact(anti_bot_payload)
    assert bucket == "site.anti_bot"
    assert signature == "site.anti_bot:www.google.com"

    transition_payload = {
        "result": {
            "status": "failure",
            "final_url": "https://www.bing.com/search?q=play+salon",
            "final_title": "Play Salon",
        },
        "error": {
            "category": "browser",
            "message": "Failed to capture the browser snapshot.",
            "debug_message": "Page.evaluate: Execution context was destroyed, most likely because of a navigation",
        },
    }
    bucket, signature = classify_artifact(transition_payload)
    assert bucket == "browser.navigation_transition"
    assert signature == "browser.navigation_transition:www.bing.com"
