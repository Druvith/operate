from __future__ import annotations

import argparse

import pytest
from rich.console import Console

from operate.config import DEFAULT_MODEL
from operate.cli import _should_hold_open, parse_args
from operate.exceptions import ModelError
from operate.models import RunMode, RunResult, RunStatus


def test_parse_run_subcommand():
    args = parse_args(["run", "--model", "gemini-3-flash-preview", "Open the dashboard"])
    assert args.command == "run"
    assert args.model == "gemini-3-flash-preview"
    assert args.objective == "Open the dashboard"


def test_parse_legacy_prompt_mode():
    args = parse_args(["--model", "gemini-3-flash-preview", "--prompt", "Open the form"])
    assert args.command == "run"
    assert args.legacy_mode is True
    assert args.objective == "Open the form"


def test_top_level_help_shows_subcommands_not_legacy_flags(capsys):
    with pytest.raises(SystemExit) as exc_info:
        parse_args(["--help"])

    output = capsys.readouterr().out
    assert exc_info.value.code == 0
    assert "run" in output
    assert "chat" in output
    assert "doctor" in output
    assert "smoke" in output
    assert "resilience" in output
    assert "--prompt" not in output


def test_run_help_shows_explicit_parameters(capsys):
    with pytest.raises(SystemExit) as exc_info:
        parse_args(["run", "--help"])

    output = capsys.readouterr().out
    assert exc_info.value.code == 0
    assert "--model" in output
    assert "--profile-dir" in output
    assert "--artifact-dir" in output
    assert "--max-steps" in output


def test_main_renders_friendly_error_without_debug_detail(monkeypatch):
    from operate import cli

    test_console = Console(record=True, width=120, color_system=None)
    monkeypatch.setattr(cli, "console", test_console)
    monkeypatch.setattr(
        cli,
        "parse_args",
        lambda argv: argparse.Namespace(command="run", legacy_mode=False),
    )

    def fail_run(_args):
        raise ModelError(
            "Gemini request failed.",
            hint="Retry the run and inspect the artifact for details.",
            debug_message="429 Too Many Requests: raw provider text",
        )

    monkeypatch.setattr(cli, "run_once", fail_run)
    exit_code = cli.main(["run", "Open the page"])

    output = test_console.export_text()
    assert exit_code == 1
    assert "model: Gemini request failed." in output
    assert "Hint: Retry the run and inspect the artifact for details." in output
    assert "429 Too Many Requests" not in output


def test_hold_open_only_for_headed_run(monkeypatch):
    monkeypatch.setattr("operate.cli.sys.stdin.isatty", lambda: True)
    assert _should_hold_open(RunMode.RUN, headless=False) is True
    assert _should_hold_open(RunMode.RUN, headless=True) is False
    assert _should_hold_open(RunMode.CHAT, headless=False) is False


def test_run_doctor_reports_invalid_model_without_aborting(monkeypatch):
    from operate import cli

    test_console = Console(record=True, width=120, color_system=None)
    monkeypatch.setattr(cli, "console", test_console)
    monkeypatch.setattr(cli, "_check_playwright_browser", lambda: (True, "Chromium launched successfully."))
    monkeypatch.setenv("OPERATE_MODEL", "gemini-does-not-exist")

    exit_code = cli.run_doctor(
        argparse.Namespace(model=None, profile_dir=None, artifact_dir=None)
    )

    output = test_console.export_text()
    assert exit_code == 0
    assert "gemini-does-not-exist" in output
    assert "warn" in output.lower()


def test_run_smoke_ignores_invalid_env_model(monkeypatch, tmp_path):
    from operate import cli

    captured: dict[str, object] = {}
    monkeypatch.setenv("OPERATE_MODEL", "gemini-does-not-exist")

    def fake_execute_run(*, config, planner, observer):
        captured["model"] = config.model
        captured["planner"] = planner
        return RunResult(
            status=RunStatus.SUCCESS,
            summary="Smoke test passed.",
            final_url="file:///tmp/smoke.html",
            final_title="Operate Smoke Test",
            step_count=2,
            retry_count=0,
            artifact_path=tmp_path / "artifact.json",
        )

    monkeypatch.setattr(cli, "build_smoke_planner", lambda smoke_url: {"smoke_url": smoke_url})
    monkeypatch.setattr(cli, "execute_run", fake_execute_run)

    exit_code = cli.run_smoke(
        argparse.Namespace(
            headed=False,
            profile_dir=str(tmp_path / "profiles"),
            artifact_dir=str(tmp_path / "artifacts"),
            timeout_ms=7_500,
        )
    )

    assert exit_code == 0
    assert captured["model"] == DEFAULT_MODEL
    assert isinstance(captured["planner"], dict)


def test_main_warns_for_legacy_prompt_mode(monkeypatch):
    from operate import cli

    test_console = Console(record=True, width=120, color_system=None)
    monkeypatch.setattr(cli, "console", test_console)
    monkeypatch.setattr(cli, "run_once", lambda _args: 0)

    exit_code = cli.main(["--prompt", "Open the form"])

    output = test_console.export_text()
    assert exit_code == 0
    assert "use `operate run` instead" in output


def test_parse_resilience_subcommand():
    args = parse_args(["resilience", "--limit", "5", "--pause-ms", "250"])
    assert args.command == "resilience"
    assert args.limit == 5
    assert args.pause_ms == 250
