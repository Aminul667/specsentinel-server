# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Security — do not access secrets

- **NEVER read, open, print, or `cat` the `.env` file** (or any `.env.*` except `.env.example`). It contains live secrets (database URL, token secrets, SMTP password, Google client secret).
- This is enforced by a `permissions.deny` rule in `.claude/settings.json`; treat it as a hard boundary, not a suggestion.
- When you need to know which environment variables exist, read `.env.example` or [app/core/config.py](app/core/config.py) instead.
- Never echo secret values into terminal output, commits, or generated files. Never log one-time tokens, passwords or OAuth details.

## Project overview

`specsentinel-server` is the REST API for SpecSentinel, a web app for authoring NONMEM dataset specifications. The Next.js frontend (`specsentinel-web`) is a separate repo and deployment. The frontend runs at `specsentinel.com` and the API at `api.specsentinel.com`, under `/v1`.

- **Stack:** Python 3.12+ (3.13 locally), FastAPI, Pydantic v2, SQLAlchemy 2.0 (async, asyncpg), Alembic, PostgreSQL, Redis.
- **Package manager / runner:** uv. Tasks are defined in `pyproject.toml` and run with `uv run poe <task>`.

## Commands

| Task | Command |
| --- | --- |
| Start Postgres, Redis, Mailpit, Adminer | `docker compose up -d` |
| Browse the database | Adminer at http://localhost:8081/?pgsql=postgres&username=specsentinel&db=specsentinel (password `specsentinel`; System must be PostgreSQL) or `uv run poe psql` |
| Dev server (reload) | `uv run poe dev` → http://localhost:8000/docs. It uses watchfiles via [app/scripts/dev.py](app/scripts/dev.py); don't switch to `uvicorn --reload`, whose Windows reloader kills `uv`/`poe` |
| Lint / format | `uv run poe lint` / `uv run poe format` |
| Type-check | `uv run poe typecheck` |
| Tests | `uv run poe test` |
| Lint + type-check + tests | `uv run poe check` |
| New migration from model changes | `uv run poe migration "describe change"` |
| Apply migrations | `uv run poe migrate` |
| Export OpenAPI for the frontend | `uv run poe openapi` |
| Create the super admin (`SEED_ADMIN_*`; an existing account is made super admin) | `uv run poe seed` |
| Regenerate project-structure.ini | `uv run poe structure` |
| Preview every email in Mailpit | `uv run poe emails` |

Run `uv run poe check` before considering work done. **After adding, moving or removing any file or folder, run `uv run poe structure`** so [project-structure.ini](project-structure.ini) stays current. Migrations: always review the generated file in `alembic/versions/`, and run `uv run alembic check` to confirm models and migrations match.

## Architecture

- **Entry:** [app/main.py](app/main.py) `create_app()` registers middleware, exception handlers and routers. `lifespan` handles startup/shutdown.
- **Config:** [app/core/config.py](app/core/config.py) `Settings` (pydantic-settings). To add a variable, add a typed field there **and** to `.env.example`.
- **Database:** [app/core/database.py](app/core/database.py) holds the engine (`engine_options()`: our own checked pool, or none behind a transaction pooler when `DATABASE_POOLER` is set, as on Vercel; Alembic uses the same), `SessionLocal`, `Base` (with a naming convention) and `get_db`. **Services commit explicitly** (`await db.commit()`). Register every new module's models in [app/models.py](app/models.py) so Alembic sees them.
- **Modules:** `app/modules/<feature>/` with `router.py` (routes), `schemas.py` (Pydantic request/response), `service.py` (logic, no HTTP) and `models.py` (tables). Add each new router to [app/api/router.py](app/api/router.py).
- **Auth:** our own access token (15 min) and refresh token (7 days) in httpOnly cookies.
  - Tokens are created and checked in [app/core/security.py](app/core/security.py); [app/modules/auth/cookies.py](app/modules/auth/cookies.py) sets the cookies.
  - Refresh tokens are stored in the database and rotated on every refresh, with reuse detection.
  - A `signedIn=1` session-hint cookie (no credentials) is set with the session, re-set by `/auth/me` and cleared on logout or a failed refresh. The frontend's proxy uses it to route between auth and signed-in pages; never trust it for access.
  - Sign-in is by email/password or Google. `REQUIRE_EMAIL_VERIFICATION` decides whether an unverified email can sign in. Code defaults to true; dev `.env` sets false. **Anything that trusts an email address (e.g. accepting an invitation) must check `user.email_verified` itself, whatever that setting is.**
  - Google sign-in uses Authlib with PKCE: [app/modules/auth/google.py](app/modules/auth/google.py).
