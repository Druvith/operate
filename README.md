# Operate

> A browser agent built for control, not theater.

## What Operate Is

Operate is a browser-first runtime that keeps the agent loop small:
inspect the page, choose one action, execute it, record the result.

It is designed to be precise, inspectable, and easy to debug:

- Gemini-only planning
- Playwright-managed Chromium
- One validated JSON action per turn
- Structured JSON artifacts for every run
- Deterministic pytest coverage around the browser loop

Operate is not a general desktop agent. It focuses on the browser and keeps the runtime narrow on purpose.

## Why It Exists

Most agent demos optimize for spectacle: screenshots, vague planning, broad claims, and behavior that is hard to inspect when it fails.

Operate takes the opposite approach. The runtime is intentionally small enough to understand, the action space is typed, and every run leaves behind an artifact you can inspect afterward.

## How It Works

Each run follows the same small control loop:

1. Capture a structured browser snapshot from Playwright.
2. Send the snapshot, objective, and recent events to Gemini.
3. Receive exactly one validated action.
4. Execute the action in Chromium.
5. Refresh the snapshot and repeat until the agent finishes or fails.

This design favors control over illusion. The runtime stays small, failures are easier to reason about, and the browser loop is testable without pretending to be a full desktop operating agent.

## Platform

This release is macOS-first.

Playwright still works on many non-macOS setups, but Operate is optimized and smoke-tested around the macOS workflow. Treat other platforms as best-effort unless you verify them yourself.

## Quick Start

Use this path if you want the standard `operate` workflow with the fewest surprises.

```bash
uv sync --no-editable --group dev
uv run playwright install chromium
source .venv/bin/activate
export GEMINI_API_KEY=your_key_here
operate run "Open example.com and summarize the landing page"
```

If you prefer a local `.env` file instead of exporting the key in your shell:

```bash
GEMINI_API_KEY=your_key_here
```

## Development Setup

Use editable mode when you are changing the runtime itself and want imports to resolve directly to the working tree.

```bash
uv sync --group dev
uv run playwright install chromium
source .venv/bin/activate
python -m operate.main run "Open example.com and summarize the landing page"
```

In editable mode, `python -m operate.main ...` is the reliable path.
Do not build your workflow around `operate ...` always resolving correctly in editable environments.

If you do not want to activate the environment, `uv run ...` also works as a wrapper.

## CLI

Operate exposes four surfaces:

```bash
operate run [flags] "your objective"
operate chat
operate doctor
operate smoke
```

`run` is the main path. It opens the browser loop for a single objective.
`chat` repeats that loop interactively across multiple objectives.
`doctor` checks the local runtime shape without pretending everything is valid.
`smoke` exercises the packaged fixture with a deterministic scripted planner.

The flags that matter most in practice are:

- `--model`
- `--fresh`
- `--headless`
- `--profile-dir`
- `--artifact-dir`
- `--max-steps`
- `--timeout-ms`

Examples:

```bash
operate run --model gemini-3.1-flash-lite-preview "Open example.com"
operate run --profile-dir /tmp/operate-profile "Open example.com"
operate run --artifact-dir /tmp/operate-artifacts "Open example.com"
operate run --headless "Open example.com"
```

Legacy top-level usage such as `operate --prompt ...` still works temporarily and prints a deprecation warning. The real interface is `operate run ...`.

If you are working in editable mode and the console script fails, replace `operate ...` with `python -m operate.main ...`.

## Configuration

Operate resolves runtime settings in a predictable order:

1. explicit CLI or function override
2. environment variable
3. built-in default

Environment variables:

- `GEMINI_API_KEY`: required for `run` and `chat`
- `OPERATE_MODEL`: optional runtime model override
- `OPERATE_PROFILE_DIR`: optional browser profile root
- `OPERATE_ARTIFACT_DIR`: optional artifact directory

Built-in defaults:

- profiles: `~/.operate/profiles`
- artifacts: `~/.operate/artifacts`
- model: `gemini-3.1-flash-lite-preview`

Supported runtime models:

- `gemini-3.1-flash-lite-preview`
- `gemini-3-flash-preview`
- `gemini-flash-latest`
- `gemini-pro-latest`

Operational notes:

- `operate smoke` does not require a Gemini API key.
- `operate doctor` reports invalid model configuration instead of aborting on it.

## Artifacts

Every run writes a JSON artifact under `~/.operate/artifacts` by default.

Each artifact includes:

- objective
- model
- mode
- browser metadata
- ordered event stream
- final result
- structured error details when a run fails

Artifacts are not an afterthought. They are the main record of what the planner saw, what it decided, and how the browser state changed over time.

## Testing

Operate is tested around the browser loop, not around screenshots or hand-wavy demos.

Run the default suite:

```bash
pytest -q
```

Run only deterministic, non-live tests:

```bash
pytest -m "not live" -q
```

Run the macOS live smoke test:

```bash
pytest -m live --run-live
```

The integration suite uses a local fixture site served during pytest and asserts browser state with Playwright. The goal is to prove the loop is stable and inspectable, not to simulate arbitrary desktop behavior.

## Troubleshooting

### `operate --help` fails with `ModuleNotFoundError: No module named 'operate'`

This usually means you are in an editable environment where the console script is not resolving the working tree correctly.

Typical symptom:

```bash
operate --help
```

fails, but:

```bash
python -m operate.main --help
```

works from the repo root.

Use one of these fixes:

1. For the most reliable `operate ...` workflow, recreate the environment in non-editable mode with `uv sync --no-editable --group dev`.
2. For editable development, use `python -m operate.main ...` as the supported entrypoint.

On macOS, one trigger for this is hidden `.pth` files inside the virtualenv being skipped during Python startup.

If you are actively developing Operate, default to `python -m operate.main ...` and treat the console script as a packaging convenience rather than the ground truth.

## Repository Layout

- `operate/cli.py`: command dispatch and the live terminal view of a run
- `operate/config.py`: model allowlist, env loading, and runtime defaults
- `operate/gemini_browser_agent.py`: the browser loop itself: snapshot, plan, execute, repeat
- `operate/artifacts.py`: structured event logging and final run artifacts
- `operate/models.py`: typed contracts for planner actions, browser state, and run results
- `tests/`: unit, contract, and deterministic browser-loop coverage
