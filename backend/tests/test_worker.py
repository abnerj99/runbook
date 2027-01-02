from annotated_types import T
import pytest
import httpx
import socket
from unittest.mock import Mock
from sqlalchemy.orm import Session
from app.dramatiq import tasks as worker

from app.db.models import HTTPMethod
from app.dramatiq.tasks import should_retry
from app.db.models import JobStatus
from app.db.crud import create_job_run, claim_job_run

from types import SimpleNamespace
from dramatiq.middleware import CurrentMessage

@pytest.mark.parametrize(
    "method,retryable,retries,expected",
    [
        (HTTPMethod.GET, True, 0, True),
        (HTTPMethod.GET, True, 1, False),
        (HTTPMethod.GET, False, 0, False),
        (HTTPMethod.POST, True, 0, False),
        (HTTPMethod.PUT, True, 0, False),
        (HTTPMethod.PATCH, True, 0, False),
        (HTTPMethod.DELETE, True, 0, False),
    ]
)
def test_should_retry(method, retryable, retries, expected):
    result = should_retry(
        method=method,
        retryable_failure=retryable,
        current_retries=retries,
        max_retries=1
    )

    assert result == expected
# Claim, Atomic Claim testing

@pytest.fixture
def job_run(db, job):
    return create_job_run(db, job.id)

def test_claim_queued_job_run(db, job_run):
    assert job_run.status == JobStatus.QUEUED
    assert job_run.started_at is None

    claimed = claim_job_run(db, job_run.id)

    db.refresh(job_run)

    assert claimed is True
    assert job_run.status == JobStatus.RUNNING
    assert job_run.started_at is not None
    assert job_run.finished_at is None

@pytest.mark.parametrize("status", [
    JobStatus.RUNNING,
    JobStatus.SUCCESS,
    JobStatus.FAILED,
    JobStatus.CANCELLED,
    JobStatus.TIMED_OUT,
])
def test_cannot_claim_ineligible_run(db, job_run, status):
    job_run.status = status
    db.commit()

    claimed = claim_job_run(db, job_run.id)

    db.refresh(job_run)

    assert claimed is False
    assert job_run.status == status

def test_cannot_claim_twice(db, job_run):
    assert claim_job_run(db, job_run.id) is True
    assert claim_job_run(db, job_run.id) is False

def test_claim_retrying_run(db, job_run):
    assert claim_job_run(db, job_run.id) is True

    db.refresh(job_run)
    original_started_at = job_run.started_at

    job_run.status = JobStatus.RETRYING
    db.commit()

    assert claim_job_run(db, job_run.id) is True

    db.refresh(job_run)

    assert job_run.status == JobStatus.RUNNING
    assert job_run.started_at == original_started_at

#Worker Integeration Testing
@pytest.fixture
def worker_session(db, monkeypatch):
    # Worker manages own session without intefering with test DB
    monkeypatch.setattr(
        worker,
        "SessionLocal",
        lambda: Session(db.get_bind())
    )


@pytest.fixture
def mock_http(monkeypatch):
    request = Mock()

    monkeypatch.setattr(
        httpx,
        "request",
        request
    )

    return request

def test_worker_success(
    db, job, job_run, worker_session, mock_http
):
    mock_http.return_value = httpx.Response(200)

    worker.execute_job.fn(job.id, job_run.id)

    db.refresh(job_run)

    assert job_run.status == JobStatus.SUCCESS
    assert job_run.status_code == 200
    assert job_run.started_at is not None
    assert job_run.finished_at is not None
    assert job_run.duration_ms >= 0
    assert job_run.error_message is None

    mock_http.assert_called_once()

@pytest.mark.parametrize("status_code", [401, 404])
def test_worker_permanent_failure(
    db, job, job_run, worker_session,
    mock_http, status_code
):
    mock_http.return_value = httpx.Response(status_code)

    worker.execute_job.fn(job.id, job_run.id)

    db.refresh(job_run)

    assert job_run.status == JobStatus.FAILED
    assert job_run.status_code == status_code
    assert job_run.finished_at is not None
    assert job_run.error_message is not None

    mock_http.assert_called_once()

def test_worker_duplicate_execution(
    db, job, job_run, worker_session, mock_http
):
    assert claim_job_run(db, job_run.id) is True

    worker.execute_job.fn(job.id, job_run.id)

    db.refresh(job_run)

    assert job_run.status == JobStatus.RUNNING

    mock_http.assert_not_called()

# Retry Lifecycle
@pytest.fixture
def retry_count(monkeypatch):
    def set_retries(count):
        monkeypatch.setattr(
            CurrentMessage,
            "get_current_message",
            lambda: SimpleNamespace(
                options={"retries": count}
            )
        )

    return set_retries

