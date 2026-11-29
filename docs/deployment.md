# Deployment

## Now: Vercel free plan (trials)

Both the frontend and this API run on Vercel's free (Hobby) plan, for a few trials. The
database is Neon (free), files are in Cloudflare R2, rate limits in Upstash Redis (free).

| Piece | Where | Notes |
| --- | --- | --- |
| Frontend (specsentinel-client) | Vercel project | Forwards `/v1/*` to the API project, so both share its domain (cookies work, no CORS) |
| API (this repo) | Vercel project | One Python function: `app.main:app` (`[tool.vercel]` in pyproject.toml, `vercel.json`) |
| Database | Neon, AWS US East 1 | The app uses the **pooled** host; migrations the **direct** one |
| Redis | Upstash | `REDIS_URL=rediss://…` |
| Files (profile images) | Cloudflare R2 | `R2_*` settings; no CORS policy needed |

Hobby is for personal, non-commercial use only.

### API environment variables (Vercel project settings)

Everything in `.env.example`, with these production values:

| Variable | Value |
| --- | --- |
| `APP_ENV` | `production` (refuses to start with weak or missing secrets) |
| `API_URL`, `FRONTEND_URL` | the **frontend's** address, e.g. `https://specsentinel.vercel.app` (the API is reached through it) |
| `COOKIE_DOMAIN` | empty |
| `COOKIE_SECURE` | `true` |
| `ACCESS_TOKEN_SECRET`, `REFRESH_TOKEN_SECRET`, `SESSION_SECRET` | new random values, 32+ characters |
| `DATABASE_URL` | Neon, pooling on: `postgresql+asyncpg://USER:PASSWORD@ep-…-pooler.…neon.tech/neondb?ssl=require` |
| `DATABASE_POOLER` | `true` |
| `TRUST_PROXY_HEADERS` | `true` |
| `REDIS_URL` | Upstash |
| `REQUIRE_EMAIL_VERIFICATION` | `true` (or leave unset: true is the default) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_START_TLS` / `SMTP_USE_TLS` | a **real** mail provider's SMTP (locally it's Mailpit), e.g. Brevo (`smtp-relay.brevo.com`, port 587, `SMTP_START_TLS=true`) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | as in your `.env` |
| `GOOGLE_REDIRECT_URI` | `<API_URL>/v1/auth/google/callback`, i.e. through the frontend's address |
| `R2_*` | as in your `.env` |
| `SUPPORT_EMAIL`, `COMPANY_ADDRESS` | optional (shown in email footers) |
| Not needed on Vercel | `POSTGRES_PASSWORD` (local Docker only), `FORWARDED_ALLOW_IPS` (uvicorn only), `SEED_ADMIN_*` (`poe seed` from your machine) |

Google Cloud Console: add the same `GOOGLE_REDIRECT_URI` to the OAuth client's authorized redirect URIs.

### Frontend environment variables (its Vercel project)

| Variable | Value |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | the frontend's **own** address, e.g. `https://specsentinel.vercel.app` (no `/v1`) |
| `API_PROXY_TARGET` | the API project's address, e.g. `https://specsentinel-api.vercel.app`: the frontend forwards `/v1/*` and `/health` there (`apiRewrites` in the client's `src/lib/api/rewrites.ts`) |

### Migrations

Run from your machine against Neon's **direct** host (pooling off), after every deploy that
adds a migration:

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://USER:PASSWORD@ep-….neon.tech/neondb?ssl=require"
uv run alembic upgrade head
uv run alembic current
Remove-Item Env:DATABASE_URL
```

## What is different on Vercel, and how to undo it

Every Vercel-specific change is a setting whose default is the normal-server behaviour, so
moving to a normal host is mostly a matter of settings. Commits for these start with `Vercel:`
(`git log --grep "^Vercel:"`, in both repos).

| Change | Why | On Vercel | On a normal (always-on) host |
| --- | --- | --- | --- |
| Database behind a transaction pooler (`engine_options` in `app/core/database.py`: no pool of our own, no statement cache, unique statement names) | Each function instance opens its own connections; Neon's pooler keeps them under the limit, but it breaks asyncpg's named statements | `DATABASE_POOLER=true`, pooled Neon host | Unset it; use the direct Neon host (the app keeps its own checked pool) |
| Visitor's IP from `X-Forwarded-For` inside the app (`ProxyHeadersMiddleware` in `app/main.py`) | Rate limits count per IP; without uvicorn's `--proxy-headers` every visitor would share one IP | `TRUST_PROXY_HEADERS=true` | Unset it; run with `uv run poe start` (`--proxy-headers`, `FORWARDED_ALLOW_IPS`) |
| `vercel.json`, `[tool.vercel]` in pyproject.toml | Vercel's entry point and the files left out of the function | Used | Ignored elsewhere; delete when leaving Vercel |
| Mention **digest emails** aren't sent | They're sent by a loop that starts with the server (`run_digests_forever`); serverless has no always-running process | Off (in-app notifications and "immediately" emails still work) | Work again by themselves |
| The frontend forwards `/v1/*` to the API (client repo) | Two `*.vercel.app` addresses are different sites: the sign-in cookies need one | `API_PROXY_TARGET` on the frontend project | Keep it, or use your own domain: `app.` + `api.`, `COOKIE_DOMAIN=.yourdomain.com`, `FRONTEND_URL=https://app.…` (CORS is built in) |

Open points:

- **PDF export without Greek letters.** PDFs need a font with Greek (θ, µ, ≤): the Docker image
  installs DejaVu, but Vercel's runtime has none, so they fall back to Bitstream Vera (no Greek;
  such letters show as boxes). Fix if needed: ship the DejaVu fonts with the app.
- **Request size.** Vercel refuses request bodies over 4.5 MB. Profile photos are cropped in the
  browser to at most 1024×1024 before upload, so they stay well under it.

## Moving to a paid host: checklist

1. Run the API as a normal server: the Docker image, or `uv run poe start`.
2. `DATABASE_URL` → Neon's **direct** host; unset `DATABASE_POOLER`.
3. Unset `TRUST_PROXY_HEADERS`; set `FORWARDED_ALLOW_IPS` to the host's proxy.
4. Domain: frontend at `app.yourdomain.com`, API at `api.yourdomain.com`; `COOKIE_DOMAIN`,
   `API_URL`, `FRONTEND_URL` to match (or keep the frontend's forwarding).
5. Google Cloud Console: the new callback URL.
6. Check that a mention digest arrives (the loop runs again).
7. Delete `vercel.json` and `[tool.vercel]`; update this document.
