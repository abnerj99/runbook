import pytest
from sqlalchemy import func, select

from app.db.models import Job, JobRun, JobStatus


def job_payload(**overrides):
    return {"name": "API check", "http_method": "GET", "url": "https://example.com/health",
            "timeout_seconds": 10, **overrides}


def test_create_job(client, auth_headers, project, db):
    response = client.post(f"/api/project/{project.id}/jobs", headers=auth_headers, json=job_payload())
    assert response.status_code == 200
    data = response.json()
    assert data.items() >= job_payload().items()
    assert data["project_id"] == project.id
    assert data["enabled"] is True
    assert "created_at" in data
    assert db.get(Job, data["id"]).project_id == project.id


def test_create_job_defaults_timeout(client, auth_headers, project, db):
    payload = job_payload()
    del payload["timeout_seconds"]
    response = client.post(f"/api/project/{project.id}/jobs", headers=auth_headers, json=payload)
    assert response.status_code == 200
    assert response.json()["timeout_seconds"] == 30
    assert db.get(Job, response.json()["id"]).timeout_seconds == 30


@pytest.mark.parametrize("field,value", [
    ("url", "not-a-url"), ("http_method", "INVALID"), ("timeout_seconds", "slow"),
])
def test_create_job_validation(client, auth_headers, project, db, field, value):
    response = client.post(f"/api/project/{project.id}/jobs", headers=auth_headers,
                           json=job_payload(**{field: value}))
    assert response.status_code == 422
    assert any(error["loc"][-1] == field for error in response.json()["detail"])
    assert db.scalar(select(func.count()).select_from(Job)) == 0


@pytest.mark.parametrize("target", ["missing", "other_owner"])
def test_create_job_requires_owned_project(client, auth_headers, other_project, db, target):
    project_id = 999999 if target == "missing" else other_project.id
    response = client.post(f"/api/project/{project_id}/jobs", headers=auth_headers, json=job_payload())
    assert response.status_code == 404
    assert response.json() == {"detail": "Project not found."}
    assert db.scalar(select(func.count()).select_from(Job)) == 0


def test_list_project_jobs(client, auth_headers, project, job, other_job):
    response = client.get(f"/api/project/{project.id}/jobs", headers=auth_headers)
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [job.id]


def test_list_empty_project_jobs(client, auth_headers, project):
    response = client.get(f"/api/project/{project.id}/jobs", headers=auth_headers)
    assert response.status_code == 200
    assert response.json() == []


def test_list_other_users_jobs_is_empty(client, auth_headers, other_job):
    response = client.get(f"/api/project/{other_job.project_id}/jobs", headers=auth_headers)
    assert response.status_code == 200
    assert response.json() == []


def test_get_project_job(client, auth_headers, job):
    response = client.get(f"/api/project/{job.project_id}/jobs/{job.id}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["id"] == job.id
    assert response.json()["name"] == job.name
    assert response.json()["project_id"] == job.project_id


# @pytest.mark.xfail(strict=True, raises=AssertionError,
#                    reason="Single-job lookup returns 200/null when no owned job matches")
@pytest.mark.parametrize("target", ["missing", "other_owner", "wrong_project"])
def test_get_job_returns_404_when_unavailable(client, auth_headers, job, other_job, target):
    project_id, job_id = {
        "missing": (job.project_id, 999999),
        "other_owner": (other_job.project_id, other_job.id),
        "wrong_project": (job.project_id, other_job.id),
    }[target]
    response = client.get(f"/api/project/{project_id}/jobs/{job_id}", headers=auth_headers)
    assert response.status_code == 404


def test_start_job_run(client, auth_headers, job, db, enqueue_job):
    response = client.post(f"/api/jobs/{job.id}/run", headers=auth_headers)
    assert response.status_code == 200
    data = response.json()
    assert data["job_id"] == job.id
    assert data["status"] == "QUEUED"
    assert data["started_at"] is None
    assert data["finished_at"] is None
    assert data["status_code"] is None
    assert data["error_message"] is None
    run = db.scalars(select(JobRun)).one()
    assert run.job_id == job.id
    assert run.status == JobStatus.QUEUED
    assert run.started_at is None
    enqueue_job.assert_called_once_with(job_id=job.id, job_run_id=run.id)


@pytest.mark.parametrize("target", ["missing", "other_owner"])
def test_start_unavailable_job(client, auth_headers, other_job, db, enqueue_job, target):
    job_id = 999999 if target == "missing" else other_job.id
    response = client.post(f"/api/jobs/{job_id}/run", headers=auth_headers)
    assert response.status_code == 404
    assert response.json() == {"detail": "Job not found."}
    assert db.scalar(select(func.count()).select_from(JobRun)) == 0
    enqueue_job.assert_not_called()