- **Current user:** use the dependencies in [app/api/deps.py](app/api/deps.py):
  - `CurrentUserDep` gives the `CurrentUser` schema.
  - `CurrentUserModelDep` gives the ORM `User`.
  - `require_permission(Permission.X)` checks platform permissions.
  - **Account roles** (`PlatformRole`): user, admin, super admin, each a set of platform permissions in `PLATFORM_ROLE_PERMISSIONS` (`admin:view`: the admin area and statistics; `users:manage`: block or unblock users, resend verification; `roles:manage`: make or remove admins, super admins only). Check permissions, never role names, so a new role is one row. They never give access to projects (an admin sees counts, not contents). [app/modules/admin/](app/modules/admin/) (`/admin/users`, `/admin/stats`): nobody blocks themselves or changes their own role, only a super admin blocks an admin, the last active super admin can't be blocked or demoted, blocking revokes every session. [app/modules/dashboard/](app/modules/dashboard/) (`GET /dashboard/summary`): the signed-in user's own counts (only what they can see).
  - **Project/study/spec access** (owner/editor/reviewer/viewer → `MEMBER_ROLE_PERMISSIONS` in [app/modules/auth/permissions.py](app/modules/auth/permissions.py)) is checked through the access module (below), not with `require_permission`. Something the user can't see returns **404, not 403**.
