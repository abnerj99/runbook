import pytest
from fastapi.exceptions import ResponseValidationError
from sqlalchemy import func, select

from app.db.models import Project


def test_create_project(client, auth_headers, user, db):
    payload = {"name": "My project", "description": "Monitor my API"}
    response = client.post("/api/projects", headers=auth_headers, json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data.items() >= payload.items()
    assert "created_at" in data
    assert "updated_at" in data
    stored = db.get(Project, data["id"])
    assert stored.owner_id == user.id
    assert stored.name == payload["name"]


def test_list_projects_only_returns_owned_projects(client, auth_headers, project, other_project):
    response = client.get("/api/projects", headers=auth_headers)
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [project.id]


def test_list_projects_empty(client, auth_headers):
    response = client.get("/api/projects", headers=auth_headers)
    assert response.status_code == 200
    assert response.json() == []


def test_get_project(client, auth_headers, project):
    response = client.get(f"/api/projects/{project.id}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["id"] == project.id
    assert response.json()["name"] == project.name


@pytest.mark.parametrize("target", ["missing", "other_owner"])
def test_get_unavailable_project(client, auth_headers, other_project, target):
    project_id = 999999 if target == "missing" else other_project.id
    response = client.get(f"/api/projects/{project_id}", headers=auth_headers)
    assert response.status_code == 404
    assert response.json() == {"detail": "Project not found."}


@pytest.mark.parametrize("payload", [{}, {"description": "Missing name"},])
def test_create_project_validation(client, auth_headers, db, payload):
    response = client.post("/api/projects", headers=auth_headers, json=payload)
    assert response.status_code == 422


# @pytest.mark.xfail(strict=True, raises=ResponseValidationError,
#                    reason="ProjectResponse requires a string although ProjectCreate accepts null descriptions")
def test_create_project_with_null_description(client, auth_headers):
    response = client.post("/api/projects", headers=auth_headers,
                           json={"name": "No description", "description": None})
    assert response.status_code == 200
    assert response.json()["description"] is None
    
    
def test_cannot_read_another_users_project(
    client,
    auth_headers,
    other_project,
):

    response = client.get(
        f"/api/projects/{other_project.id}",
        headers=auth_headers,
        )
    assert response.status_code == 404
    assert response.json() == {"detail": "Project not found."}
    
    


def test_create_project_without_description(client, auth_headers):
    response = client.post(
        "/api/projects",
        headers=auth_headers,
        json={"name": "My Project"}
    )

    assert response.status_code == 200
    assert response.json()["description"] is None