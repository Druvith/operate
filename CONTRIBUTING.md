# Contributing

## Setup

```bash
uv sync --group dev
uv run playwright install chromium
source .venv/bin/activate
```

Set `GEMINI_API_KEY` in your shell or a local `.env` file before running the real planner.

## Daily Commands

```bash
operate doctor
operate smoke
pytest -q
pytest -m live --run-live
```

## Workflow

1. Create a branch from `main`.
2. Keep changes scoped to the browser-first Gemini runtime.
3. Add or update tests with every behavioral change.
4. Run `pytest -q` before opening a PR.
5. If you touched the live browser flow, mention whether `operate smoke` or `pytest -m live --run-live` was exercised.

## Project Rules

- The supported runtime is Gemini + Playwright only.
- Do not reintroduce OCR, PyAutoGUI desktop clicking, voice mode, or the deleted API/Docker stack without an explicit product decision.
- Prefer deterministic DOM assertions in tests over screenshots.
- Keep CLI output structured and artifact-backed.
