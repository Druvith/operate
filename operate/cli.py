"""Command-line interface for the browser-first runtime."""

from __future__ import annotations

import argparse
import platform
import sys
from importlib import resources
from pathlib import Path
from typing import Any

from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table
from rich.text import Text

from operate.config import DEFAULT_MODEL, doctor_checks, load_settings
from operate.exceptions import OperateError
from operate.gemini_browser_agent import (
    GeminiBrowserPlanner,
    build_smoke_planner,
    execute_run,
    prepare_profile_dir,
)
from operate.models import BrowserSessionMetadata, PlannerDecision, RunConfig, RunMode
from operate.resilience import default_scenario_path, run_resilience_batch

console = Console()
COMMANDS = {"run", "chat", "doctor", "smoke", "resilience"}


class RichRunObserver:
    def __init__(self, console: Console):
        self._console = console
        self._live: Live | None = None
        self._state: dict[str, Any] = {}

    def on_start(self, config: RunConfig, browser: BrowserSessionMetadata) -> None:
        self._state.update(
            config=config,
            browser=browser,
            step_index=0,
            retry_count=0,
            snapshot=None,
            events=[],
            decision=None,
        )
        self._live = Live(self._render(), console=self._console, refresh_per_second=8)
        self._live.start()

    def on_update(
        self,
        *,
        step_index: int,
        retry_count: int,
        snapshot,
        events,
        decision: PlannerDecision | None,
    ) -> None:
        self._state.update(
            step_index=step_index,
            retry_count=retry_count,
            snapshot=snapshot,
            events=events[-6:],
            decision=decision,
        )
        if self._live is not None:
            self._live.update(self._render(), refresh=True)

    def on_finish(self, result) -> None:
        if self._live is not None:
            self._live.update(self._render(result=result), refresh=True)
            self._live.stop()
            self._live = None
        style = "green" if result.status.value == "success" else "red"
        self._console.print(
            Panel.fit(
                f"[bold]{result.status.value.upper()}[/bold]\n{result.summary}\nArtifact: {result.artifact_path}",
                border_style=style,
                title="Run Result",
            )
        )

    def _render(self, result=None):
        config: RunConfig = self._state["config"]
        browser: BrowserSessionMetadata = self._state["browser"]
        snapshot = self._state.get("snapshot")
        decision = self._state.get("decision")
        events = self._state.get("events", [])
        header = Table.grid(expand=True)
        header.add_column()
        header.add_column()
        header.add_row(
            f"[bold cyan]Model[/bold cyan]: {config.model}",
            f"[bold cyan]Mode[/bold cyan]: {config.mode.value}",
        )
        header.add_row(
            f"[bold cyan]Profile[/bold cyan]: {browser.profile_dir}",
            f"[bold cyan]Headless[/bold cyan]: {browser.headless}",
        )

        status = Table.grid(expand=True)
        status.add_column()
        status.add_column()
        status.add_row(
            f"Step: {self._state.get('step_index', 0)} / {config.max_steps}",
            f"Retries: {self._state.get('retry_count', 0)}",
        )
        if decision is not None:
            status.add_row(
                f"Action: {decision.action.value}",
                f"Rationale: {decision.rationale}",
            )
        elif result is not None:
            status.add_row("Action: complete", f"Summary: {result.summary}")

        snapshot_body = "Browser not started yet."
        if snapshot is not None:
            element_lines = [
                f"{element.element_id}: {element.role} -> {element.name}"
                for element in snapshot.elements[:6]
            ]
            snapshot_body = (
                f"URL: {snapshot.url}\n"
                f"Title: {snapshot.title}\n\n"
                f"Visible elements:\n" + ("\n".join(element_lines) or "(none)")
            )

        event_lines = [f"{item['kind']}: {item['message']}" for item in events] or ["No events yet."]

        return Group(
            Panel(header, title="Operate", border_style="cyan"),
            Panel(Text(config.objective), title="Objective", border_style="magenta"),
            Panel(status, title="Status", border_style="green"),
            Panel(snapshot_body, title="Browser", border_style="blue"),
            Panel("\n".join(event_lines), title="Recent Events", border_style="yellow"),
        )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or [])
    try:
        if getattr(args, "legacy_mode", False):
            console.print(
                "[yellow]Deprecated:[/yellow] use `operate run` instead of the legacy top-level flags."
            )
        if args.command == "doctor":
            return run_doctor(args)
        if args.command == "smoke":
            return run_smoke(args)
        if args.command == "resilience":
            return run_resilience(args)
        if args.command == "chat":
            return run_chat(args)
        return run_once(args)
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted.[/yellow]")
        return 130
    except OperateError as exc:
        console.print(f"[red]{exc.category.value}[/red]: {exc}")
        if exc.hint:
            console.print(f"[yellow]Hint:[/yellow] {exc.hint}")
        return 1


