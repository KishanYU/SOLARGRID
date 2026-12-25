"""Application exceptions and frontend-compatible error payloads."""

from typing import Any


class AppException(Exception):
    """Structured API error matching the frontend getApiErrorMessage contract."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


class BadRequestError(AppException):
    def __init__(self, message: str, code: str = "BAD_REQUEST", details: dict[str, Any] | None = None):
        super().__init__(400, code, message, details)


class UnauthorizedError(AppException):
    def __init__(self, message: str = "Authentication required", code: str = "UNAUTHORIZED"):
        super().__init__(401, code, message)


class ForbiddenError(AppException):
    def __init__(self, message: str = "You do not have permission to perform this action", code: str = "FORBIDDEN"):
        super().__init__(403, code, message)


class NotFoundError(AppException):
    def __init__(self, message: str = "Resource not found", code: str = "NOT_FOUND"):
        super().__init__(404, code, message)


class ConflictError(AppException):
    def __init__(self, message: str, code: str = "CONFLICT", details: dict[str, Any] | None = None):
        super().__init__(409, code, message, details)


class RateLimitError(AppException):
    def __init__(self, message: str = "Too many login attempts. Please try again later."):
        super().__init__(429, "RATE_LIMITED", message)


def build_error_payload(
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return error payload shaped for frontend error.response.data.error.*"""
    error_body: dict[str, Any] = {
        "code": code,
        "message": message,
    }
    if details is not None:
        error_body["details"] = details
    return {
        "success": False,
        "error": error_body,
    }
