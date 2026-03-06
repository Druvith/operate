from __future__ import annotations

import pytest

from operate.config import DEFAULT_MODEL, load_settings
from operate.exceptions import ConfigError, ValidationError


def test_load_settings_reads_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    settings = load_settings(require_api_key=True)
    assert settings.gemini_api_key == "test-key"
    assert settings.model == DEFAULT_MODEL


def test_load_settings_accepts_fallback_model(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    settings = load_settings(require_api_key=True, model_override="gemini-flash-lite-latest")
    assert settings.model == "gemini-flash-lite-latest"


def test_load_settings_requires_api_key(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ConfigError) as exc_info:
        load_settings(require_api_key=True)
    assert str(exc_info.value) == "Gemini API key is not configured."
    assert exc_info.value.hint == "Set GEMINI_API_KEY in your shell or .env file."


def test_load_settings_rejects_unsupported_model(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    with pytest.raises(ValidationError) as exc_info:
        load_settings(require_api_key=True, model_override="gemini-does-not-exist")
    assert str(exc_info.value) == "This Gemini model is not supported."
    assert exc_info.value.hint == "Use a supported model configured by Operate."