def test_worker_retry_then_success(
    db, job, job_run, worker_session,
    mock_http, retry_count
):
    mock_http.side_effect = [
        httpx.Response(503),
        httpx.Response(200)
    ]

    # First attempt
    retry_count(0)

    with pytest.raises(worker.JobExecutionError):
        worker.execute_job.fn(job.id, job_run.id)

    db.refresh(job_run)

    assert job_run.status == JobStatus.RETRYING
    assert job_run.status_code == 503
    assert job_run.finished_at is None
    assert job_run.error_message is not None

    original_started_at = job_run.started_at

    # Second attempt
    retry_count(1)

    worker.execute_job.fn(job.id, job_run.id)

    db.refresh(job_run)

    assert job_run.status == JobStatus.SUCCESS
    assert job_run.status_code == 200
    assert job_run.error_message is None
    assert job_run.finished_at is not None
    assert job_run.started_at == original_started_at

    assert mock_http.call_count == 2

def test_worker_retry_exhausted(
    db, job, job_run, worker_session,
    mock_http, retry_count
):
    mock_http.return_value = httpx.Response(503)

    retry_count(0)

    with pytest.raises(worker.JobExecutionError):
        worker.execute_job.fn(job.id, job_run.id)

    db.refresh(job_run)
    assert job_run.status == JobStatus.RETRYING

    retry_count(1)

    worker.execute_job.fn(job.id, job_run.id)

    db.refresh(job_run)

    assert job_run.status == JobStatus.FAILED
    assert job_run.status_code == 503
    assert job_run.finished_at is not None
    assert job_run.error_message is not None

    assert mock_http.call_count == 2

@pytest.mark.parametrize("method,expected_status", [
    (HTTPMethod.GET, JobStatus.RETRYING),
    (HTTPMethod.POST, JobStatus.FAILED),
])
def test_worker_timeout(
    db, job, job_run, worker_session,
    mock_http, retry_count, method, expected_status
):
    job.http_method = method
    db.commit()

    retry_count(0)

    mock_http.side_effect = httpx.ReadTimeout(
        "Request timed out"
    )

    if expected_status == JobStatus.RETRYING:
        with pytest.raises(worker.JobExecutionError):
            worker.execute_job.fn(job.id, job_run.id)
    else:
        worker.execute_job.fn(job.id, job_run.id)

    db.refresh(job_run)

    assert job_run.status == expected_status
    assert job_run.status_code is None
    assert job_run.error_message is not None

    mock_http.assert_called_once()

def test_worker_persistence_failure(
    db, job, job_run, worker_session,
    mock_http, monkeypatch
):
    mock_http.return_value = httpx.Response(200)

    monkeypatch.setattr(
        worker,
        "update_job_run_success",
        Mock(side_effect=RuntimeError("Database failure"))
    )

    with pytest.raises(RuntimeError):
        worker.execute_job.fn(job.id, job_run.id)

    db.refresh(job_run)

    assert job_run.status == JobStatus.RUNNING
    mock_http.assert_called_once()


def test_worker_rejects_unsafe_url(db, job, monkeypatch, worker_session):
    job.url = "http://127.0.0.1"
    db.commit()

    job_run = create_job_run(db, job.id)

    # Mock DNS resolution
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("127.0.0.1", 0)
            )
        ]
    )

    # Detect any attempted HTTP request
    request_mock = Mock()
    monkeypatch.setattr(httpx, "request", request_mock)

    # Execute worker synchronously
    worker.execute_job.fn(job.id, job_run.id)

    db.refresh(job_run)

    assert job_run.status == JobStatus.FAILED
    assert job_run.error_message == "URL Validation Failed."
    assert job_run.finished_at is not None
    assert job_run.status_code is None

    request_mock.assert_not_called()

@pytest.mark.parametrize("exception_type, expected", [
    (httpx.ConnectTimeout, "Connection timed out."),
    (httpx.ReadTimeout, "Response timed out."),
    (httpx.ConnectError, "Connection failed."),
    (httpx.WriteTimeout, "Request write timed out."),
    (httpx.ReadError, "HTTP Request Failed."),
])
def test_safe_network_error_messages(
    job, monkeypatch, exception_type, expected
):
    monkeypatch.setattr(
        worker, "validate_url", lambda url: None
    )

    def mock_request(*args, **kwargs):
        raise exception_type("Sensitive information")

    monkeypatch.setattr(httpx, "request", mock_request)

    with pytest.raises(worker.JobExecutionError) as exc:
        worker.run_job(job)

    assert str(exc.value) == expected
    assert "Sensitive information" not in str(exc.value)