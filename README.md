# Self-Operating Computer

> A Gemini-powered browser agent with a polished CLI, managed Chromium runtime, and deterministic local test harness.

## What Changed

This refactor narrows the project to a **browser-first workflow**:

- Gemini-only runtime
- Playwright-managed Chromium
- Rich-powered CLI
- Structured JSON artifacts for every run
- Deterministic pytest coverage for browser flows

The old OCR, desktop-click automation, FastAPI server, Docker headless mode, voice input, YOLO labeling, and quiz/database tooling are intentionally removed.

## Runtime Model

The agent now works by combining:

1. a structured browser snapshot from Playwright
2. a Gemini planner that returns one validated JSON action per turn
3. a browser executor that performs the action and refreshes the snapshot
4. an artifact logger that records the run as JSON

This keeps the control loop much smaller and more reliable than the previous screenshot/OCR path.

## Install

```bash
python -m pip install -e .[dev]
python -m playwright install chromium
```

Set your Gemini key in the shell or a local `.env` file:

```bash
GEMINI_API_KEY=your_key_here
```

Supported runtime models:

- `gemini-3-flash-preview` (default)
- `gemini-2.5-computer-use-preview`

## CLI

Run one objective:

```bash
operate run "Open example.com and summarize the landing page"
```

Open chat mode:

```bash
operate chat
```

Inspect the environment:

```bash
operate doctor
```

Run the deterministic smoke check:

```bash
operate smoke
```

Useful flags:

- `--model`
- `--fresh`
- `--headless`
- `--profile-dir`
- `--artifact-dir`
- `--max-steps`
- `--timeout-ms`

Legacy top-level usage such as `operate --prompt ...` still works for one transition cycle and prints a deprecation warning.

## Environment Variables

- `GEMINI_API_KEY`
- `OPERATE_MODEL`
- `OPERATE_PROFILE_DIR`
- `OPERATE_ARTIFACT_DIR`

## Artifacts

Every run writes a JSON artifact under `~/.operate/artifacts` by default. Each artifact includes:

- objective
- model
- mode
- browser metadata
- ordered event stream
- final result
- failure category when applicable

## Testing

Default test run:

```bash
pytest -q
```

Run only non-live tests explicitly:

```bash
pytest -m "not live"
```

Run the macOS live smoke:

```bash
pytest -m live --run-live
```

The integration tests use a local fixture site served during pytest and assert browser state with Playwright, not screenshots or OCR.

## Repository Layout

- `operate/cli.py`: command parsing and Rich UI
- `operate/config.py`: environment and model validation
- `operate/gemini_browser_agent.py`: planner, managed browser, smoke planner
- `operate/artifacts.py`: structured event and artifact writing
- `tests/`: deterministic unit and browser integration tests

## Platform Notes

This release is **macOS-first**. Browser automation is implemented with Playwright and still works well on many non-macOS setups, but the product target and live smoke coverage focus on macOS.
