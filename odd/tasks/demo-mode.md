# Feature: demo-mode — a public, read-only dashboard with a fictional team, for the Railway template's demo project
Branch: `libreville/demo-mode` (from `origin/main` 2ad063f) · Delivery: ask-on-risk (forecast ~450 authored lines) · Test runner: `cd dashboard && pnpm vitest run` (+ `bash deploy/tests/entrypoint_test.sh`, `pnpm exec tsc --noEmit`)

## Specs

Source: the user's requests (L1-L3) and the proposal they accepted with "Si usando odd" (L3), quoted in L2's reply.

- **S1 — `DEMO_MODE=1` shows a fictional team.** Accepted proposal: "Al arrancar, carga el equipo ficticio con meses relativos a hoy" — "Siempre muestra los últimos 3 meses, nunca datos viejos". Acceptance: with `DEMO_MODE=1`, the dashboard serves the same fictional people `pnpm seed` creates, with their months ending at the current month, and moves them forward when the month changes. `pnpm seed` keeps its fixed months (the e2e suite asserts exact numbers).
- **S2 — Its own database, never the real one.** "Usa **otra base de datos** (`demo.db`), nunca la real" — "Si alguien activa `DEMO_MODE` por error en un deploy real, se ven datos falsos, no los del equipo". Acceptance: demo mode opens `demo.db` next to the real database file and never reads or writes `gnomon.db`.
- **S3 — Pages open without login, read-only.** "Las páginas se abren **sin login**, en solo lectura" — "El visitante entra directo al dashboard, sin key". Acceptance: in demo mode every dashboard page renders without a session, as the team view; `/login` sends the visitor to `/`.
- **S4 — Uploads closed, no Reveal.** "Las subidas quedan **cerradas** y no hay botón Reveal" — "Nadie puede ensuciar el demo, ni siquiera alguien de xmartlabs por error". Acceptance: in demo mode `/api/gnomon/ingest`, `/api/cli-auth` and `/api/team-token` refuse, `/cli-auth` shows that uploads are closed, and no page shows the team token or its Reveal button.
- **S5 — A banner says it is a demo.** "Un banner arriba dice 'Demo, datos ficticios' y linkea a la guía de deploy" — "Queda claro qué es y cómo tener uno propio". Acceptance: every dashboard page shows a banner saying the team is fictional, linking to the self-hosting guide.
- **S6 — Deployable on Railway with nothing else set.** "En Railway quedaría así: un proyecto público `gnomon demo` con `DEMO_MODE=1` y nada más, sin tokens, sin keys y sin OIDC. Y ese proyecto lo elegís como **Demo Project** del template." Acceptance: the container starts with only `DEMO_MODE=1` (no `TEAM_TOKEN`), logs that it runs in demo mode, and the docs and `RAILWAY.md` explain how to set up the demo project.

## Tasks

| ID | Task | S# | Route | Risk | Status | Commit / evidence |
|---|---|---|---|---|---|---|
| T1 | Fictional team moves into `src/lib` (shared by `pnpm seed` and demo mode, months relative to a given month); demo DB path and auto-seed in `getDb` | S1, S2 | inline (no Writer trigger: units depend on each other) | none | done | RED: `@/lib/demo-team` missing; GREEN 7/7 `tests/demo-team.test.ts`, suite 453/453, tsc ok. Differential: `pnpm seed` output byte-identical to origin/main (11 uploads) |
| T2 | Open, read-only pages in demo mode: `proxy.ts`, `requireViewer`, `/login`, banner in the dashboard layout | S3, S5 | inline | item 2 (auth) | done | RED 4/7 in `tests/demo-mode.test.ts` (proxy redirected, requireViewer redirected, /login rendered, no banner); GREEN 7/7, suite 460/460, tsc ok. Unset-mode cases pinned in the same file |
| T3 | Close every write in demo mode: ingest, CLI sign-in route and page, team-token reveal, key sign-in | S4 | inline | item 2 (auth) | done | RED 6/6 new cases in `tests/demo-mode.test.ts`; GREEN, suite 466/466, tsc ok. Ingest refuses before verifying the token |
| T4 | Entrypoint accepts `DEMO_MODE=1` without `TEAM_TOKEN`; docs (`dashboard.md`, `.env.example`, `RAILWAY.md` demo project) | S6 | inline | item 5 (container start) | done | RED 3/5 new entrypoint cases failed (`FATAL: TEAM_TOKEN`); GREEN 46/46, shellcheck ok, vitest 466/466, tsc ok, mkdocs --strict ok. `.env.example` not edited: reading it was denied by permissions |

## Log

- **L1 (2026-12-12, user):** "Me gustaria poner un proyecto demo, se puede hacer? Pero el codigo tendria que ser visible y podria setear google sign in, que tendria que hacer para todo esto?"
- **L2 (2026-12-12, user):** "Y como lo hacemos publico en la demo, para que la gente lo vea? Capaz que puedo agregar un demo mode o algo asi? Y mostrrrarlo?"
- **L3 (2026-12-12, user):** "Si usando odd" — accepting the DEMO_MODE proposal (S1-S6) and asking for ODD.
- **L4 (evidence):** Railway public projects show services and deployment logs to anyone; environment variables stay private (docs.railway.com/projects). The app logs no secrets or emails, only IPs. Google sign-in adds nothing to a public demo: outsiders are refused by domain.
- **L5 (decision):** demo mode answers every page as the manager view rather than adding a third viewer kind, so no page needs a demo branch; writes are closed at each route, not only hidden in the UI.
- **L6 (state):** Engram unavailable this session (MCP failed to connect); mirror `odd/demo-mode/tasks` pending.
- **L7 (2026-12-12):** T4 done. Demo mode exits the entrypoint early with a `Demo mode:` line, so it also skips the volume warning (demo.db is rebuilt on each start). Partial OIDC still refuses to start. Engram mirror still pending. Next: native review of T2-T4 (item 2), then ask before push/PR.
- **L8 (2026-12-12):** Native review of T1-T4 (2ad063f..c16033a, lenses risk + reliability, lineage review-0bbd1a2eed1eae85): approved and acknowledged. Four non-blocking reliability notes at db.ts:54-57, viewer.ts:34-36, seed.ts:7-13, demo-team.test.ts:59 (texts not exposed). Next: push and PR, on the user's word.
