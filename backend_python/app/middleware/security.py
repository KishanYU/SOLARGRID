"""Origin validation and double-submit CSRF protection middleware."""

import hmac
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings
from app.utils.exceptions import build_error_payload

_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_CSRF_EXEMPT_PATHS = frozenset({"/api/auth/login"})


def _extract_origin(url_value: str) -> str | None:
    parsed = urlparse(url_value.strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


class CsrfAndOriginMiddleware(BaseHTTPMiddleware):
    """Enforces origin checks and XSRF-TOKEN / X-XSRF-TOKEN double-submit validation."""

    async def dispatch(self, request: Request, call_next):
        method = request.method.upper()
        path = request.url.path.rstrip("/") or "/"

        if method not in _STATE_CHANGING_METHODS or not path.startswith("/api"):
            return await call_next(request)

        settings = get_settings()
        allowed_origins = {origin.lower() for origin in settings.cors_origins}
        host_header = request.headers.get("host")
        if host_header:
            allowed_origins.add(f"{request.url.scheme.lower()}://{host_header.lower()}")

        origin_header = request.headers.get("origin")
        referer_header = request.headers.get("referer")

        if origin_header:
            normalized_origin = _extract_origin(origin_header)
            if not normalized_origin or normalized_origin not in allowed_origins:
                return JSONResponse(
                    status_code=403,
                    content=build_error_payload(
                        "INVALID_ORIGIN",
                        "Request origin is not permitted.",
                    ),
                )
        elif referer_header:
            normalized_referer = _extract_origin(referer_header)
            if not normalized_referer or normalized_referer not in allowed_origins:
                return JSONResponse(
                    status_code=403,
                    content=build_error_payload(
                        "INVALID_ORIGIN",
                        "Request referer origin is not permitted.",
                    ),
                )

        if path not in _CSRF_EXEMPT_PATHS:
            cookie_token = request.cookies.get(settings.CSRF_COOKIE_NAME)
            header_token = request.headers.get(settings.CSRF_HEADER_NAME)

            if (
                not cookie_token
                or not header_token
                or not hmac.compare_digest(cookie_token, header_token)
            ):
                return JSONResponse(
                    status_code=403,
                    content=build_error_payload(
                        "CSRF_VALIDATION_FAILED",
                        "Missing or invalid CSRF token.",
                    ),
                )

        return await call_next(request)
