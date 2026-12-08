# GISL development foundation

The new workspace uses Next.js and TypeScript in `apps/web`, FastAPI in `apps/api`, and PostgreSQL. This first increment exposes a setup preview and verifies the connection from the web app through the API to PostgreSQL. Use it with a development database while the school workflows are being built.

## Run locally

Use Node 20.9 or newer, Python 3.12, uv and Docker Compose. From the repository root, start the development database.

```sh
docker compose up -d db
```

Run the API in a second terminal. These credentials are for the local Compose database.

```sh
cd apps/api
uv sync --locked
DATABASE_URL=postgresql://gisl:gisl_local@127.0.0.1:5432/gisl \
  uv run --locked uvicorn gisl_api.main:app --reload
```

Run the frontend in a third terminal.

```sh
cd apps/web
npm ci
cp .env.local.example .env.local
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). The workspace shows whether the API and PostgreSQL respond. You can also request `/api/readiness` on the web app. A working connection returns HTTP 200 with `{"status":"ok"}`. An unavailable API or database returns HTTP 503. The API also exposes `/health/live` for process liveness and `/health/ready` for database readiness.

## Hosting layout

For the pilot, use a public Next.js web service, a private FastAPI service and managed PostgreSQL in the same Render workspace and region. Set `GISL_API_URL` on the web service to the API’s internal URL and `DATABASE_URL` on the API service to the PostgreSQL internal connection URL. Set the public web service’s readiness path to `/api/readiness`. Configure the web and API service root directories as `apps/web` and `apps/api`. The existing Railway entry point still serves the legacy app.
