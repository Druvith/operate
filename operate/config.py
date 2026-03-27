"""Runtime configuration helpers."""

from __future__ import annotations

import platform
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

from operate.exceptions import ConfigError, ValidationError

DEFAULT_MODEL = "gemini-3.1-flash-lite-preview"
FALLBACK_MODEL = "gemini-3-flash-preview"
API_KEY_ENV_VARS = (
    "GEMINI_API_KEY",
    "GEMINI_API_KEY_FALLBACK_1",
    "GEMINI_API_KEY_FALLBACK_2",
)
SUPPORTED_MODELS = (
    DEFAULT_MODEL,
    FALLBACK_MODEL,
    "gemini-3-flash-preview",
    "gemini-flash-latest",
    "gemini-pro-latest",
)


def _default_profile_root() -> Path:
    return Path.home() / ".operate" / "profiles"


def _default_artifact_dir() -> Path:
    return Path.home() / ".operate" / "artifacts"


class RuntimeSettings(BaseModel):
    gemini_api_key: str | None = None
    model: str = DEFAULT_MODEL
    profile_root: Path = Field(default_factory=_default_profile_root)
    profile_root_explicit: bool = False
    artifact_dir: Path = Field(default_factory=_default_artifact_dir)
    max_steps: int = 12
    timeout_ms: int = 7_500
    platform_name: str = Field(default_factory=platform.system)

    @field_validator("max_steps")
    @classmethod
    def validate_max_steps(cls, value: int) -> int:
        if value < 1:
            raise ValidationError("max_steps must be at least 1.")
        return value

    @field_validator("timeout_ms")
    @classmethod
    def validate_timeout_ms(cls, value: int) -> int:
        if value < 250:
            raise ValidationError("timeout_ms must be at least 250.")
        return value


def load_settings(
    *,
    require_api_key: bool,
    model_override: str | None = None,
    profile_root_override: str | None = None,
    artifact_dir_override: str | None = None,
    max_steps_override: int | None = None,
    timeout_ms_override: int | None = None,
    validate_model: bool = True,
) -> RuntimeSettings:
    load_dotenv()
    env_model = _coalesce_env("OPERATE_MODEL")
    env_profile_root = _coalesce_env("OPERATE_PROFILE_DIR")
    model = model_override or env_model or DEFAULT_MODEL
    if validate_model:
        validate_model_name(model)
    settings = RuntimeSettings(
        gemini_api_key=_coalesce_env("GEMINI_API_KEY"),
        model=model,
        profile_root=Path(profile_root_override or env_profile_root or _default_profile_root()),
        profile_root_explicit=bool(profile_root_override or env_profile_root),
        artifact_dir=Path(artifact_dir_override or _coalesce_env("OPERATE_ARTIFACT_DIR") or _default_artifact_dir()),
        max_steps=12 if max_steps_override is None else max_steps_override,
        timeout_ms=7_500 if timeout_ms_override is None else timeout_ms_override,
    )
    if require_api_key and not settings.gemini_api_key:
        raise ConfigError(
            "Gemini API key is not configured.",
            hint="Set GEMINI_API_KEY in your shell or .env file.",
        )
    return settings


def doctor_checks(settings: RuntimeSettings) -> dict[str, tuple[bool, str]]:
    checks: dict[str, tuple[bool, str]] = {}
    checks["platform"] = (
        settings.platform_name == "Darwin",
        f"Detected platform: {settings.platform_name}",
    )
    checks["gemini_api_key"] = (
        bool(settings.gemini_api_key),
        "GEMINI_API_KEY is configured" if settings.gemini_api_key else "GEMINI_API_KEY is missing",
    )
    checks["model"] = (
        settings.model in SUPPORTED_MODELS,
        f"Configured model: {settings.model}",
    )
    checks["profile_root"] = (
        True,
        f"Profile root: {settings.profile_root}",
    )
    checks["artifact_dir"] = (
        True,
        f"Artifact directory: {settings.artifact_dir}",
    )
    return checks


def load_api_key_pool(*, require_api_key: bool) -> list[tuple[str, str]]:
    load_dotenv()
    keys: list[tuple[str, str]] = []
    for key_name in API_KEY_ENV_VARS:
        value = _coalesce_env(key_name)
        if value:
            keys.append((key_name, value))
    if require_api_key and not keys:
        raise ConfigError(
            "Gemini API key is not configured.",
            hint="Set GEMINI_API_KEY in your shell or .env file.",
        )
    return keys


def validate_model_name(value: str) -> str:
    if value not in SUPPORTED_MODELS:
        supported = ", ".join(SUPPORTED_MODELS)
        raise ValidationError(
            "This Gemini model is not supported.",
            hint="Use a supported model configured by Operate.",
            debug_message=(
                f"Unsupported Gemini model '{value}'. Supported values: {supported}."
            ),
        )
    return value


def _coalesce_env(key: str) -> str | None:
    value = __import__("os").environ.get(key)
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None
