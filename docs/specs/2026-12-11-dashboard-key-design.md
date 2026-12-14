# Dashboard key: a separate secret to read the dashboard

Status: approved (2026-12-11) · Phase 1 of the dashboard access model (phase 2: OIDC identity + roles)

## Intent

Today one shared secret, `TEAM_TOKEN`, does two jobs: it authorizes uploads from the
CLI (`/cli-auth`) and it opens the dashboard (`/login`), which shows every person's
metrics. Everyone who can upload can therefore read the whole team. Phase 1 splits
those jobs: `TEAM_TOKEN` keeps authorizing uploads, and a new `DASHBOARD_KEY`, held by
the manager, is the only secret that opens the dashboard.

## Goals

- `DASHBOARD_KEY` is the only secret `/login` accepts. `TEAM_TOKEN` no longer opens it.
- Page sessions are bound to `DASHBOARD_KEY`: rotating it signs every browser out.
- Without a usable `DASHBOARD_KEY`, the dashboard stays closed (fail closed).
- Uploads (`/cli-auth`, `/api/cli-auth`, `/api/gnomon/ingest`) behave exactly as today.

## Non-goals (phase 2)

- Proof of identity. The CLI sign-in still takes a typed name and email, so someone
  with `TEAM_TOKEN` can still upload as anyone. Phase 2 replaces that with OIDC
  (generic provider, not Google-only).
- Per-person visibility. In phase 1 members see nothing, not even their own metrics;
  phase 2 adds "manager sees everyone, each member sees only themselves".

## Anti-goals

- A deploy that silently keeps the old behavior (anyone with `TEAM_TOKEN` reads
  everything) because nobody set the new variable.
- Breaking uploads on existing deploys.

## Approaches

- **Environment variable `DASHBOARD_KEY` (chosen).** Same pattern as `TEAM_TOKEN`:
  Railway generates it in the template, Docker/VM read it from `.env`, the deploy
  workflow passes it as a secret.
- Key stored in the database and set from a first-run setup screen. Rotates without a
  redeploy, but on a public URL whoever arrives first sets it. Rejected.
- Basic Auth at a reverse proxy. Railway has no such layer, so it breaks the
  one-click deploy. Rejected.

## Behavior (decided with the user)

- **Missing key:** `/login` shows a fixed "this dashboard has no `DASHBOARD_KEY`
  configured" message and accepts no sign-in; dashboard pages keep redirecting to it.
  Chosen over falling back to `TEAM_TOKEN`, which would fail open.

## Calls made by the designer

- `DASHBOARD_KEY` equal to `TEAM_TOKEN` counts as missing (dashboard closed): an equal
  key makes the split meaningless.
- The container still boots without `DASHBOARD_KEY` (`docker-entrypoint.sh` keeps
  requiring only `TEAM_TOKEN`), so uploads keep working while the dashboard is closed.
- A sign-in attempt while the key is missing does not count as a failed attempt.
- `/login` and `/api/cli-auth` each have their own failed-attempt budget per IP
  (`dashboard-key`, `team-token`). Revised after tribunal on PR #134: with one
  shared counter, a valid CLI sign-in by an uploader reset the guesses at
  DASHBOARD_KEY.
- The entrypoint warns at start, without printing the value, when DASHBOARD_KEY is
  unset, empty or equal to TEAM_TOKEN.
- The login form field and its "invalid" message say "dashboard key", not "team token".

## Surface

- Code: `dashboard/src/lib/session.ts` (key binding, verify, error messages),
  `dashboard/src/app/api/login/route.ts`, `dashboard/src/app/login/page.tsx`, a key
  check next to `checkTeamToken` in `dashboard/src/lib/auth.ts`, per-secret budgets in
  `dashboard/src/lib/rate-limit.ts`, and the boot warning in
  `dashboard/scripts/docker-entrypoint.sh`.
- Deploy: `.env.example`, `dashboard/deploy/RAILWAY.md` (template variable; the user
  adds it to the Railway template), `.github/workflows/dashboard-deploy.yml`,
  `dashboard/deploy/docker-compose.yml` / `deploy.sh` where they pass env through,
  `dashboard/playwright.config.ts`, `dashboard/scripts/smoke-e2e.sh`.
- Docs: `docs/teams/dashboard.md`, `dashboard/deploy/README.md`, `README.md` where
  they describe signing in.
- Tests: vitest for session/login/auth, e2e sign-in, deploy shell tests.

## Left to the builder

- Exact copy of the "not configured" message and the form label.
- Whether the "not configured" state hides the form or disables it.
