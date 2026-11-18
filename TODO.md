# TODO

Tracked technical debt and follow-up work.

## Auth

- [ ] **Turn email verification on before public launch:** `REQUIRE_EMAIL_VERIFICATION=true` in production (startup logs a warning while it's off).
- [ ] **Per-email rate limits.** Login, forgot-password and resend-verification are limited per IP only. Add a per-email limit (e.g. a Redis counter in the service) so one account can't be targeted from many IPs.
  - Files: [app/core/rate_limit.py](app/core/rate_limit.py), [app/modules/auth/service.py](app/modules/auth/service.py)
- [ ] **Clean up expired rows.** `refresh_tokens` and `auth_tokens` grow forever. Add a scheduled job (arq) that deletes rows expired more than ~30 days ago.
- [ ] **Breached-password check** (optional): reject passwords found in known breaches (k-anonymity range API).
- [ ] **"Sign out everywhere" endpoint** and a session list (device, IP, last used) from `refresh_tokens`.

## Infrastructure

- [ ] **Background jobs.** Emails use FastAPI `BackgroundTasks` (no retries, lost if the process stops). Move to `arq` + Redis once invitations and notifications matter.
- [ ] **Deployment.** Hosting target not chosen yet. Add `.github/workflows/deploy.yml` (build the Docker image, run `alembic upgrade head` as a release step, deploy) once decided.
- [ ] **Publish `openapi.json`** from CI to where the frontend repo's `pnpm gen:api` can fetch it (staging URL or release artifact).
- [ ] **Error tracking** (e.g. Sentry) for non-operational errors.
- [ ] **authlib deprecation warning** about its internal `httpx` import: upstream issue; revisit when upgrading authlib.

## Features (not started)

- [ ] Specs, versions and locking — `app/modules/specs/`
- [ ] Sharing: members + email invitations — `app/modules/sharing/`
- [ ] Reviews and approval — `app/modules/reviews/`
- [ ] Library (global + workspace) — `app/modules/library/`
- [ ] Spec templates + NONMEM profile — `app/modules/spec_templates/`
- [ ] Configurable columns — `app/modules/columns/`
- [ ] Exports: Word, Excel, `$INPUT` — `app/modules/exports/`
