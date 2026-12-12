# Deployment

## Now: Vercel free plan (trials)

Both the frontend and this API run on Vercel's free (Hobby) plan, for a few trials, on
subdomains of heddlebits.com. The database is Neon (free), files are in Cloudflare R2, rate
limits in Upstash Redis (free).

| Piece | Where | Notes |
| --- | --- | --- |
| Frontend (specsentinel-client) | Vercel project, `https://specsentinel.heddlebits.com` | Calls the API at its own subdomain (CORS allows only this origin) |
| API (this repo) | Vercel project, `https://api.specsentinel.heddlebits.com` | One Python function: `app.main:app` (`[tool.vercel]` in pyproject.toml, `vercel.json`) |
| Database | Neon, AWS US East 1 | The app uses the **pooled** host; migrations the **direct** one |
| Redis | Upstash | `REDIS_URL=rediss://…` |
| Files (profile images) | Cloudflare R2 | `R2_*` settings; no CORS policy needed |

Hobby is for personal, non-commercial use only.

**Domains.** Each Vercel project: Settings > Domains > add its subdomain; add the CNAME record
Vercel shows to heddlebits.com's DNS (HTTPS follows by itself). The API is nested under the
app's subdomain so the sign-in cookies can be shared with `COOKIE_DOMAIN=.specsentinel.heddlebits.com`
(both hosts, nothing else of heddlebits.com). Both hosts are the same site, so `SameSite=Lax`
cookies go with the frontend's API calls; the refresh cookie stays on the API host.

### API environment variables (Vercel project settings)

Everything in `.env.example`, with these production values:

| Variable | Value |
| --- | --- |
| `APP_ENV` | `production` (refuses to start with weak or missing secrets) |
| `API_URL` | `https://api.specsentinel.heddlebits.com` |
| `FRONTEND_URL` | `https://specsentinel.heddlebits.com` |
| `COOKIE_DOMAIN` | `.specsentinel.heddlebits.com` |
| `COOKIE_SECURE` | `true` |
| `ACCESS_TOKEN_SECRET`, `REFRESH_TOKEN_SECRET`, `SESSION_SECRET` | new random values, 32+ characters |
| `DATABASE_URL` | Neon, pooling on, pasted as Neon shows it (`postgresql://…-pooler…?sslmode=require&channel_binding=require`): the server turns it into the asyncpg form itself (`asyncpg_url` in `app/core/config.py`) |
| `DATABASE_POOLER` | `true` |
| `TRUST_PROXY_HEADERS` | `true` |
| `REDIS_URL` | Upstash |
| `REQUIRE_EMAIL_VERIFICATION` | `true` (or leave unset: true is the default) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_START_TLS` / `SMTP_USE_TLS` | a **real** mail provider's SMTP (locally it's Mailpit), now Gmail: `smtp.gmail.com`, port 587, `SMTP_START_TLS=true`, `SMTP_USE_TLS=false`, `SMTP_USER` and the sender in `SMTP_FROM` = the Gmail address (`SMTP_FROM` as `SpecSentinel <you@gmail.com>`, the address in `< >`, typed **without quotes**: Vercel keeps them as part of the value), `SMTP_PASSWORD` = a Google **app password** (needs 2-Step Verification; about 500 emails a day). For real users: a mail provider with heddlebits.com verified as the sending domain |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | as in your `.env` |
| `GOOGLE_REDIRECT_URI` | `https://api.specsentinel.heddlebits.com/v1/auth/google/callback` |
| `R2_*` | as in your `.env` |
| `SUPPORT_EMAIL`, `COMPANY_ADDRESS` | optional (shown in email footers) |
| Not needed on Vercel | `POSTGRES_PASSWORD` (local Docker only), `FORWARDED_ALLOW_IPS` (uvicorn only), `SEED_ADMIN_*` (`poe seed` from your machine) |

Google Cloud Console: add the same `GOOGLE_REDIRECT_URI` to the OAuth client's authorized redirect URIs.

### Frontend environment variables (its Vercel project)

| Variable | Value |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | `https://api.specsentinel.heddlebits.com` (no `/v1`) |
| `API_PROXY_TARGET` | empty: with the API on its own subdomain nothing is forwarded (it's for a setup without a domain: the frontend then forwards `/v1/*` and `/health` to the API's `*.vercel.app` address, `apiRewrites` in the client's `src/lib/api/rewrites.ts`) |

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
| The frontend can forward `/v1/*` to the API (client repo, `API_PROXY_TARGET`) | Only for a setup without a domain: two `*.vercel.app` addresses are different sites, so the sign-in cookies would need one | Not used (own subdomains) | Not needed |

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
4. Point `api.specsentinel.heddlebits.com` at the new host (the domains and cookie settings
   stay the same).
5. If the API's address changes: `API_URL`, `GOOGLE_REDIRECT_URI` and the Google Cloud Console
   callback URL.
6. Check that a mention digest arrives (the loop runs again).
7. Delete `vercel.json` and `[tool.vercel]`; update this document.
