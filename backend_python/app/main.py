"""FastAPI application entrypoint and middleware/router registration."""

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import get_settings
from app.database import dispose_engine, validate_database_connection
from app.middleware.security import CsrfAndOriginMiddleware
from app.routers.auth import router as auth_router
from app.routers.consumption import router as consumption_router
from app.routers.contracts import router as contracts_router
from app.routers.dashboard import router as dashboard_router
from app.routers.generation import router as generation_router
from app.routers.health import router as health_router
from app.routers.households import router as households_router
from app.routers.meters import router as meters_router
from app.routers.settlements import router as settlements_router
from app.utils.exceptions import AppException, build_error_payload
from app.utils.logging_config import configure_logging

settings = get_settings()
configure_logging(settings.ENVIRONMENT)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Validate runtime configuration and database connectivity on startup; clean pool on exit."""
    settings.validate_runtime_security()
    db_ok = validate_database_connection()
    if db_ok:
        logger.info("SOLARGRID FastAPI backend started and MySQL connection validated.")
    else:
        logger.warning("SOLARGRID FastAPI backend started, but database validation failed.")
    yield
    dispose_engine()
    logger.info("SOLARGRID FastAPI backend shutdown complete.")


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    app = FastAPI(
        title="SOLARGRID API",
        description="P2P Neighborhood Solar Microgrid Management System Backend",
        version=settings.API_VERSION,
        lifespan=lifespan,
    )

    # Security middleware is added first so CORSMiddleware remains outermost (wraps 403 responses too).
    app.add_middleware(CsrfAndOriginMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "X-XSRF-TOKEN",
            "Authorization",
            "Accept",
        ],
    )

    @app.exception_handler(AppException)
    async def handle_app_exception(_request: Request, exc: AppException) -> JSONResponse:
        headers = {"Retry-After": str(settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS)} if exc.status_code == 429 else None
        return JSONResponse(
            status_code=exc.status_code,
            content=build_error_payload(exc.code, exc.message, exc.details),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        first_err = exc.errors()[0] if exc.errors() else None
        if first_err:
            loc = ".".join(str(part) for part in first_err.get("loc", []) if part != "body")
            msg = f"{loc}: {first_err.get('msg')}" if loc else str(first_err.get("msg"))
        else:
            msg = "Request validation failed"
        return JSONResponse(
            status_code=400,
            content=build_error_payload("VALIDATION_ERROR", msg),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=build_error_payload(f"HTTP_{exc.status_code}", str(exc.detail)),
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_sqlalchemy_error(_request: Request, exc: SQLAlchemyError) -> JSONResponse:
        orig = getattr(exc, "orig", None)
        args = getattr(orig, "args", ()) if orig else ()
        mysql_errno = args[0] if len(args) >= 1 and isinstance(args[0], int) else None
        mysql_msg = str(args[1]) if len(args) >= 2 else ""

        if mysql_errno == 1644:
            # Custom MySQL trigger SIGNAL SQLSTATE '45000' (e.g. CHECK_SELLER)
            return JSONResponse(
                status_code=400,
                content=build_error_payload("DATABASE_RULE_VIOLATION", mysql_msg or "Database rule violated"),
            )
        if isinstance(exc, IntegrityError) or mysql_errno in (1062, 1451, 1452, 3819):
            logger.warning("Database integrity error errno=%s", mysql_errno)
            return JSONResponse(
                status_code=409 if mysql_errno == 1062 else 400,
                content=build_error_payload(
                    "DATABASE_CONSTRAINT_ERROR",
                    "Operation violates a database integrity or constraint rule.",
                ),
            )
        if isinstance(exc, OperationalError):
            logger.error("Database operational error occurred.")
            return JSONResponse(
                status_code=503,
                content=build_error_payload(
                    "DATABASE_UNAVAILABLE",
                    "Database service is temporarily unavailable.",
                ),
            )

        logger.error("Unhandled SQLAlchemyError: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content=build_error_payload("DATABASE_ERROR", "A database error occurred."),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content=build_error_payload(
                "INTERNAL_SERVER_ERROR",
                "An unexpected internal server error occurred.",
            ),
        )

    app.include_router(health_router, prefix="/api")
    app.include_router(auth_router, prefix="/api")
    app.include_router(households_router, prefix="/api")
    app.include_router(meters_router, prefix="/api")
    app.include_router(generation_router, prefix="/api")
    app.include_router(consumption_router, prefix="/api")
    app.include_router(contracts_router, prefix="/api")
    app.include_router(settlements_router, prefix="/api")
    app.include_router(dashboard_router, prefix="/api")

    return app


app = create_app()