def parse_args(argv: list[str]) -> argparse.Namespace:
    if argv and argv[0] in {"-h", "--help"}:
        parser = build_parser()
        return parser.parse_args(argv)
    if not argv or argv[0] not in COMMANDS:
        return _parse_legacy_args(argv)
    parser = build_parser()
    return parser.parse_args(argv)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="operate",
        description="Gemini-powered browser agent for managed Chromium workflows.",
        epilog=(
            "Examples:\n"
            "  operate run --model gemini-3.1-flash-lite-preview \"Open example.com\"\n"
            "  operate run --profile-dir /tmp/operate-profile \"Open example.com\"\n"
            "  operate chat --model gemini-3.1-flash-lite-preview\n"
            "  operate doctor --profile-dir /tmp/operate-profile\n"
            "  operate smoke --headed"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Run one browser objective.")
    _add_common_run_arguments(run_parser)
    run_parser.add_argument("objective", nargs="?", help="Objective to complete.")

    chat_parser = subparsers.add_parser("chat", help="Interactive objective loop.")
    _add_common_run_arguments(chat_parser)

    doctor_parser = subparsers.add_parser("doctor", help="Inspect the local runtime setup.")
    doctor_parser.add_argument("--model", default=None)
    doctor_parser.add_argument("--profile-dir", default=None)
    doctor_parser.add_argument("--artifact-dir", default=None)

    smoke_parser = subparsers.add_parser("smoke", help="Run a deterministic local smoke test.")
    smoke_parser.add_argument("--headed", action="store_true", help="Show Chromium during the smoke run.")
    smoke_parser.add_argument("--profile-dir", default=None)
    smoke_parser.add_argument("--artifact-dir", default=None)
    smoke_parser.add_argument("--timeout-ms", type=int, default=7_500)

    resilience_parser = subparsers.add_parser("resilience", help="Run a live batch resilience harness.")
    resilience_parser.add_argument("--model", default=None)
    resilience_parser.add_argument("--profile-dir", default=None)
    resilience_parser.add_argument("--artifact-dir", default=None)
    resilience_parser.add_argument("--scenario-file", default=None)
    resilience_parser.add_argument("--limit", type=int, default=None)
    resilience_parser.add_argument("--pause-ms", type=int, default=1_000)
    resilience_parser.add_argument("--max-steps", type=int, default=12)
    resilience_parser.add_argument("--timeout-ms", type=int, default=7_500)
    resilience_parser.add_argument("--headed", action="store_true", help="Show Chromium during batch runs.")

    return parser


def _parse_legacy_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        add_help=True,
        description="Deprecated compatibility mode for legacy top-level flags. Prefer `operate run ...`.",
    )
    parser.add_argument("-m", "--model", default=None, help="Deprecated. Use `operate run --model ...`.")
    parser.add_argument("--prompt", default=None, help="Deprecated. Use `operate run \"...\"`.")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--fresh", action="store_true", help="Deprecated. Use `operate run --fresh ...`.")
    parser.add_argument("--headless", action="store_true", help="Deprecated. Use `operate run --headless ...`.")
    parser.add_argument("--profile-dir", default=None, help="Deprecated. Use `operate run --profile-dir ...`.")
    parser.add_argument("--artifact-dir", default=None, help="Deprecated. Use `operate run --artifact-dir ...`.")
    parser.add_argument("--max-steps", type=int, default=12, help="Deprecated. Use `operate run --max-steps ...`.")
    parser.add_argument("--timeout-ms", type=int, default=7_500, help="Deprecated. Use `operate run --timeout-ms ...`.")
    args = parser.parse_args(argv)
    args.command = "run"
    args.objective = args.prompt
    args.legacy_mode = True
    return args


