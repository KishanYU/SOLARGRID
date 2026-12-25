"""Standardized API response and pagination builders."""

import math
from typing import Any


def build_pagination(page: int, limit: int, total: int) -> dict[str, Any]:
    """Build pagination metadata matching frontend PaginationBar expectations."""
    total_pages = max(1, math.ceil(total / limit)) if limit > 0 else 1
    return {
        "page": page,
        "limit": limit,
        "total": total,
        "totalPages": total_pages,
        "hasPrev": page > 1,
        "hasNext": page < total_pages,
    }


def success_response(
    data: Any = None,
    message: str | None = None,
    pagination: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Wrap response payloads consistently with the frontend API services."""
    payload: dict[str, Any] = {"success": True}
    if message is not None:
        payload["message"] = message
    if data is not None:
        payload["data"] = data
    if pagination is not None:
        payload["pagination"] = pagination
    return payload
