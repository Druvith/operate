from __future__ import annotations

import argparse

from rich.console import Console

from operate.cli import _should_hold_open, parse_args
from operate.exceptions import ModelError
from operate.models import RunMode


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
