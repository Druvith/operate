"""Typed models shared across the CLI, agent, and tests."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class RunMode(str, Enum):
    RUN = "run"
    CHAT = "chat"
    SMOKE = "smoke"


class RunStatus(str, Enum):
    SUCCESS = "success"
    FAILURE = "failure"
    CANCELLED = "cancelled"


class ErrorCategory(str, Enum):
    CONFIG = "config"
    MODEL = "model"
    BROWSER = "browser"
    VALIDATION = "validation"
    INTERNAL = "internal"
    USER = "user"


class DecisionAction(str, Enum):
    NAVIGATE = "navigate"
    CLICK = "click"
    TYPE = "type"
    PRESS = "press"
    WAIT_FOR_TEXT = "wait_for_text"
    WAIT_FOR_URL = "wait_for_url_contains"
    FINISH = "finish"


class BrowserElement(BaseModel):
    model_config = ConfigDict(extra="ignore")

    element_id: str
    tag: str
    role: str
    name: str
    selector: str
    input_type: str | None = None
    placeholder: str | None = None
    value: str | None = None
    disabled: bool = False


class BrowserSnapshot(BaseModel):
    url: str
    title: str
    text_excerpt: str = ""
    elements: list[BrowserElement] = Field(default_factory=list)


class PlannerRequest(BaseModel):
    objective: str
    step_index: int
    max_steps: int
    current_url: str
    snapshot: BrowserSnapshot
    recent_events: list[dict[str, Any]] = Field(default_factory=list)


class PlannerDecision(BaseModel):
    rationale: str = Field(min_length=1, max_length=240)
    action: DecisionAction
    url: str | None = None
    element_id: str | None = None
    text: str | None = None
    key: str | None = None
    clear_first: bool = True
    timeout_ms: int | None = 5_000
    summary: str | None = None

    @model_validator(mode="after")
    def validate_action_payload(self) -> "PlannerDecision":
        if self.action == DecisionAction.NAVIGATE and not self.url:
            raise ValueError("navigate actions require url")
        if self.action in {DecisionAction.CLICK, DecisionAction.TYPE} and not self.element_id:
            raise ValueError(f"{self.action.value} actions require element_id")
        if self.action == DecisionAction.TYPE and self.text is None:
            raise ValueError("type actions require text")
        if self.action == DecisionAction.PRESS and not self.key:
            raise ValueError("press actions require key")
        if self.action == DecisionAction.WAIT_FOR_TEXT and self.text is None:
            raise ValueError("wait_for_text actions require text")
        if self.action == DecisionAction.WAIT_FOR_URL and self.text is None:
            raise ValueError("wait_for_url_contains actions require text")
        if self.action in {DecisionAction.WAIT_FOR_TEXT, DecisionAction.WAIT_FOR_URL} and self.timeout_ms is None:
            raise ValueError(f"{self.action.value} actions require timeout_ms")
        if self.action == DecisionAction.FINISH and not self.summary:
            raise ValueError("finish actions require summary")
        return self


class BrowserSessionMetadata(BaseModel):
    browser: str = "chromium"
    profile_dir: str
    headless: bool
    fresh_profile: bool
    isolated: bool


class RunEvent(BaseModel):
    timestamp: datetime = Field(default_factory=utc_now)
    kind: str
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


class RunError(BaseModel):
    category: ErrorCategory
    message: str
    hint: str | None = None
    debug_message: str | None = None


class RunResult(BaseModel):
    status: RunStatus
    summary: str
    final_url: str
    final_title: str
    step_count: int
    retry_count: int
    artifact_path: Path | None = None
    error: RunError | None = None


class RunArtifact(BaseModel):
    objective: str
    model: str
    mode: RunMode
    started_at: datetime
    finished_at: datetime
    duration_ms: int
    browser: BrowserSessionMetadata
    events: list[RunEvent]
    result: RunResult
    error: RunError | None = None


class RunConfig(BaseModel):
    objective: str
    mode: RunMode
    model: str
    headless: bool = False
    fresh: bool = False
    isolated: bool = False
    cleanup_profile: bool = False
    hold_open: bool = False
    profile_dir: Path
    artifact_dir: Path
    max_steps: int = 12
    timeout_ms: int = 7_500
