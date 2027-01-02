import time
import dramatiq
import httpx
from app.dramatiq.queue import broker
from app.db.database import SessionLocal
from app.db.models import HTTPMethod, Job
from app.db.crud import get_job, get_one_job_run, update_job_run_failed, update_job_run_retrying, update_job_run_success, claim_job_run
from dramatiq.middleware import CurrentMessage

from app.dramatiq.services import should_retry, validate_url

NETWORK_ERROR_MESSAGES = {
    httpx.ConnectTimeout: "Connection timed out.",
    httpx.ReadTimeout: "Response timed out.",
    httpx.ConnectError: "Connection failed.",
    httpx.WriteTimeout: "Request write timed out.",
    httpx.PoolTimeout: "Connection pool timed out.",
}
MAX_RETRIES = 1

class JobExecutionError(Exception):
    def __init__(
        self,
        message: str,
        duration_ms: int,
        is_retryable: bool = False,
        status_code: int | None = None
    ):
        super().__init__(message)
        self.duration_ms = duration_ms
        self.is_retryable = is_retryable
        self.status_code = status_code


#Step 4/5 of JobRun
@dramatiq.actor(
    max_retries=MAX_RETRIES,
    retry_when=lambda retries, exc: (
        isinstance(exc, JobExecutionError)
        and exc.is_retryable
        and retries < MAX_RETRIES
    )
)
def execute_job(job_id: int, job_run_id: int):
    db = SessionLocal() # worker db session
    job_run = None
    claimed = False

    try:
        message = CurrentMessage.get_current_message()

        current_retries = (
            message.options.get("retries", 0)
            if message is not None
            else 0
)
        job = get_job(db=db, job_id=job_id) 
        job_run = get_one_job_run(db, job_run_id)
        
        if job is None or job_run is None:
            return

        if job_run.job_id != job.id:
            return

        claimed = claim_job_run(db, job_run_id)

        if not claimed:
            return

        print(f'Executing: {job.name}, {job.http_method}, {job.url}')

        try:

            result = run_job(job)

            update_job_run_success(
                db=db,
                job_run=job_run,
                status_code=result["response"].status_code,
                duration_ms=result["duration_ms"]
)

        except JobExecutionError as e:
            retry = should_retry(
                method = job.http_method,
                retryable_failure=e.is_retryable,
                current_retries=current_retries,
                max_retries=MAX_RETRIES
            )

            if retry:
                update_job_run_retrying(
                    db=db,
                    job_run=job_run,
                    error=str(e),
                    duration_ms=e.duration_ms,
                    status_code=e.status_code

                )
                raise
            else:
                update_job_run_failed(
                    db=db,
                    job_run=job_run,
                    error=str(e),
                    duration_ms=e.duration_ms,
                    status_code=e.status_code
                )
    except JobExecutionError:
        raise
    except Exception as e:
        db.rollback()

        if claimed:
            print(f"Internal execution error: {e}")

        # Do not automatically repeat the HTTP request.
        raise

    finally:
        db.close()


# Step 5/5 of JobRun

def run_job(job: Job):
    # validate destination
    try:
        validate_url(job.url)

    except ValueError as e:
        raise JobExecutionError(
            message="URL Validation Failed.",
            duration_ms=0,
            is_retryable=False
        ) from e
    
    start = time.perf_counter()

    # Execute HTTP Request
    try:
        response = httpx.request(
            method=job.http_method.value,
            url=job.url,
            timeout=job.timeout_seconds,
            follow_redirects=False,
            trust_env=False
        )

        duration_ms = round(
            (time.perf_counter() - start) * 1000
        )

        # Classify HTTP failures
        if not 200 <= response.status_code < 400:
            is_retryable = response.status_code in (
                429, 502, 503, 504
            )

            raise JobExecutionError(
                message=f"HTTP: {response.status_code}",
                duration_ms=duration_ms,
                is_retryable=is_retryable,
                status_code=response.status_code
            )

        return {
            "response": response,
            "duration_ms": duration_ms
        }
    
    except httpx.RequestError as e:
        duration_ms = round(
            (time.perf_counter() - start) * 1000
        )

        is_retryable = isinstance(e, (
            httpx.ConnectTimeout,
            httpx.ReadTimeout,
            httpx.ConnectError
        ))
        message = NETWORK_ERROR_MESSAGES.get(
            type(e),
            "HTTP Request Failed."
        )
        raise JobExecutionError(
            message=message,
            duration_ms=duration_ms,
            is_retryable=is_retryable
        ) from None