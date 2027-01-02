

from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.schemas.user import UserRead
from app.schemas import jobs
from .models import *
from app.db import models
from sqlalchemy import update, func


# Users
#--------------

def create_user(db: Session, name: str, email: str, password_hash: str ) -> User:
    new_user = models.User(
        name=name,
        email=email,
        password_hash = password_hash
    )
    db.add(new_user)
    db.flush()
    return new_user

def get_user_by_email(db: Session, email: str):
    stmt = select(User).where(User.email == email)
    user = db.scalar(stmt)
    return user


def get_user_by_id(db: Session, user_id: int):
    stmt = select(User).where(User.id == user_id)
    return db.scalar(stmt)

# Projects
#--------------

def create_user_project(db: Session, user_id: int, name: str, description: str | None):
    new_project = models.Project(
        owner_id = user_id,
        name=name,
        description=description
    )
    db.add(new_project)
    db.flush()
    return new_project

def get_all_user_projects(db: Session, user_id:int):
    stmt = select(Project).where(Project.owner_id == user_id)
    projects = db.scalars(stmt).all()

    return projects

def get_user_project(requested_id: int,user_id: int, db: Session):
    # User owns project, project.id matches requested_id
    stmt = select(Project).where(Project.owner_id == user_id, Project.id == requested_id)
    project = db.scalar(stmt)

    return project

# Jobs / Project Jobs
#--------------
def create_project_job(db: Session, 
                       project_id: int, name: str, 
                       http_method: str, url: str, timeout_seconds: int):

    new_job = models.Job(
        project_id = project_id,
        name = name,
        http_method=http_method,
        url=url,
        timeout_seconds=timeout_seconds
    )
    db.add(new_job)
    db.flush()

    return new_job

def get_one_project_job(db: Session, user_id: int, 
                    project_id: int, job_id: int):
    stmt = select(Job).join(Project).where(Project.id == project_id, Job.id == job_id, Project.owner_id == user_id)
    job = db.scalar(stmt)

    return job

def get_job_by_ids(db: Session, user_id: int, 
                     job_id: int):
    stmt = select(Job).join(Project).where(Project.owner_id == user_id, Job.id == job_id)
    job = db.scalar(stmt)

    return job

def get_all_project_jobs(db: Session, user_id: int,
                         project_id: int):
    stmt = select(Job).join(Project).where(Project.id == project_id, Project.owner_id == user_id)
    jobs = db.scalars(stmt).all()
    return jobs


# JobRuns
#-----------------
# Step 3/5 of JobRun -> Next: dramatiq/tasks.py
def create_job_run(db: Session, job_id: int):
    new_job_run = models.JobRun(
        job_id = job_id,
        status = JobStatus.QUEUED,
        started_at = None,
        finished_at = None

    )
    db.add(new_job_run)
    db.commit()
    db.refresh(new_job_run)

    return new_job_run

def get_job_run(db: Session, job_id: int, job_run_id: int, user_id: int):
    stmt = select(JobRun).join(Job).join(Project).where(Job.id == job_id, JobRun.id == job_run_id, Project.owner_id == user_id  )
    job_run = db.scalar(stmt)
    return job_run

def get_job(db: Session, job_id: int):
    return db.get(Job, job_id)

def get_one_job_run(db: Session, job_run_id: int):
    return db.get(JobRun, job_run_id)

def get_all_job_runs(db: Session, user_id: int, job_id: int):
    stmt = select(JobRun).join(Job).join(Project).where(
        Job.id == job_id,
        Project.owner_id == user_id
    ).order_by(JobRun.id.desc())

    return db.scalars(stmt).all()


#------------------------
# Worker Operations:
# -----------------------

def update_job_run_success(db: Session, job_run: JobRun, status_code, duration_ms: int):
    job_run.status = JobStatus.SUCCESS
    job_run.status_code = status_code
    job_run.finished_at = datetime.now(timezone.utc)
    job_run.duration_ms = duration_ms
    job_run.error_message = None

    db.commit()
    db.refresh(job_run)
    return job_run

    
def update_job_run_failed(db: Session, job_run: JobRun, error: str, duration_ms: int | None = None, status_code: int | None = None,):
    # Update Job Run! 
    # ...
    job_run.status=JobStatus.FAILED
    job_run.status_code=status_code
    job_run.finished_at = datetime.now(timezone.utc)
    job_run.error_message = error
    job_run.duration_ms = duration_ms

    db.commit()
    db.refresh(job_run)

    return job_run

def update_job_run_running(db: Session, job_run: JobRun):
    job_run.status = JobStatus.RUNNING

    if job_run.started_at is None:
        job_run.started_at = datetime.now(timezone.utc)

    job_run.finished_at = None
    job_run.error_message = None
    job_run.status_code = None
    job_run.duration_ms = None

    db.commit()
    db.refresh(job_run)

    return job_run
def update_job_run_retrying(
    db: Session,
    job_run: JobRun,
    error: str,
    duration_ms: int | None = None,
    status_code: int | None = None
):
    job_run.status = JobStatus.RETRYING
    job_run.status_code = status_code
    job_run.finished_at = None
    job_run.error_message = error
    job_run.duration_ms = duration_ms

    db.commit()
    db.refresh(job_run)

    return job_run



def claim_job_run(db: Session, job_run_id: int) -> bool:
    stmt = (
        update(JobRun)
        .where(
            JobRun.id == job_run_id,
            JobRun.status.in_([
                JobStatus.QUEUED,
                JobStatus.RETRYING
            ])
        )
        .values(
            status=JobStatus.RUNNING,
            started_at=func.coalesce(
                JobRun.started_at, func.now()
            ),
            finished_at=None,
            error_message=None,
            status_code=None,
            duration_ms=None
        )
    )

    result = db.execute(stmt)
    claimed = result.rowcount == 1

    db.commit()

    return claimed