"""Authentication and user account management API routes."""

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.controllers import auth_controller
from app.database import get_db
from app.middleware.auth import get_current_active_user, require_admin
from app.models.user import UserAccount
from app.schemas.user import LoginRequest, UserCreate, UserStatusUpdate

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.get("/csrf-token")
def get_csrf_token(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> dict:
    """Issue a double-submit CSRF token cookie and return it in response JSON."""
    return auth_controller.get_csrf_token_controller(response, settings)


@router.post("/login")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Authenticate user credentials and issue HttpOnly JWT + CSRF cookies."""
    return auth_controller.login_controller(payload, request, response, db, settings)


@router.post("/logout")
def logout(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> dict:
    """Clear authentication and CSRF cookies."""
    return auth_controller.logout_controller(response, settings)


@router.get("/me")
def get_current_profile(
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Return the currently authenticated user profile, household, and meter."""
    return auth_controller.get_me_controller(current_user)


@router.get("/users")
def list_users(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=100),
    role: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    _admin: UserAccount = Depends(require_admin),
) -> dict:
    """List user accounts (ADMIN only) with pagination and role/status filtering."""
    return auth_controller.list_users_controller(db, page, limit, role, status_filter)


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    _admin: UserAccount = Depends(require_admin),
) -> dict:
    """Create a PROSUMER or CONSUMER account linked to a household (ADMIN only)."""
    return auth_controller.create_user_controller(db, payload)


@router.patch("/users/{user_id}/status")
def update_user_status(
    user_id: int,
    payload: UserStatusUpdate,
    db: Session = Depends(get_db),
    current_admin: UserAccount = Depends(require_admin),
) -> dict:
    """Activate or deactivate another user's account (ADMIN only)."""
    return auth_controller.update_user_status_controller(db, user_id, payload, current_admin)
