from __future__ import annotations

import pytest

from operate.config import DEFAULT_MODEL, FALLBACK_MODEL, load_api_key_pool, load_settings
from operate.exceptions import ConfigError, ValidationError


def test_model_constants_reflect_new_primary_and_fallback():
    assert DEFAULT_MODEL == "gemini-3.1-flash-lite-preview"
    assert FALLBACK_MODEL == "gemini-3-flash-preview"


def test_load_settings_reads_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("operate.config.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    settings = load_settings(require_api_key=True)
    assert settings.gemini_api_key == "test-key"
    assert settings.model == DEFAULT_MODEL


def test_load_settings_accepts_fallback_model(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("operate.config.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    settings = load_settings(require_api_key=True, model_override=FALLBACK_MODEL)
    assert settings.model == FALLBACK_MODEL


def test_load_settings_requires_api_key(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("operate.config.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ConfigError) as exc_info:
        load_settings(require_api_key=True)
    assert str(exc_info.value) == "Gemini API key is not configured."
    assert exc_info.value.hint == "Set GEMINI_API_KEY in your shell or .env file."


def test_load_settings_rejects_unsupported_model(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("operate.config.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    with pytest.raises(ValidationError) as exc_info:
        load_settings(require_api_key=True, model_override="gemini-does-not-exist")
    assert str(exc_info.value) == "This Gemini model is not supported."
    assert exc_info.value.hint == "Use a supported model configured by Operate."


def test_load_settings_allows_invalid_model_when_validation_is_disabled(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("operate.config.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("OPERATE_MODEL", "gemini-does-not-exist")
    settings = load_settings(require_api_key=False, validate_model=False)
    assert settings.model == "gemini-does-not-exist"


def test_load_settings_marks_explicit_profile_root(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("operate.config.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("OPERATE_PROFILE_DIR", str(tmp_path / "custom-profile"))
    settings = load_settings(require_api_key=False)
    assert settings.profile_root == tmp_path / "custom-profile"
    assert settings.profile_root_explicit is True


def test_load_api_key_pool_reads_primary_and_fallback_keys(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("operate.config.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("GEMINI_API_KEY", "primary")
    monkeypatch.setenv("GEMINI_API_KEY_FALLBACK_1", "fallback-1")
    monkeypatch.setenv("GEMINI_API_KEY_FALLBACK_2", "fallback-2")

    assert load_api_key_pool(require_api_key=True) == [
        ("GEMINI_API_KEY", "primary"),
        ("GEMINI_API_KEY_FALLBACK_1", "fallback-1"),
        ("GEMINI_API_KEY_FALLBACK_2", "fallback-2"),
    ]
