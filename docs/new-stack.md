# GISL results workspace

The results workspace uses Next.js and TypeScript in `apps/web`, FastAPI in `apps/api`, and PostgreSQL. It covers the end-of-term results journey: term and roster setup, teacher marksheets, headteacher review and approval, release to verified guardians, corrections and promotion. Use it with a development or staging database until the pilot gates in the product plan are met.

## How the workflow fits together

1. The results coordinator sets up the year and term, classes, subjects, pupils (CSV import with preview), staff invitations, teacher assignments and the subjects each class takes. Each class and subject gets a marksheet.
2. Teachers enter or import marks, save drafts and submit. A marksheet must have an entry or a status (absent or exempt) for every pupil before it can be submitted. Blank is never treated as zero.
3. The approver reviews each class, returns marksheets with a reason or approves the class. Approval freezes one report per pupil as an immutable snapshot.
4. The approver confirms the release. Only then can linked guardians see the reports. Guardians see only released snapshots of their own linked children.
5. To change a released report, the approver opens a correction. Teachers fix the reopened subjects and the approver approves a new version with a reason. Guardians keep the earlier version until the new one is released; staff can see every version.
6. At the end of the year an administrator previews and runs promotion once. Promotion adds next year's enrolments and never changes earlier ones, so released reports keep their class and cohort.

The API (`apps/api/gisl_api`) owns every rule: access checks in `security.py`, report calculations in `reporting.py`, and the routes in `routes/`. The web app forwards browser requests through `/api/v1/*` to the private API and renders reports with one component, `components/report-card.tsx`, for screen and print.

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
export GISL_COOKIE_SECURE=false  # local http only; leave unset in staging and production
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

Open [http://localhost:3000](http://localhost:3000). [http://localhost:3000/status](http://localhost:3000/status) shows whether the API and PostgreSQL respond. You can also request `/api/readiness` on the web app. A working connection returns HTTP 200 with `{"status":"ok"}`. An unavailable API or database returns HTTP 503. The API also exposes `/health/live` for process liveness and `/health/ready` for database readiness.

## Schools and accounts

Create a school and invite its first administrator from `apps/api`:

```sh
uv run --locked python -m gisl_api.cli create-school --name "GISL Schools" --slug gisl \
  --admin-email head@example.com --admin-name "Head Teacher"
```

The command prints a one-time `/invite/...` path. Open it on the web app to set a password. The administrator then invites staff from Setup, and staff with the coordinator or approver role invite guardians from a pupil's page. Invitations work once and expire after 14 days. When email is set up (see Settings), the workspace emails each invitation and shows whether it was delivered. Without email, share the printed link through a channel the school trusts.

For a demo with invented pupils and marks, run `uv run --locked python -m gisl_api.cli seed-demo --password "<10+ characters>"`. It creates the `demo` school with administrator, approver, coordinator, two teachers, a bursar and one guardian under `@demo.gisl.test`. Never run it against a database with real records.

Roles: **admin** (everything, including roles and promotion), **coordinator** (setup, imports, overview), **approver** (review, return, approve, release, corrections, grading policy), **teacher** (assigned marksheets; class teachers also take the daily register and write report comments), **bursar** (fees, payments, receipts and reconciliation; no access to marks) and **guardian** (released reports, fees and receipts of linked children).

## Decisions waiting for GISL

The grading policy starts with placeholder values: CA out of 40, exam out of 60, grade bands A 70, B 60, C 50, D 45, E 40, F 0, absent subjects left out of the average, and averages and percentages rounded half up to one decimal place. Positions use 1, 2, 2, 4 ranking. A third-term report adds a cumulative table from the pupil's released first- and second-term reports. Confirm each rule against GISL's signed-off examples, publish the school's policy from Setup and update the golden cases in `apps/api/tests/test_reporting.py`. Also confirm the report layout and signature presentation, and the lower-school promotion rule before running promotion with real pupils.

The API draws official report PDFs and payment receipts from the stored data, with the school details and logo from Setup. The browser's print dialog still works for the on-screen report.

Fee amounts, invoice titles and the date the school goes live with online payment are also GISL's decisions. Run a full term in Paystack test mode and reconcile it against the Paystack dashboard before switching to a live key.

## Settings

Set these on the API service. All are optional unless noted.

| Setting | Purpose |
| --- | --- |
| `GISL_PUBLIC_URL` | The web app's public address, such as `https://results.gislschools.com`. Needed for links in emails and for the Paystack return page. |
| `GISL_MAIL_BACKEND` | `smtp` to send email, `file` to write messages to `GISL_MAIL_DIR` for local testing, or `disabled` (default). |
| `GISL_SMTP_HOST`, `GISL_SMTP_PORT`, `GISL_SMTP_USERNAME`, `GISL_SMTP_PASSWORD`, `GISL_SMTP_SECURITY` (`starttls`, `ssl` or `none`) | The school's mail provider. Keep the password in the host's secret store. |
| `GISL_MAIL_FROM` | Sender, such as `GISL Schools <results@gislschools.com>`. |
| `GISL_OUTBOX_WORKER`, `GISL_OUTBOX_INTERVAL_SECONDS` | The background sender is on by default and checks every 10 seconds. Failed messages retry after 1, 5, 15, 60 and 240 minutes, then show as failed in Setup. |
| `GISL_TIMEZONE` | The school's time zone for "today" in registers and payments. Defaults to `Africa/Lagos`. |
| `GISL_PAYSTACK_SECRET_KEY` | Turns on online payment. A test key (`sk_test_…`) moves no real money. |
| `GISL_PAYSTACK_ALLOW_LIVE` | Must be `true` before a live key (`sk_live_…`) is accepted. |

In the Paystack dashboard, set the webhook URL to `<GISL_PUBLIC_URL>/api/v1/webhooks/paystack`. The web app forwards the signed request to the private API, which checks the signature, then asks Paystack about the transaction itself before it issues a receipt. A receipt is made only when the amount, currency and reference match, and only once, however many times the guardian's return and the webhook arrive. Anything that doesn't match waits on the Fees → Online payments page for the bursar.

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

CI in `.github/workflows/ci.yml` runs ruff, a check that the migrations match the models, the API tests against PostgreSQL (golden reporting cases plus end-to-end journeys and access rules), the web typecheck and build, both smoke modes and the restore drill.

## Hosting layout

For the pilot, use a public Next.js web service, a private FastAPI service and managed PostgreSQL in the same Render workspace and region. `render.yaml` describes this layout as a Render Blueprint. It sets `GISL_API_URL` on the web service to the API’s private host and port, sets `DATABASE_URL` on the API service to the PostgreSQL internal connection URL, runs migrations before each API deploy and uses `/api/readiness` as the web service health check. Session cookies are `Secure` unless `GISL_COOKIE_SECURE=false`, so serve the web app over HTTPS. `GISL_API_URL` accepts a full URL or a bare host and port.

The region and plans in the Blueprint are starting values. Confirm the region with the school for data location and latency, and choose plans that have the backup and recovery the pilot needs before loading real pupil data. The existing Railway entry point still serves the legacy app.
