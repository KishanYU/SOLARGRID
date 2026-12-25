"""Isolated tests for Phase 4 authentication, security, CSRF, RBAC, and user management."""

from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi.testclient import TestClient
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models.user import UserAccount
from app.schemas.user import UserCreate
from app.services.auth_service import create_user as service_create_user
from app.utils.security import create_access_token, decode_access_token, hash_password, verify_password


def _login_as(client: TestClient, email: str, password: str) -> tuple[dict, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return body["data"], body["data"]["csrfToken"]


def test_bcrypt_password_hashing_and_2a_compatibility():
    hashed = hash_password("SolarGrid#2026")
    assert hashed.startswith("$2b$")
    assert verify_password("SolarGrid#2026", hashed) is True
    assert verify_password("WrongPassword", hashed) is False

    # Simulate legacy Node bcryptjs $2a$ hash format
    legacy_2a = "$2a$" + hashed[4:]
    assert bcrypt.checkpw(b"SolarGrid#2026", legacy_2a.encode("utf-8"))
    assert verify_password("SolarGrid#2026", legacy_2a) is True


def test_jwt_creation_verification_and_rejection(test_settings: Settings):
    token = create_access_token(user_id=2, user_role="PROSUMER", house_id=1, settings=test_settings)
    decoded = decode_access_token(token, test_settings)
    assert decoded["sub"] == "2"
    assert decoded["role"] == "PROSUMER"
    assert decoded["houseId"] == 1
    assert decoded["type"] == "access"

    # Expired token
    now = datetime.now(tz=timezone.utc)
    expired_token = jwt.encode(
        {
            "sub": "2",
            "role": "PROSUMER",
            "houseId": 1,
            "type": "access",
            "iat": now - timedelta(hours=2),
            "exp": now - timedelta(hours=1),
        },
        test_settings.JWT_SECRET_KEY,
        algorithm=test_settings.JWT_ALGORITHM,
    )
    assert expired_token != token

    # Tampered token signature
    tampered = token[:-4] + "abcd"
    for bad in (expired_token, tampered, "not.a.jwt"):
        try:
            decode_access_token(bad, test_settings)
            raise AssertionError("Expected token validation error")
        except Exception as exc:
            assert exc.status_code == 401


def test_login_success_cookie_attributes_and_me(isolated_app, test_settings: Settings):
    with TestClient(isolated_app) as client:
        resp = client.post(
            "/api/auth/login",
            json={"email": "RAHUL@SOLARGRID.LOCAL", "password": "ProsumerPass123!"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True

        user = body["data"]["user"]
        assert user["userId"] == 2
        assert user["email"] == "rahul@solargrid.local"
        assert user["userRole"] == "PROSUMER"
        assert user["houseId"] == 1
        assert user["accountStatus"] == "ACTIVE"
        assert user["household"]["role"] == "PROSUMER"
        assert user["meter"]["meterNumber"] == "MTR1001"
        assert "PasswordHash" not in user
        assert "passwordHash" not in user
        assert "ProsumerPass123!" not in resp.text
        assert test_settings.JWT_SECRET_KEY not in resp.text

        # Cookie attributes
        set_cookie_headers = resp.headers.get_list("set-cookie")
        jwt_cookie_header = next(h for h in set_cookie_headers if h.startswith("solargrid_token="))
        xsrf_cookie_header = next(h for h in set_cookie_headers if h.startswith("XSRF-TOKEN="))
        assert "HttpOnly" in jwt_cookie_header
        assert "SameSite=lax" in jwt_cookie_header or "SameSite=Lax" in jwt_cookie_header
        assert "HttpOnly" not in xsrf_cookie_header

        # GET /api/auth/me works with cookie
        me_resp = client.get("/api/auth/me")
        assert me_resp.status_code == 200
        me_data = me_resp.json()["data"]
        assert me_data["userId"] == 2
        assert me_data["meter"]["meterStatus"] == "ACTIVE"
        assert "PasswordHash" not in me_data


def test_invalid_credentials_and_inactive_account_login(isolated_app):
    with TestClient(isolated_app) as client:
        bad_pw = client.post(
            "/api/auth/login",
            json={"email": "rahul@solargrid.local", "password": "WrongPassword!"},
        )
        assert bad_pw.status_code == 401
        assert bad_pw.json()["error"]["message"] == "Invalid email or password"

        bad_email = client.post(
            "/api/auth/login",
            json={"email": "missing@solargrid.local", "password": "WrongPassword!"},
        )
        assert bad_email.status_code == 401

        inactive = client.post(
            "/api/auth/login",
            json={"email": "priya.inactive@solargrid.local", "password": "InactivePass123!"},
        )
        assert inactive.status_code == 403
        assert inactive.json()["error"]["code"] == "ACCOUNT_INACTIVE"


def test_expired_and_invalid_jwt_cookies_rejected_on_me(isolated_app, test_settings: Settings):
    with TestClient(isolated_app) as client:
        assert client.get("/api/auth/me").status_code == 401

        now = datetime.now(tz=timezone.utc)
        expired_jwt = jwt.encode(
            {
                "sub": "1",
                "role": "ADMIN",
                "houseId": None,
                "type": "access",
                "iat": now - timedelta(minutes=60),
                "exp": now - timedelta(minutes=1),
            },
            test_settings.JWT_SECRET_KEY,
            algorithm=test_settings.JWT_ALGORITHM,
        )
        client.cookies.set("solargrid_token", expired_jwt)
        exp_resp = client.get("/api/auth/me")
        assert exp_resp.status_code == 401
        assert exp_resp.json()["error"]["code"] == "TOKEN_EXPIRED"

        client.cookies.set("solargrid_token", "invalid.jwt.value")
        inv_resp = client.get("/api/auth/me")
        assert inv_resp.status_code == 401
        assert inv_resp.json()["error"]["code"] == "INVALID_TOKEN"


def test_csrf_token_generation_validation_and_logout(isolated_app):
    with TestClient(isolated_app) as client:
        _login_as(client, "admin@solargrid.local", "AdminPass123!")

        csrf_resp = client.get("/api/auth/csrf-token")
        assert csrf_resp.status_code == 200
        csrf_token = csrf_resp.json()["data"]["csrfToken"]
        assert len(csrf_token) >= 32
        assert client.cookies.get("XSRF-TOKEN") == csrf_token

        # Missing CSRF header rejected on logout
        no_header = client.post("/api/auth/logout")
        assert no_header.status_code == 403
        assert no_header.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

        # Mismatched CSRF header rejected
        bad_header = client.post("/api/auth/logout", headers={"X-XSRF-TOKEN": "wrong-token"})
        assert bad_header.status_code == 403

        # Disallowed origin rejected even with CORS headers present
        bad_origin = client.post(
            "/api/auth/logout",
            headers={"X-XSRF-TOKEN": csrf_token, "Origin": "https://evil.example.com"},
        )
        assert bad_origin.status_code == 403
        assert bad_origin.json()["error"]["code"] == "INVALID_ORIGIN"

        # Valid CSRF + allowed Origin succeeds and clears cookies
        ok_logout = client.post(
            "/api/auth/logout",
            headers={"X-XSRF-TOKEN": csrf_token, "Origin": "http://localhost:5173"},
        )
        assert ok_logout.status_code == 200
        assert ok_logout.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert ok_logout.headers.get("access-control-allow-credentials") == "true"

        # Subsequent /auth/me fails after logout
        assert client.get("/api/auth/me").status_code == 401


def test_login_rate_limiting(isolated_app):
    with TestClient(isolated_app) as client:
        for _ in range(5):
            r = client.post(
                "/api/auth/login",
                json={"email": "admin@solargrid.local", "password": "wrong"},
            )
            assert r.status_code == 401

        blocked = client.post(
            "/api/auth/login",
            json={"email": "admin@solargrid.local", "password": "AdminPass123!"},
        )
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "RATE_LIMITED"
        assert "Retry-After" in blocked.headers


def test_rbac_authorization_across_roles(isolated_app):
    # Admin accesses /me and /users
    with TestClient(isolated_app) as admin_client:
        data, csrf = _login_as(admin_client, "admin@solargrid.local", "AdminPass123!")
        assert data["user"]["houseId"] is None
        assert data["user"]["household"] is None

        users_resp = admin_client.get("/api/auth/users", params={"page": 1, "limit": 10})
        assert users_resp.status_code == 200
        users_body = users_resp.json()
        assert users_body["pagination"]["total"] == 4
        for item in users_body["data"]:
            assert "PasswordHash" not in item

    # Prosumer blocked from user management
    with TestClient(isolated_app) as prosumer_client:
        _data, csrf = _login_as(prosumer_client, "rahul@solargrid.local", "ProsumerPass123!")
        assert prosumer_client.get("/api/auth/users").status_code == 403
        assert (
            prosumer_client.post(
                "/api/auth/users",
                headers={"X-XSRF-TOKEN": csrf},
                json={
                    "name": "Hack",
                    "email": "hack@solargrid.local",
                    "password": "Password123",
                    "userRole": "CONSUMER",
                    "houseId": 2,
                },
            ).status_code
            == 403
        )
        assert (
            prosumer_client.patch(
                "/api/auth/users/3/status",
                headers={"X-XSRF-TOKEN": csrf},
                json={"accountStatus": "INACTIVE"},
            ).status_code
            == 403
        )

    # Consumer /me works and user management blocked
    with TestClient(isolated_app) as consumer_client:
        _data, csrf = _login_as(consumer_client, "ananya@solargrid.local", "ConsumerPass123!")
        me_resp = consumer_client.get("/api/auth/me")
        assert me_resp.status_code == 200
        assert me_resp.json()["data"]["userRole"] == "CONSUMER"
        assert me_resp.json()["data"]["houseId"] == 2
        assert consumer_client.get("/api/auth/users").status_code == 403
        assert (
            consumer_client.patch(
                "/api/auth/users/3/status",
                headers={"X-XSRF-TOKEN": csrf},
                json={"accountStatus": "INACTIVE"},
            ).status_code
            == 403
        )


def test_user_creation_validation_password_hash_and_status_toggle(
    isolated_app, db_session: Session
):
    with TestClient(isolated_app) as admin_client:
        _data, csrf = _login_as(admin_client, "admin@solargrid.local", "AdminPass123!")
        headers = {"X-XSRF-TOKEN": csrf}

        # Reject ADMIN creation via web API
        admin_api_attempt = admin_client.post(
            "/api/auth/users",
            headers=headers,
            json={
                "name": "Another Admin",
                "email": "admin2@solargrid.local",
                "password": "Password123!",
                "userRole": "ADMIN",
                "houseId": None,
            },
        )
        assert admin_api_attempt.status_code == 403

        # Reject duplicate email
        dup = admin_client.post(
            "/api/auth/users",
            headers=headers,
            json={
                "name": "Dup Rahul",
                "email": "RAHUL@solargrid.local",
                "password": "Password123!",
                "userRole": "PROSUMER",
                "houseId": 1,
            },
        )
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "EMAIL_EXISTS"

        # Reject non-existent household
        bad_house = admin_client.post(
            "/api/auth/users",
            headers=headers,
            json={
                "name": "Ghost House",
                "email": "ghost@solargrid.local",
                "password": "Password123!",
                "userRole": "PROSUMER",
                "houseId": 999,
            },
        )
        assert bad_house.status_code == 400
        assert bad_house.json()["error"]["code"] == "INVALID_HOUSEHOLD"

        # Reject household role mismatch (PROSUMER user -> CONSUMER house #2)
        mismatch = admin_client.post(
            "/api/auth/users",
            headers=headers,
            json={
                "name": "Role Mismatch",
                "email": "mismatch@solargrid.local",
                "password": "Password123!",
                "userRole": "PROSUMER",
                "houseId": 2,
            },
        )
        assert mismatch.status_code == 400
        assert mismatch.json()["error"]["code"] == "HOUSEHOLD_ROLE_MISMATCH"

        # Create valid PROSUMER user linked to BOTH household (#5)
        created_resp = admin_client.post(
            "/api/auth/users",
            headers=headers,
            json={
                "name": "Arjun Reddy",
                "email": "arjun@solargrid.local",
                "password": "ArjunStrongPassword1!",
                "userRole": "PROSUMER",
                "houseId": 5,
                "accountStatus": "ACTIVE",
            },
        )
        assert created_resp.status_code == 201
        created = created_resp.json()["data"]
        assert created["email"] == "arjun@solargrid.local"
        assert created["houseId"] == 5
        assert created["household"]["role"] == "BOTH"
        assert "PasswordHash" not in created
        assert "ArjunStrongPassword1!" not in created_resp.text

        # Verify bcrypt hash in DB
        db_user = db_session.execute(
            select(UserAccount).where(UserAccount.Email == "arjun@solargrid.local")
        ).scalar_one()
        assert db_user.PasswordHash != "ArjunStrongPassword1!"
        assert db_user.PasswordHash.startswith("$2b$")
        assert verify_password("ArjunStrongPassword1!", db_user.PasswordHash)

        # Admin cannot change own status
        self_toggle = admin_client.patch(
            "/api/auth/users/1/status",
            headers=headers,
            json={"accountStatus": "INACTIVE"},
        )
        assert self_toggle.status_code == 400

        # Missing target user -> 404; invalid status filter -> 400
        assert (
            admin_client.patch(
                "/api/auth/users/9999/status",
                headers=headers,
                json={"accountStatus": "INACTIVE"},
            ).status_code
            == 404
        )
        assert admin_client.get("/api/auth/users", params={"status": "SUSPENDED"}).status_code == 400

        # Admin deactivates newly created user, then verify active JWT is immediately rejected
        with TestClient(isolated_app) as arjun_client:
            _login_as(arjun_client, "arjun@solargrid.local", "ArjunStrongPassword1!")
            assert arjun_client.get("/api/auth/me").status_code == 200

            deact = admin_client.patch(
                f"/api/auth/users/{created['userId']}/status",
                headers=headers,
                json={"accountStatus": "INACTIVE"},
            )
            assert deact.status_code == 200
            assert deact.json()["data"]["accountStatus"] == "INACTIVE"

            me_after = arjun_client.get("/api/auth/me")
            assert me_after.status_code == 401
            assert me_after.json()["error"]["code"] == "ACCOUNT_INACTIVE"

        # Filter users by role and status
        filtered = admin_client.get("/api/auth/users", params={"role": "PROSUMER", "status": "ACTIVE"})
        assert filtered.status_code == 200
        emails = {u["email"] for u in filtered.json()["data"]}
        assert emails == {"rahul@solargrid.local"}

    # Verify CLI bootstrap service allows ADMIN with HouseID=None
    cli_admin = service_create_user(
        db_session,
        UserCreate(
            name="CLI Admin",
            email="cliadmin@solargrid.local",
            password="CliAdminPassword1!",
            userRole="ADMIN",
            houseId=None,
        ),
        allow_admin=True,
    )
    assert cli_admin.userRole == "ADMIN"
    assert cli_admin.houseId is None


def test_production_cookies_include_secure_flag(isolated_app, test_settings: Settings, monkeypatch):
    prod_settings = test_settings.model_copy(
        update={
            "ENVIRONMENT": "production",
            "FRONTEND_URL": "https://solargrid.example.com",
            "BCRYPT_ROUNDS": 10,
        }
    )
    monkeypatch.setattr("app.middleware.security.get_settings", lambda: prod_settings)
    isolated_app.dependency_overrides[get_settings] = lambda: prod_settings

    with TestClient(isolated_app) as client:
        resp = client.post(
            "/api/auth/login",
            headers={"Origin": "https://solargrid.example.com"},
            json={"email": "admin@solargrid.local", "password": "AdminPass123!"},
        )
        assert resp.status_code == 200
        set_cookies = resp.headers.get_list("set-cookie")
        jwt_cookie = next(c for c in set_cookies if c.startswith("solargrid_token="))
        xsrf_cookie = next(c for c in set_cookies if c.startswith("XSRF-TOKEN="))
        assert "Secure" in jwt_cookie
        assert "Secure" in xsrf_cookie
