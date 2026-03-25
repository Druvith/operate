from __future__ import annotations

import json

from operate.artifacts import ArtifactLogger
from operate.models import BrowserSessionMetadata, ErrorCategory, RunConfig, RunError, RunMode, RunResult, RunStatus


def test_artifact_logger_writes_json(tmp_path):
    config = RunConfig(
        objective="Open the form",
        mode=RunMode.RUN,
        model="gemini-3-flash-preview",
        profile_dir=tmp_path / "profiles" / "default",
        artifact_dir=tmp_path / "artifacts",
    )
    browser = BrowserSessionMetadata(
        profile_dir=str(config.profile_dir),
        headless=True,
        fresh_profile=False,
        isolated=False,
    )
    logger = ArtifactLogger(config, browser)
    logger.log("planner.decided", "Chose navigate", {"action": "navigate"})
    result = RunResult(
        status=RunStatus.SUCCESS,
        summary="Completed the run.",
        final_url="https://example.com",
        final_title="Example",
        step_count=1,
        retry_count=0,
    )
    artifact_path = logger.write(result)
    payload = json.loads(artifact_path.read_text())
    assert payload["objective"] == "Open the form"
    assert payload["result"]["summary"] == "Completed the run."
    assert payload["events"][0]["kind"] == "planner.decided"


def test_artifact_logger_preserves_debug_error_detail(tmp_path):
    config = RunConfig(
        objective="Open the form",
        mode=RunMode.RUN,
        model="gemini-3-flash-preview",
        profile_dir=tmp_path / "profiles" / "default",
        artifact_dir=tmp_path / "artifacts",
    )
    browser = BrowserSessionMetadata(
        profile_dir=str(config.profile_dir),
        headless=True,
        fresh_profile=False,
        isolated=False,
    )
    logger = ArtifactLogger(config, browser)
    result = RunResult(
        status=RunStatus.FAILURE,
        summary="Gemini request failed.",
        final_url="https://example.com",
        final_title="Example",
        step_count=1,
        retry_count=1,
        error=RunError(
            category=ErrorCategory.MODEL,
            message="Gemini request failed.",
            hint="Retry the run and inspect the artifact for details.",
            debug_message="429 Too Many Requests: raw provider text",
        ),
    )
    artifact_path = logger.write(result, result.error)
    payload = json.loads(artifact_path.read_text())
    assert payload["error"]["message"] == "Gemini request failed."
    assert payload["error"]["debug_message"] == "429 Too Many Requests: raw provider text"
