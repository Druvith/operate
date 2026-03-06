"""Typed exceptions for the browser-first runtime."""

from __future__ import annotations

from operate.models import ErrorCategory


class OperateError(RuntimeError):
    """Base exception that carries a structured error category."""

    def __init__(
        self,
        category: ErrorCategory,
        message: str,
        *,
        hint: str | None = None,
        debug_message: str | None = None,
    ):
        super().__init__(message)
        self.category = category
        self.hint = hint
        self.debug_message = debug_message


class ConfigError(OperateError):
    def __init__(
        self,
        message: str,
        *,
        hint: str | None = None,
        debug_message: str | None = None,
    ):
        super().__init__(
            ErrorCategory.CONFIG,
            message,
            hint=hint,
            debug_message=debug_message,
        )


class ModelError(OperateError):
    def __init__(
        self,
        message: str,
        *,
        hint: str | None = None,
        debug_message: str | None = None,
    ):
        super().__init__(
            ErrorCategory.MODEL,
            message,
            hint=hint,
            debug_message=debug_message,
        )


class BrowserError(OperateError):
    def __init__(
        self,
        message: str,
        *,
        hint: str | None = None,
        debug_message: str | None = None,
    ):
        super().__init__(
            ErrorCategory.BROWSER,
            message,
            hint=hint,
            debug_message=debug_message,
        )


class ValidationError(OperateError):
    def __init__(
        self,
        message: str,
        *,
        hint: str | None = None,
        debug_message: str | None = None,
    ):
        super().__init__(
            ErrorCategory.VALIDATION,
            message,
            hint=hint,
            debug_message=debug_message,
        )