def _add_common_run_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--model", default=None)
    parser.add_argument("--fresh", action="store_true", help="Use a temporary clean browser profile.")
    parser.add_argument("--headless", action="store_true", help="Run Chromium headlessly.")
    parser.add_argument("--profile-dir", default=None)
    parser.add_argument("--artifact-dir", default=None)
    parser.add_argument("--max-steps", type=int, default=12)
    parser.add_argument("--timeout-ms", type=int, default=7_500)


def run_once(args: argparse.Namespace) -> int:
    objective = args.objective or Prompt.ask("Objective")
    settings = load_settings(
        require_api_key=True,
        model_override=args.model,
        profile_root_override=args.profile_dir,
        artifact_dir_override=args.artifact_dir,
        max_steps_override=args.max_steps,
        timeout_ms_override=args.timeout_ms,
    )
    profile_dir, cleanup_profile = prepare_profile_dir(
        profile_root=settings.profile_root,
        profile_root_explicit=settings.profile_root_explicit,
        fresh=args.fresh,
        isolated=False,
    )
    config = RunConfig(
        objective=objective,
        mode=RunMode.RUN,
        model=settings.model,
        headless=args.headless,
        fresh=args.fresh,
        isolated=False,
        cleanup_profile=cleanup_profile,
        hold_open=_should_hold_open(RunMode.RUN, args.headless),
        profile_dir=profile_dir,
        artifact_dir=settings.artifact_dir,
        max_steps=settings.max_steps,
        timeout_ms=settings.timeout_ms,
    )
    planner = GeminiBrowserPlanner(
        api_key=settings.gemini_api_key or "",
        model=settings.model,
    )
    observer = RichRunObserver(console)
    result = execute_run(config=config, planner=planner, observer=observer)
    return 0 if result.status.value == "success" else 1


def run_chat(args: argparse.Namespace) -> int:
    settings = load_settings(
        require_api_key=True,
        model_override=args.model,
        profile_root_override=args.profile_dir,
        artifact_dir_override=args.artifact_dir,
        max_steps_override=args.max_steps,
        timeout_ms_override=args.timeout_ms,
    )
    profile_dir, cleanup_profile = prepare_profile_dir(
        profile_root=settings.profile_root,
        profile_root_explicit=settings.profile_root_explicit,
        fresh=args.fresh,
        isolated=False,
    )
    console.print("[bold cyan]Chat mode[/bold cyan]. Type `exit` or submit an empty line to stop.")
    exit_code = 0
    while True:
        objective = Prompt.ask("Objective", default="").strip()
        if not objective or objective.lower() in {"exit", "quit"}:
            break
        config = RunConfig(
            objective=objective,
            mode=RunMode.CHAT,
            model=settings.model,
            headless=args.headless,
            fresh=args.fresh,
            isolated=False,
            cleanup_profile=cleanup_profile,
            hold_open=False,
            profile_dir=profile_dir,
            artifact_dir=settings.artifact_dir,
            max_steps=settings.max_steps,
            timeout_ms=settings.timeout_ms,
        )
        planner = GeminiBrowserPlanner(
            api_key=settings.gemini_api_key or "",
            model=settings.model,
        )
        observer = RichRunObserver(console)
        result = execute_run(config=config, planner=planner, observer=observer)
        if result.status.value != "success":
            exit_code = 1
    return exit_code


