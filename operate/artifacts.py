"""Artifact writing and structured event logging."""

from __future__ import annotations

import json
import re
from pathlib import Path

from operate.models import (
    BrowserSessionMetadata,
    RunArtifact,
    RunConfig,
    RunError,
    RunEvent,
    RunResult,
    utc_now,
)


class ArtifactLogger:
    def __init__(self, config: RunConfig, browser: BrowserSessionMetadata):
        self._config = config
        self._browser = browser
        self._started_at = utc_now()
        self._events: list[RunEvent] = []

    @property
    def started_at(self):
        return self._started_at

    @property
    def events(self) -> list[RunEvent]:
        return self._events

    def log(self, kind: str, message: str, data: dict | None = None) -> RunEvent:
        event = RunEvent(kind=kind, message=message, data=data or {})
        self._events.append(event)
        return event

    def preview_path(self) -> Path:
        artifact_dir = Path(self._config.artifact_dir)
        name = f"{self._started_at.strftime('%Y%m%d-%H%M%S')}-{_slugify(self._config.objective)}.json"
        return artifact_dir / name

    def write(self, result: RunResult, error: RunError | None = None) -> Path:
        finished_at = utc_now()
        artifact_dir = Path(self._config.artifact_dir)
        artifact_dir.mkdir(parents=True, exist_ok=True)
        path = self.preview_path()
        result.artifact_path = path
        artifact = RunArtifact(
            objective=self._config.objective,
            model=self._config.model,
            mode=self._config.mode,
            started_at=self._started_at,
            finished_at=finished_at,
            duration_ms=int((finished_at - self._started_at).total_seconds() * 1000),
            browser=self._browser,
            events=self._events,
            result=result,
            error=error,
        )
        path.write_text(json.dumps(artifact.model_dump(mode="json"), indent=2) + "\n")
        return path


def _slugify(value: str, max_length: int = 48) -> str:
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = value.strip("-") or "run"
    return value[:max_length].rstrip("-")
