# Self-Operating Computer Agent Guide

## Build, Test, and Run
- Run the CLI: `operate` or `python -m operate.main`
- Install dependencies: `uv sync --group dev`
- Activate the environment for the main workflow: `source .venv/bin/activate`
- Install Chromium: `uv run playwright install chromium`
- Run deterministic tests: `pytest -q`
- Run live smoke only: `pytest -m live --run-live`
- Check the local environment: `operate doctor`
- Run the packaged smoke flow: `operate smoke`

## Architecture
- Entry point: `operate/main.py` -> `operate/cli.py`
- Core runtime: `operate/gemini_browser_agent.py`
- Config and model allowlist: `operate/config.py`
- Typed runtime models: `operate/models.py`
- Structured artifact writing: `operate/artifacts.py`
- Packaged smoke fixture: `operate/fixtures/smoke.html`

## Product Shape
- Gemini-only browser agent
- Playwright-managed Chromium session
- Rich CLI with live run panels
- JSON artifact output for every run
- Browser-first deterministic test strategy

## Code Style
- Keep runtime logic small and typed
- Prefer deterministic browser snapshots over screenshots or OCR
- Prefer structured exceptions over free-form error strings
- Add tests in `tests/`; do not put new pytest files in scratch directories