def run_smoke(args: argparse.Namespace) -> int:
    settings = load_settings(
        require_api_key=False,
        model_override=DEFAULT_MODEL,
        profile_root_override=args.profile_dir,
        artifact_dir_override=args.artifact_dir,
        timeout_ms_override=args.timeout_ms,
    )
    profile_dir, cleanup_profile = prepare_profile_dir(
        profile_root=settings.profile_root,
        profile_root_explicit=settings.profile_root_explicit,
        fresh=True,
        isolated=True,
    )
    smoke_path = resources.files("operate").joinpath("fixtures", "smoke.html")
    config = RunConfig(
        objective="Open the packaged smoke page and complete the form.",
        mode=RunMode.SMOKE,
        model=settings.model,
        headless=not args.headed,
        fresh=True,
        isolated=True,
        cleanup_profile=cleanup_profile,
        hold_open=False,
        profile_dir=profile_dir,
        artifact_dir=settings.artifact_dir,
        max_steps=8,
        timeout_ms=settings.timeout_ms,
    )
    observer = RichRunObserver(console)
    result = execute_run(
        config=config,
        planner=build_smoke_planner(smoke_path.resolve().as_uri()),
        observer=observer,
    )
    return 0 if result.status.value == "success" else 1


def run_doctor(args: argparse.Namespace) -> int:
    settings = load_settings(
        require_api_key=False,
        model_override=args.model,
        profile_root_override=args.profile_dir,
        artifact_dir_override=args.artifact_dir,
        validate_model=False,
    )
    table = Table(title="Operate Doctor")
    table.add_column("Check")
    table.add_column("Status")
    table.add_column("Detail")
    for name, (ok, detail) in doctor_checks(settings).items():
        table.add_row(name, "[green]ok[/green]" if ok else "[yellow]warn[/yellow]", detail)

    chromium_ok, chromium_detail = _check_playwright_browser()
    table.add_row(
        "chromium",
        "[green]ok[/green]" if chromium_ok else "[red]missing[/red]",
        chromium_detail,
    )
    console.print(table)
    if platform.system() != "Darwin":
        console.print("[yellow]macOS-first warning:[/yellow] non-macOS platforms are best effort in this release.")
    return 0 if chromium_ok else 1


def run_resilience(args: argparse.Namespace) -> int:
    settings = load_settings(
        require_api_key=True,
        model_override=args.model,
        profile_root_override=args.profile_dir,
        artifact_dir_override=args.artifact_dir,
        max_steps_override=args.max_steps,
        timeout_ms_override=args.timeout_ms,
    )
    summary = run_resilience_batch(
        model=settings.model,
        artifact_root=settings.artifact_dir,
        profile_root=settings.profile_root,
        scenario_path=Path(args.scenario_file) if args.scenario_file else default_scenario_path(),
        headless=not args.headed,
        max_steps=settings.max_steps,
        timeout_ms=settings.timeout_ms,
        pause_ms=args.pause_ms,
        limit=args.limit,
    )
    table = Table(title="Operate Resilience")
    table.add_column("Metric")
    table.add_column("Value")
    table.add_row("Batch", summary.batch_id)
    table.add_row("Runs", str(summary.run_count))
    table.add_row("Successes", str(summary.success_count))
    table.add_row("Failures", str(summary.failure_count))
    table.add_row("Flaky scenarios", str(summary.flaky_count))
    table.add_row("Manifest", summary.manifest_path)
    table.add_row("Markdown summary", summary.summary_markdown_path)
    table.add_row("JSON summary", summary.summary_json_path)
    console.print(table)
    return 0 if summary.failure_count == 0 else 1


def _check_playwright_browser() -> tuple[bool, str]:
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            browser.close()
        return True, "Chromium launched successfully."
    except Exception as exc:  # pragma: no cover - depends on host browser install
        return False, f"Chromium launch failed: {exc}"


def _should_hold_open(mode: RunMode, headless: bool) -> bool:
    return mode == RunMode.RUN and not headless and sys.stdin.isatty()
