"""API fixtures isolated from the local database and Redis."""
import os
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

# Application settings are read at import time. Never connect to the local DB.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["SECRET_KEY"] = "endpoint-tests-only-secret-key-at-least-32-bytes"

from app.db.database import Base
from app.db.models import HTTPMethod, Job, Project, User
from app.db.session import get_db
from app.main import app
from app.services.job_runs import execute_job
from app.services.security import hash_password
from app.services.token import create_access_token


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


@pytest.fixture(autouse=True)
def enqueue_job(monkeypatch):
    send = Mock()
    monkeypatch.setattr(execute_job, "send", send)
    return send


@pytest.fixture
def client(db):
    def override_db():
        yield db

    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.fixture(scope="session")
def password_hash():
    return hash_password("test-password")


@pytest.fixture
def user(db, password_hash):
    record = User(name="Test User", email="user@example.com", password_hash=password_hash)
    db.add(record)
    db.commit()
    return record


@pytest.fixture
def other_user(db, password_hash):
    record = User(name="Other User", email="other@example.com", password_hash=password_hash)
    db.add(record)
    db.commit()
    return record


@pytest.fixture
def auth_headers(user):
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


@pytest.fixture
def project(db, user):
    record = Project(owner_id=user.id, name="Monitoring", description="Service checks")
    db.add(record)
    db.commit()
    return record


@pytest.fixture
def other_project(db, other_user):
    record = Project(owner_id=other_user.id, name="Private", description="Another user's project")
    db.add(record)
    db.commit()
    return record


@pytest.fixture
def job(db, project):
    record = Job(project_id=project.id, name="Health check", http_method=HTTPMethod.GET,
                 url="https://example.com/health", timeout_seconds=15)
    db.add(record)
    db.commit()
    return record


@pytest.fixture
def other_job(db, other_project):
    record = Job(project_id=other_project.id, name="Private check", http_method=HTTPMethod.GET,
                 url="https://example.com/private", timeout_seconds=30)
    db.add(record)
    db.commit()
    return record
