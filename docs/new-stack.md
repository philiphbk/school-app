# GISL development foundation

The new workspace uses Next.js and TypeScript in `apps/web`, FastAPI in `apps/api`, and PostgreSQL. This first increment exposes a setup preview and verifies the connection from the web app through the API to PostgreSQL. Use it with a development database while the school workflows are being built.

## Run locally

Use Node 24 (any release from 20.9 works), Python 3.12, uv and Docker Compose. From the repository root, start the development database.

```sh
docker compose up -d db
```

The database listens on port 5432. If another PostgreSQL already uses that port, set `GISL_DB_PORT` to a free port, such as `GISL_DB_PORT=5433 docker compose up -d db`, and use the same port in `DATABASE_URL` below.

Run the API in a second terminal. These credentials are for the local Compose database.

```sh
cd apps/api
uv sync --locked
export DATABASE_URL=postgresql://gisl:gisl_local@127.0.0.1:${GISL_DB_PORT:-5432}/gisl
uv run --locked alembic upgrade head
uv run --locked uvicorn gisl_api.main:app --reload
```

Alembic manages the schema. Add a revision with `uv run --locked alembic revision -m "describe the change"` and apply it with `alembic upgrade head`. The API reports ready only when the database is at the migration head of the running build.

Run the frontend in a third terminal.

```sh
cd apps/web
npm ci
cp .env.local.example .env.local
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). The workspace shows whether the API and PostgreSQL respond. You can also request `/api/readiness` on the web app. A working connection returns HTTP 200 with `{"status":"ok"}`. An unavailable API or database returns HTTP 503. The API also exposes `/health/live` for process liveness and `/health/ready` for database readiness.

## Checks

Run the API tests from `apps/api`. The database tests need their own database, because they reset its migration state.

```sh
docker compose exec db psql -U gisl -c "CREATE DATABASE gisl_test"
TEST_DATABASE_URL=postgresql://gisl:gisl_local@127.0.0.1:${GISL_DB_PORT:-5432}/gisl_test \
  uv run --locked pytest
```

Without `TEST_DATABASE_URL` the database tests are skipped. Check the web app with `npm run typecheck` and `npm run build` in `apps/web`.

With all three services running, `scripts/smoke.sh` checks liveness and readiness over HTTP. Stop the database with `docker compose stop db` and run `scripts/smoke.sh --expect-down` to confirm that the API and web app both return 503.

`scripts/restore-drill.sh` dumps the Compose database, restores the dump into a fresh database and compares exact row counts per table and the schema revision. It prints how long the dump and restore took. It only reads the source database and drops the drill copy afterwards. Run it after loading data that is representative in size, and record the timings with each release.

CI in `.github/workflows/ci.yml` runs the API tests against PostgreSQL, the web typecheck and build, both smoke modes and the restore drill.

## Hosting layout

For the pilot, use a public Next.js web service, a private FastAPI service and managed PostgreSQL in the same Render workspace and region. `render.yaml` describes this layout as a Render Blueprint. It sets `GISL_API_URL` on the web service to the API’s private host and port, sets `DATABASE_URL` on the API service to the PostgreSQL internal connection URL, runs migrations before each API deploy and uses `/api/readiness` as the web service health check. `GISL_API_URL` accepts a full URL or a bare host and port.

The region and plans in the Blueprint are starting values. Confirm the region with the school for data location and latency, and choose plans that have the backup and recovery the pilot needs before loading real pupil data. The existing Railway entry point still serves the legacy app.
