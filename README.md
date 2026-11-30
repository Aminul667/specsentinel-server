# SpecSentinel API

The REST API for SpecSentinel, a web app for authoring NONMEM dataset specifications.
Built with FastAPI, SQLAlchemy 2.0 (async), PostgreSQL and Redis.

## Requirements

- [uv](https://docs.astral.sh/uv/). It also installs the right Python version automatically.
- [Docker Desktop](https://www.docker.com/products/docker-desktop/), for Postgres, Redis and Mailpit.

## First-time setup

Run these once, from the project folder:

```bash
cp .env.example .env          # then fill in real values: POSTGRES_PASSWORD (also in DATABASE_URL), Google sign-in…
docker compose up -d          # start Postgres, Redis, Mailpit and Adminer
uv sync                       # install dependencies
uv run poe migrate            # create the database tables
```

Optional: set `SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD` in `.env`, then run `uv run poe seed` to create a platform admin.

## Running the project

1. Start **Docker Desktop**, if it isn't running.
2. Start the services and the API:

   ```bash
   docker compose up -d       # Postgres, Redis, Mailpit, Adminer
   uv run poe dev             # API with auto-reload
   ```

3. Open:

   | URL | What it is |
   | --- | --- |
   | http://localhost:8000/docs | Interactive API docs: call every endpoint from the browser |
   | http://localhost:8026 | Mailpit inbox: every email the API sends arrives here |
   | http://localhost:8000/health/ready | Whether the database and Redis are reachable |
| http://localhost:8081/?pgsql=postgres&username=specsentinel&db=specsentinel | Adminer: browse and edit the database (password `specsentinel`; see [Viewing the database](#viewing-the-database)) |

Stop the API with `Ctrl+C`. `docker compose down` stops the containers; your data is kept.

### After pulling new code

```bash
uv sync                       # install new dependencies, if any
uv run poe migrate            # apply new database migrations, if any
uv run poe dev
```

## Trying it out

In http://localhost:8000/docs, start with **`POST /v1/auth/signup`** with
`{"name": "Your Name", "email": "you@example.com", "password": "at-least-10-chars"}`.

**If `REQUIRE_EMAIL_VERIFICATION=false`** (the development default in `.env.example`), you're
signed in straight away. Go to step 3.

**If it's `true`**, you must verify first:

1. Open Mailpit (http://localhost:8026) and copy the `token=...` value from the verification link.
   The link itself points to the frontend, which may not be running.
2. **`POST /v1/auth/verify-email`** with `{"token": "<that token>"}`. You're now signed in,
   because the browser holds the login cookies.
3. **`GET /v1/auth/me`** returns your account.

## Email verification setting

`REQUIRE_EMAIL_VERIFICATION` in `.env` controls whether users must verify their email before
signing in:

| | `true` (default if not set) | `false` (development) |
| --- | --- | --- |
| After sign-up | "Check your email"; not signed in | Signed in immediately |
| Unverified users can log in | No | Yes |
| Verification email sent | Yes | Yes (users can verify later) |
| Signing up with a registered email | Same response as a new sign-up (doesn't reveal the account) | `409 already exists` |

The sign-up response has `verificationRequired` to tell the frontend which case it is.
**Turn it on before public launch.** Invitations will always require a verified email,
whatever this setting is.

## Viewing the database

Open **Adminer**, the equivalent of `prisma studio`, with this link, which pre-selects PostgreSQL:
**http://localhost:8081/?pgsql=postgres&username=specsentinel&db=specsentinel**
and enter the password `specsentinel`.

If you open plain http://localhost:8081 instead, change **System** from MySQL (Adminer's
default) to **PostgreSQL**, or you'll get "Connection refused". The login details:

| Field | Value |
| --- | --- |
| System | PostgreSQL |
| Server | `postgres` |
| Username / Password | `specsentinel` / your `POSTGRES_PASSWORD` from `.env` |
| Database | `specsentinel` (tests use `specsentinel_test`) |

Click a table, then **Select data** to browse rows. You can also edit rows or run SQL with
**SQL command**.

Prefer a terminal? `uv run poe psql` opens a SQL shell (`\dt` lists tables, `\q` quits).

## Common tasks

| Task | Command |
| --- | --- |
| Run the API (auto-reload) | `uv run poe dev` (another port: `uv run poe dev --port 8001`) |
| Lint + type-check + tests | `uv run poe check` |
| Tests only | `uv run poe test` |
| Lint / format | `uv run poe lint` / `uv run poe format` |
| New migration from model changes | `uv run poe migration "add specs table"` |
| Apply migrations | `uv run poe migrate` |
| Export OpenAPI for the frontend | `uv run poe openapi` |
| Create a platform admin | `uv run poe seed` |
| SQL shell on the dev database | `uv run poe psql` |
| List all tasks | `uv run poe --help` |

Tests that need the database are skipped when Postgres isn't running. Run `docker compose up -d` first to run them all.

## Local ports

| Service | Port |
| --- | --- |
| API | 8000 |
| PostgreSQL | 5432 |
| Redis | 6379 |
| Mailpit SMTP / web inbox | 1026 / 8026 |
| Adminer (database browser) | 8081 |

Mailpit uses 1026/8026 instead of its default 1025/8025, so it doesn't clash with another project's Mailpit.

## Google sign-in

Email and password sign-in works without any setup. Google sign-in needs real credentials:

1. In Google Cloud Console, create an **OAuth client ID** of type *Web application*.
2. Add these authorized redirect URIs:
   - `http://localhost:8000/v1/auth/google/callback` (local)
   - `https://api.specsentinel.com/v1/auth/google/callback` (production)
3. Put the client ID and secret in `.env` as `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.

The frontend starts Google sign-in by navigating the browser (not `fetch`) to
`/v1/auth/google/login?next=/some/path`.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `/health/ready` reports `unavailable` | Docker Desktop or the containers aren't running: start Docker Desktop, then `docker compose up -d` |
| `port is already allocated` from `docker compose up` | Another program uses that port. Stop it, or change the host port in `docker-compose.yml` (and `.env`) |
| App stops at startup with a settings error | A required value is missing or invalid in `.env`. Compare it with `.env.example` |
| Dev server stops when you edit code | Use `uv run poe dev`, not `uvicorn --reload`: on Windows uvicorn's reloader also stops `uv`/`poe` (see [app/scripts/dev.py](app/scripts/dev.py)) |
| Editor shows "package not installed" | Select `.venv` in this folder as the Python interpreter in your editor |

## Frontend integration notes

- Send requests with `credentials: "include"`. Auth uses httpOnly cookies.
- **On `401`**, call `POST /v1/auth/refresh` once, then retry the request. If the refresh also returns `401`, send the user to the login page.
- **On `409` from `/refresh`**, another tab refreshed at the same moment. Retry the original request; the new cookies are already set.
- Error responses always have the shape `{ success: false, message, errorSources: [{ path, message }] }`.

See [CLAUDE.md](CLAUDE.md) for architecture and conventions.
