"""Controller layer for authentication and user account operations."""

from fastapi import Request, Response
from sqlalchemy.orm import Session

from app.config import Settings
from app.middleware.rate_limit import login_rate_limiter
from app.models.user import UserAccount
from app.schemas.user import LoginRequest, UserCreate, UserStatusUpdate
from app.services import auth_service
from app.utils.exceptions import UnauthorizedError
from app.utils.responses import success_response
from app.utils.security import (
    clear_auth_cookies,
    create_access_token,
    generate_csrf_token,
    set_auth_cookies,
    set_csrf_cookie,
)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client and request.client.host else "unknown"


def get_csrf_token_controller(response: Response, settings: Settings) -> dict:
    csrf_token = generate_csrf_token()
    set_csrf_cookie(response, csrf_token, settings)
    return success_response(data={"csrfToken": csrf_token})


def login_controller(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session,
    settings: Settings,
) -> dict:
    client_ip = _client_ip(request)
    login_rate_limiter.configure(
        settings.LOGIN_RATE_LIMIT_MAX_ATTEMPTS,
        settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    )
    login_rate_limiter.check(client_ip, payload.email)

    try:
        user = auth_service.authenticate_user(db, payload.email, payload.password)
    except UnauthorizedError:
        login_rate_limiter.record_failure(client_ip, payload.email)
        raise

    login_rate_limiter.reset(client_ip, payload.email)

    access_token = create_access_token(
        user_id=user.UserID,
        user_role=user.UserRole,
        house_id=user.HouseID,
        settings=settings,
    )
    csrf_token = generate_csrf_token()
    set_auth_cookies(response, access_token, csrf_token, settings)

    return success_response(
        data={
            "user": auth_service.serialize_user(user).model_dump(mode="json"),
            "csrfToken": csrf_token,
        }
    )


def logout_controller(response: Response, settings: Settings) -> dict:
    clear_auth_cookies(response, settings)
    return success_response(message="Signed out successfully")


def get_me_controller(current_user: UserAccount) -> dict:
    return success_response(
        data=auth_service.serialize_user(current_user).model_dump(mode="json")
    )


def list_users_controller(
    db: Session,
    page: int,
    limit: int,
    role: str | None,
    status: str | None,
) -> dict:
    users, pagination = auth_service.list_users(db, page=page, limit=limit, role=role, status=status)
    return success_response(
        data=[u.model_dump(mode="json") for u in users],
        pagination=pagination,
    )


def create_user_controller(db: Session, payload: UserCreate) -> dict:
    created = auth_service.create_user(db, payload, allow_admin=False)
    return success_response(
        data=created.model_dump(mode="json"),
        message="User account created successfully",
    )


def update_user_status_controller(
    db: Session,
    user_id: int,
    payload: UserStatusUpdate,
    current_user: UserAccount,
) -> dict:
    updated = auth_service.update_user_status(
        db,
        target_user_id=user_id,
        account_status=payload.accountStatus,
        acting_user=current_user,
    )
    return success_response(
        data=updated.model_dump(mode="json"),
        message="User account status updated successfully",
    )