- **Projects → studies → specifications** (design: [docs/design/specifications.md](docs/design/specifications.md), Part A built; Part B, the content, still to be discussed). Modules `projects`, `studies`, `specs`.
  - **Every load or list of a project/study/specification goes through [app/modules/access/](app/modules/access/)**: `get_project/get_study/get_spec` (404 if not visible), `visible_*` conditions for lists, `*_roles` for bulk roles. The effective role is the highest of workspace owner/admin, project, study and specification membership. Check actions with `access.require(Permission.EDIT, "...")` (403 with a reason). Never query these tables for a user without it.
  - **Project and study status** (`ProjectStatus`, both): ongoing when created; only the owner changes it (`PUT /projects/{id}/status`, `PUT /studies/{id}/status`, a study's not while its project is completed), completed then re-opened then completed again (`app/shared/status.py`; each change kept in `project_status_changes` / `study_status_changes`). A **completed project or study is read-only**, with everything inside it: `access.lock_of(project, study)` says which locks it, `Access.locked_by` carries it, `member_permissions(role, locked=True)` keeps only view, export and share, and `access.require` answers 409 "This project/study is completed: re-open it" for anything else. Any new place that works out permissions must pass `locked=access.lock_of(project, study) is not None`. Project lists filter with `?status=`.
  - A specification has a free **name** (`spec-1001`; letters, digits, dots, dashes, underscores) and a **first version number** (`start_version`); its versions are `<name>-v<number>`, counting up from that number, built only by `version_label` in `specs/models.py`. Version names are unique in the study (`_check_labels_free` in the specs service, on create, next version and rename; names compare without case). The API still calls the name `identifier`. `GET /studies/{id}/specs` returns each specification with its versions (the study page shows a row per version). There is no dataset type (removed; see TODO.md).
  - A specification starts with **no version** (`current_version`/`current_status` are None); `POST /specs/{id}/versions` creates the next one from its output dataset (wizard step 1); each later step has its own `PUT /specs/{id}/versions/{n}/<section>` and content section. A version's `content` JSON is defined and validated by [app/modules/specs/content.py](app/modules/specs/content.py) (`SpecContent`, `CONTENT_SCHEMA_VERSION`): always write it through those models, and bump the schema version (with a data migration) when its shape changes. **Stored content is validated on every read**, so tightening or changing any rule in `content.py` (not just the shape) needs a data migration that makes existing rows pass, or reading them fails with a 500. Saves of the output and sources send the version `revision` they started from, column changes the `columns_revision` (moved only by column changes); a mismatch is a 409. Row and cell changes don't (they touch only their row). Every save goes through `_save_section`, which locks the version row and re-validates the whole document. [specs/compare.py](app/modules/specs/compare.py) compares two versions (matched by row/column ids) for `GET …/versions/{n}/compare?base=`.
- **Sharing** ([app/modules/sharing/](app/modules/sharing/)): invitations by email to a project, study or specification (72 h, only the invited verified email can accept, token stored hashed) and member management, writing to each level's member table. Routes take the place as `/{projects|studies|specs}/{id}/…` (`SharePath`).
- **Reviews** ([app/modules/reviews/](app/modules/reviews/)): submit a version to reviewers the submitter picks (review permission on that spec, never themselves) or invites by email (a Reviewer invitation to that spec; `spec_review_invitees` until accepted, then `queries.claim_invited_reviews` from `sharing.accept`), withdraw, approve or request changes (the first picked reviewer to decide settles it). `waiting.py` lists the versions waiting for a user's review (the dashboard). `queries.py` reads reviews without importing the specs service, so a version can include them; `access.spec_people` lists everyone with a role on a spec.
- **Comments** ([app/modules/comments/](app/modules/comments/)): threads on a version's cell or row (`row_id`, `column_id` or none), replies, author-only edits, resolve/reopen by anyone who can comment; nothing changes on approved versions. @mentions (`mention_ids`, only people with a role on the spec) are emailed a link to the thread; edits email only the newly mentioned. Request changes needs a comment or an open thread (`open_thread_count`).
- **Programming** ([app/modules/programming/](app/modules/programming/)): on approved versions only. The owner assigns main/QC programmers among people who already have access (no invitations; `assigned` notification). Everyone has a private workspace of row marks (status with fixed colours, optional colour, note, group) in `row_marks` and their own groups (name, colour) in `row_groups`, carried over once to the next approved version (`workspace_starts`; changed rows back to To do). Owners see assignees' counts, never their marks.
- **Exports** ([app/modules/exports/](app/modules/exports/)): a version as Excel, Word or PDF, built on the server from a format-neutral `ExportDocument` (`document.py` → `excel.py` / `word.py` / `pdf.py`, which needs a font with Greek: DejaVu in the image, Arial on Windows; colours from `theme.py`, which reuses the email hex values). Drafts are marked "not approved"; every export is recorded in `spec_exports`.
- **Notifications** ([app/modules/notifications/](app/modules/notifications/)): `inbox.notify(...)` adds an in-app notification (the bell) and emails it (`send_email` is the Notifier call): straight away, except mentions, which follow the user's setting (immediately, in a digest or never). **Every email except the sign-in ones goes through it**; invitations always email (`account_for` finds whether the address has an account to notify). `run_digests_forever` (started in `lifespan`) sends due digests every 5 minutes.
- **Profile** ([app/modules/users/](app/modules/users/)): name, an optional phone number (validated with `phonenumbers`, stored as E.164, only ever returned to the user themselves in `CurrentUser`) and a profile image: `PUT /users/me/image` checks it (JPEG, PNG or WebP, 5 MB), squares and shrinks it to a 256x256 WebP (`images.py`, Pillow; metadata dropped) and stores it in Cloudflare R2 through [app/core/storage.py](app/core/storage.py) (`StorageDep`, boto3; 503 while the R2_* settings aren't set; development uses an R2 bucket too); replacing or removing it deletes our old file, never Google's picture.
- **Workspaces:** each user gets a personal workspace at sign-up ([app/modules/workspaces/](app/modules/workspaces/)). Specs will belong to workspaces, so organizations can be added later without a data migration.
- **Errors:** raise `AppError(status, message)` (add `code="..."` when the frontend must react to that specific error; list codes in `ERROR_CODES` in [app/shared/schemas.py](app/shared/schemas.py)) from [app/core/exceptions/app_error.py](app/core/exceptions/app_error.py). All errors go through [app/core/exceptions/handlers.py](app/core/exceptions/handlers.py), producing `{success: false, message, errorSources, stack?}`. Details are hidden in production unless the error is operational. Database errors are mapped in `db_errors.py`.
- **Responses:** return Pydantic models directly with `response_model=...` (no success envelope). Lists use `Page[T]` (`{data, meta}`) from [app/shared/pagination.py](app/shared/pagination.py) together with `paginate()` from [app/shared/query_builder.py](app/shared/query_builder.py).
- **Email:** inject `NotifierDep` and call a method such as `notifier.verification_email(...)` (for anything but sign-in emails, through `inbox.notify`, so it's also an in-app notification). Emails are sent in the background after the response. Locally they arrive in Mailpit at http://localhost:8026; `uv run poe emails` sends one of every template there to preview them.
  - Every template extends [templates/base.html](app/modules/notifications/templates/base.html) (teal header with the embedded logo, white body, dark teal footer) and fills its blocks: `preheader`, `eyebrow`, `headline`, `content`, `footer_reason`.
  - Build content from the macros in [_components.html](app/modules/notifications/templates/_components.html): `ui.button`, `ui.tip`, `ui.features`, `ui.divider`, `ui.link_fallback`. Use tables and inline styles only.
  - Colours come from [email_theme.py](app/modules/notifications/email_theme.py) (`colors.primary`…), never hex in templates. They mirror the client's `globals.css` tokens in hex (email clients can't read oklch/CSS variables): **when a token changes in the client, update it there too.**
  - Every new template needs a plain-text `text=` version and an entry in `app/scripts/preview_emails.py` and `tests/modules/notifications/test_email_templates.py`.
- **Middleware**, in request order: (only with `TRUST_PROXY_HEADERS`, on serverless hosts: the visitor's IP from `X-Forwarded-For`) → request ID + access log → CORS (only `FRONTEND_URL`) → Origin check (CSRF) → session (Google sign-in state only) → rate limit (slowapi, Redis).
- **Rate limits:** `@limiter.limit("10/15 minutes")` on the route, which must accept `request: Request`. Named limits are in [app/core/rate_limit.py](app/core/rate_limit.py). `limiter.limit` counts per URL, so a route with an id in its path (`/specs/{id}/…`) needs a shared limit instead (`invitations_limit`, `exports_limit`), which counts per client across all ids and routes using it.

## Conventions

- **Commit every change, on the current branch.** When a change is finished and its checks pass, commit it in the repo it belongs to: backend changes in this repo (specsentinel-server), frontend changes in specsentinel-client; a change touching both gets one commit in each. Commit to whatever branch is checked out: never create, switch or merge branches (the user makes their own) and never push unless asked. Stage only the files of that change, never `.env*` files.
- **Remove what a change makes unnecessary.** When an approach or feature changes, delete the code it no longer needs in the same change: unused components, helpers, constants, schemas, API fields and endpoints, tests, docs, and dummy or placeholder code. Search for the old names before finishing; stored data that loses a field gets a migration. Leftovers are a bug, not a cleanup for later.
- **No duplicate code: make it reusable.** When markup, styling (long class strings), logic or structure would appear a second time, extract a reusable component, hook or helper and use it everywhere (client: `src/components/shared/` when used across features, the feature's `components/` within one; server: a shared function or module). Look for an existing one before writing new code.

- JSON is camelCase, Python is snake_case: every schema extends `ApiModel` ([app/shared/schemas.py](app/shared/schemas.py)).
- Separate input and output schemas (`XCreate`, `XUpdate`, `XRead`).
- **Give every route a docstring whose first sentence says what it does.** It's shown on `/docs`, in the generated frontend code and in the client's API_COVERAGE.md.
- Pass `responses=ERROR_RESPONSES` to every router so error types reach the generated frontend client.
- Operation IDs are `<tag>-<function name>`, so function names become the frontend client's function names. Name route functions deliberately.
- **API changes must be additive** (the frontend deploys separately): add optional fields and new endpoints, and never rename or remove ones the live frontend uses. Breaking changes go to `/v2`.
- Store enums with `str_enum(...)` from [app/shared/models.py](app/shared/models.py) (VARCHAR, not native PG enums).
- Use `http.HTTPStatus` or plain ints for status codes; status codes and messages are shown to users, so keep messages clear.
- Tests:
  - Use the `client`, `db`, `outbox` and `make_user` fixtures from [tests/conftest.py](tests/conftest.py).
  - Tests needing the database use the `db` fixture. They skip when Postgres isn't running, and fail in CI (`REQUIRE_DB=1`).
- Track follow-up technical debt in [TODO.md](TODO.md).
- **Deployment** (now Vercel's free plan, for trials): [docs/deployment.md](docs/deployment.md). Anything done only for a host is a setting whose default is the normal-server behaviour, recorded in that document's "What is different" table, in commits starting with `Vercel:`.
