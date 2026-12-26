Run the endpoint suite from the repository root:

```sh
#Minimized..
backend/.venv/bin/python -m pytest -q
#Detailed..
uv run python -m pytest -v    

```

The suite targets `app.main:app`, the entry point used by `backend/server.py`.
Each test gets a fresh in-memory SQLite database with foreign keys enabled.
Test settings replace database and signing-key environment variables before
application imports. Authentication uses real password hashes and JWTs.
Only background job submission is mocked; no PostgreSQL, Redis, worker, or
outbound HTTP requests are required. SQLite tests do not validate PostgreSQL
migrations or worker execution.

Coverage includes health, public user listing, registration, login, current user,
projects, project jobs, and starting job runs. Tests check response data,
persistence, validation, authentication, ownership boundaries, and queue arguments.

Use `--runxfail` to see these as regular failures. Markers are strict, so a fix
that makes a case pass requires removing its marker. Application code is unchanged.

