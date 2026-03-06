from __future__ import annotations

import sys
from importlib import resources

import pytest

from operate.gemini_browser_agent import build_smoke_planner, execute_run
from operate.models import RunConfig, RunMode, RunStatus


@pytest.mark.live
@pytest.mark.skipif(sys.platform != "darwin", reason="macOS-only live smoke test")
def test_live_headed_smoke(tmp_path):
    smoke_path = resources.files("operate").joinpath("fixtures", "smoke.html")
    config = RunConfig(
        objective="Run the packaged smoke flow.",
        mode=RunMode.SMOKE,
        model="gemini-3-flash-preview",
        headless=False,
        fresh=True,
        isolated=True,
        cleanup_profile=True,
        profile_dir=tmp_path / "profile",
        artifact_dir=tmp_path / "artifacts",
        max_steps=8,
        timeout_ms=5_000,
    )
    result = execute_run(
        config=config,
        planner=build_smoke_planner(smoke_path.resolve().as_uri()),
    )
    assert result.status == RunStatus.SUCCESS
