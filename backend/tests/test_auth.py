from datetime import datetime, timedelta, timezone

import jwt
import pytest
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import func, select

from app.db.models import User
from app.services.security import verify_password
from app.services.token import SECRET_KEY, create_access_token, verify_access_token


def test_register_user(client, db):
    response = client.post("/api/auth/register", json={
        "name": "New User", "email": "new@example.com", "password": "new-password",
    })
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "New User"
    assert data["email"] == "new@example.com"
    assert data["is_active"] is True
    assert "created_at" in data and "updated_at" in data
    assert "password" not in data and "password_hash" not in data
    stored = db.scalars(select(User)).one()
    assert stored.password_hash != "new-password"
    assert verify_password(stored.password_hash, "new-password")


@pytest.mark.parametrize("payload", [
    {"name": "User", "email": "invalid", "password": "password"},
    {"name": "User", "email": "user@example.com"},
])
def test_register_validation(client, db, payload):
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 422
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_login_and_use_token(client, user):
    response = client.post("/api/auth/login", data={"username": user.email, "password": "test-password"})
    assert response.status_code == 200
    data = response.json()
    assert data["token_type"] == "bearer"
    assert verify_access_token(data["access_token"])["sub"] == str(user.id)
    me = client.get("/api/users/me", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == user.email
    assert "password_hash" not in me.json()


def test_login_unknown_email(client):
    response = client.post("/api/auth/login", data={"username": "unknown@example.com", "password": "password"})
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password."}


# @pytest.mark.xfail(strict=True, raises=VerifyMismatchError,
#                    reason="Argon2 VerifyMismatchError is not translated into an HTTP 401")
def test_login_wrong_password(client, user):
    response = client.post("/api/auth/login", data={"username": user.email, "password": "wrong-password"})
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password."}


def test_login_requires_form_fields(client):
    response = client.post("/api/auth/login", data={"username": "user@example.com"})
    assert response.status_code == 422


def test_token_for_missing_user(client):
    response = client.get("/api/users/me", headers={"Authorization": f"Bearer {create_access_token(999999)}"})
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid Authentication Credentials"}


# @pytest.mark.xfail(strict=True, raises=jwt.InvalidTokenError,
#                    reason="JWT decoding errors escape instead of returning HTTP 401")
@pytest.mark.parametrize("kind", ["malformed", "expired", "wrong_signature"])
def test_invalid_token(client, user, kind):
    if kind == "malformed":
        token = "invalid-token"
    else:
        expiry = datetime.now(timezone.utc) + timedelta(minutes=-1 if kind == "expired" else 5)
        key = SECRET_KEY if kind == "expired" else "different-signing-key-at-least-32-bytes"
        token = jwt.encode({"sub": str(user.id), "exp": expiry}, key, algorithm="HS256")
    response = client.get("/api/users/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


@pytest.mark.parametrize("method,path,payload", [
    ("GET", "/api/users/me", None),
    ("GET", "/api/projects", None),
    ("GET", "/api/projects/1", None),
    ("POST", "/api/projects", {"name": "Project", "description": "Test"}),
    ("GET", "/api/project/1/jobs", None),
    ("GET", "/api/project/1/jobs/1", None),
    ("POST", "/api/project/1/jobs", {"name": "Job", "http_method": "GET", "url": "https://example.com"}),
    ("POST", "/api/jobs/1/run", None),
])
def test_protected_endpoints_require_authentication(client, method, path, payload, enqueue_job):
    response = client.request(method, path, json=payload)
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
    assert response.headers["www-authenticate"].lower() == "bearer"
    enqueue_job.assert_not_called()
