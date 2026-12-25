"""Health check router for application and database readiness."""

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import get_db, validate_database_connection

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    """Report application health, MySQL connectivity, and API version without exposing secrets."""
    db_connected = validate_database_connection(db)
    http_status = status.HTTP_200_OK if db_connected else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        status_code=http_status,
        content={
            "status": "ok" if db_connected else "degraded",
            "database": "connected" if db_connected else "disconnected",
            "apiVersion": settings.API_VERSION,
        },
    )
