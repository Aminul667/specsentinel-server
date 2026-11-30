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

- [ ] **Background jobs.** Emails use FastAPI `BackgroundTasks` (no retries, lost if the process stops). Move to `arq` + Redis now that invitations and notifications matter (and the notification digests with it).
- [ ] **Deployment.** For now: Vercel free plan for trials ([docs/deployment.md](docs/deployment.md)). When moving to a paid host, follow its "Moving to a paid host" checklist, and add `.github/workflows/deploy.yml` (build the Docker image, run `alembic upgrade head` as a release step, deploy).
- [ ] **Publish `openapi.json`** from CI to where the frontend repo's `pnpm gen:api` can fetch it (staging URL or release artifact).
- [ ] **Error tracking** (e.g. Sentry) for non-operational errors.
- [ ] **authlib deprecation warning** about its internal `httpx` import: upstream issue; revisit when upgrading authlib.

## Features (not started)

- [ ] **A workspace row in several groups** (discussed 2026-11-29, if needed). Today a row's
  marks have one `group_id` (`RowMark`), so a row is in one group at most. Plan: a link table
  (row, group, user) instead of `group_id`, migrated from it; deleting a group only drops its
  links. The marks update gets "add to group" / "remove from group" for the selected rows
  instead of setting the group. Right-click > Group: each group ticked (all selected rows in
  it), dashed (some) or empty, clicking adds or removes; "New group…" adds without moving;
  "Remove from all groups". The marker by the row number: one layers icon per group in its
  colour (up to 3, then "+n"), names on hover. A row shows in every one of its groups'
  sections, same marks. Open questions: that marker or one icon with a count; whether the
  Group list stays open to tick several; a limit per row.
- [ ] **Dataset type was removed (2026-11-29)**, for the user to decide whether it comes back.
  Specifications had a dataset type (PopPK `PPK`, PK/PD `PKPD`, exposure-response `ER`, other
  `OTH`), one per type in a study, and their name was built from it (`SPEC-1001-PPK`). They're
  now named freely (`spec-1001`) with a first version number; existing ones kept the name
  their type gave them. Bring it back (as an optional field) only if the NONMEM design below
  needs it, e.g. for templates or checks per kind of dataset. Migration `b756eae65c43`.
- [ ] **NEXT: design discussion on the NONMEM content of a specification** (design doc part B: B2 content format, B3 consistency hints, B5 PopPK template, B6 open questions). Agree what a variable means to NONMEM: its NONMEM name, kept or dropped (`=DROP`), aliases, required items (`ID`, `TIME`, `DV`…), name rules. It unlocks the `$INPUT` export, consistency checks, the PopPK template and a Number column type. Start with a short list of questions for the user.
- [ ] Library (global + workspace): reusable variables, derivations and codelists
- [ ] Spec templates + NONMEM profile (to be discussed: design doc part B)
- [ ] Configurable columns (standard column sets)
- [ ] Exports: the `$INPUT` line (Word, Excel and PDF are built) — `app/modules/exports/`
- [ ] Compare a version with an earlier one

## Notifications

- [ ] **Clean up old notifications.** The `notifications` table only grows: delete read ones after some months (with the expired-rows job above).
- [ ] **Digests run in the API process** (`run_digests_forever`, every 5 minutes). Move it to the background-job worker once there is one.
