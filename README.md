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

This project supports two setup modes. They are not interchangeable.

### Stable CLI Mode

Use this when you want the installed `operate` command to be the primary interface.

```bash
uv sync --no-editable --group dev
uv run playwright install chromium
source .venv/bin/activate
```

In this mode, the supported commands are:

```bash
operate --help
operate run "Open example.com and summarize the landing page"
pytest -q
```

### Editable Development Mode

Use this when you are actively changing the code and want imports to resolve directly to the working tree.

```bash
uv sync --group dev
uv run playwright install chromium
source .venv/bin/activate
```

In editable mode, the most reliable entrypoint is the module form:

```bash
python -m operate.main --help
python -m operate.main run "Open example.com and summarize the landing page"
pytest -q
```

Do not assume `operate ...` is guaranteed in editable mode on every environment.

If you prefer not to activate the environment, `uv run ...` remains a convenience wrapper.

Set your Gemini key in the shell or a local `.env` file:

```bash
GEMINI_API_KEY=your_key_here
```

Supported runtime models:

- `gemini-3-flash-preview` (default)
- `gemini-2.5-computer-use-preview`

## CLI

Preferred command shape:

```bash
operate run [flags] "your objective"
```

Examples:

```bash
operate run --model gemini-3-flash-preview "Open example.com"
operate run --profile-dir /tmp/operate-profile "Open example.com"
operate run --artifact-dir /tmp/operate-artifacts "Open example.com"
operate run --headless "Open example.com"
```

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

If you are in editable development mode, replace `operate ...` with `python -m operate.main ...` if the console script does not resolve correctly.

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

## Troubleshooting

### `operate --help` fails with `ModuleNotFoundError: No module named 'operate'`

This usually means you are in an editable environment where Python is not loading the editable `.pth` hook that exposes the local `operate` package to the console script.

Typical symptom:

```bash
operate --help
```

fails, but:

```bash
python -m operate.main --help
```

works from the repo root.

If that happens:

1. If you want the most reliable `operate ...` workflow, recreate the environment in stable CLI mode with `uv sync --no-editable --group dev`.
2. If you want editable development mode, use `python -m operate.main ...` as the supported entrypoint.

On macOS, this can be triggered when `.pth` files inside the virtualenv are marked hidden and CPython skips them during startup.

## Repository Layout

- `operate/cli.py`: command parsing and Rich UI
- `operate/config.py`: environment and model validation
- `operate/gemini_browser_agent.py`: planner, managed browser, smoke planner
- `operate/artifacts.py`: structured event and artifact writing
- `tests/`: deterministic unit and browser integration tests

## Platform Notes

This release is **macOS-first**. Browser automation is implemented with Playwright and still works well on many non-macOS setups, but the product target and live smoke coverage focus on macOS.
