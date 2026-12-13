# Feature: demo-mode — a public, working dashboard with a fictional team, for the Railway template's demo project
Branch: `libreville/demo-mode` (from `origin/main` 2ad063f) · Delivery: ask-on-risk (forecast ~450 authored lines) · Test runner: `cd dashboard && pnpm vitest run` (+ `bash deploy/tests/entrypoint_test.sh`, `pnpm exec tsc --noEmit`)

## Specs

Source: the user's requests (L1-L3) and the proposal they accepted with "Si usando odd" (L3), quoted in L2's reply.

- **S1 — `DEMO_MODE=1` shows a fictional team.** Accepted proposal: "Al arrancar, carga el equipo ficticio con meses relativos a hoy" — "Siempre muestra los últimos 3 meses, nunca datos viejos". Acceptance: with `DEMO_MODE=1`, the dashboard serves the same fictional people `pnpm seed` creates, with their months ending at the current month, and moves them forward when the month changes. Moving them forward touches only the fictional people: visitors' uploads stay (L9). `pnpm seed` keeps its fixed months (the e2e suite asserts exact numbers).
- **S2 — Its own database, never the real one.** "Usa **otra base de datos** (`demo.db`), nunca la real" — "Si alguien activa `DEMO_MODE` por error en un deploy real, se ven datos falsos, no los del equipo". Acceptance: demo mode opens `demo.db` next to the real database file and never reads or writes `gnomon.db`.
- **S3 — Pages open without login, as a manager.** "Las páginas se abren **sin login**" — L9: "las personas pueden suber los datos y ver los datos de todos, entrar como managers". Acceptance: in demo mode every dashboard page renders without a session, as the team view; `/login` sends the visitor to `/`.
- **S4 — Uploads open, token public, data public (rewritten by L9-L10).** L9: "en demo mode no quiero que este closed, quiero que la gente pueda subir sus datos" — "Antes de subir, que diga eso, recorda que como estas subiendo en demo los datos van a ser publico" — "el demo es o tendria que ser funcional". L10: "Token visible (Recommended)": TEAM_TOKEN is still required, but the dashboard shows it to everyone. Acceptance: in demo mode `/api/gnomon/ingest` and `/api/cli-auth` work as on a real dashboard; the team token reveal and the Copy with token work without a session; `/cli-auth` shows the form with the token filled in and, before authorizing, says that what is uploaded on a demo is public.
- **S5 — A banner says it is a demo.** "Un banner arriba dice 'Demo, datos ficticios' y linkea a la guía de deploy". Acceptance: every dashboard page shows a banner saying the team is fictional and that anything uploaded is public, linking to the self-hosting guide.
- **S6 — Deployable on Railway.** Originally "con `DEMO_MODE=1` y nada más, sin tokens"; with uploads open (L9-L10) the demo needs `TEAM_TOKEN` and a volume like any dashboard. Acceptance: the container starts with `DEMO_MODE=1` plus `TEAM_TOKEN`, logs that it runs in demo mode, does not warn about `DASHBOARD_KEY`, and the docs and `RAILWAY.md` explain how to set up the demo project.

## Tasks

| ID | Task | S# | Route | Risk | Status | Commit / evidence |
|---|---|---|---|---|---|---|
| T1 | Fictional team moves into `src/lib` (shared by `pnpm seed` and demo mode, months relative to a given month); demo DB path and auto-seed in `getDb` | S1, S2 | inline (no Writer trigger: units depend on each other) | none | done | RED: `@/lib/demo-team` missing; GREEN 7/7 `tests/demo-team.test.ts`, suite 453/453, tsc ok. Differential: `pnpm seed` output byte-identical to origin/main (11 uploads) |
| T2 | Open, read-only pages in demo mode: `proxy.ts`, `requireViewer`, `/login`, banner in the dashboard layout | S3, S5 | inline | item 2 (auth) | done | RED 4/7 in `tests/demo-mode.test.ts` (proxy redirected, requireViewer redirected, /login rendered, no banner); GREEN 7/7, suite 460/460, tsc ok. Unset-mode cases pinned in the same file |
| T3 | Close every write in demo mode: ingest, CLI sign-in route and page, team-token reveal, key sign-in | S4 | inline | item 2 (auth) | done | RED 6/6 new cases in `tests/demo-mode.test.ts`; GREEN, suite 466/466, tsc ok. Ingest refuses before verifying the token |
| T4 | Entrypoint accepts `DEMO_MODE=1` without `TEAM_TOKEN`; docs (`dashboard.md`, `.env.example`, `RAILWAY.md` demo project) | S6 | inline | item 5 (container start) | done | RED 3/5 new entrypoint cases failed (`FATAL: TEAM_TOKEN`); GREEN 46/46, shellcheck ok, vitest 466/466, tsc ok, mkdocs --strict ok. `.env.example` not edited: reading it was denied by permissions |
| T5 | Open uploads in demo mode: ingest and CLI sign-in work, token reveal and Copy without a session, `/cli-auth` form with the token filled in and the public-data notice, banner text | S3, S4, S5 | inline | item 2 (auth) | done | RED 8/8 in `tests/demo-mode.test.ts` (closed routes, no token, "Uploads are closed"); GREEN 18/18; unset-mode pins: reveal 401 without session, no token on /cli-auth |
| T6 | Moving the fictional team forward keeps visitors' uploads and settings | S1 | inline | item 1 (deletes stored rows) | done | RED 1/1 (visitor upload and settings wiped); GREEN 8/8 `tests/demo-team.test.ts` |
| T7 | Entrypoint: demo mode needs `TEAM_TOKEN` again, keeps the volume warning, skips the `DASHBOARD_KEY` warning; docs | S6 | inline | item 5 (container start) | done | RED 2 entrypoint cases (TEAM_TOKEN, volume warning); GREEN 52/52, shellcheck ok. Suite 498/498, tsc ok, mkdocs --strict ok |

## Log

- **L1 (2026-12-12, user):** "Me gustaria poner un proyecto demo, se puede hacer? Pero el codigo tendria que ser visible y podria setear google sign in, que tendria que hacer para todo esto?"
- **L2 (2026-12-12, user):** "Y como lo hacemos publico en la demo, para que la gente lo vea? Capaz que puedo agregar un demo mode o algo asi? Y mostrrrarlo?"
- **L3 (2026-12-12, user):** "Si usando odd" — accepting the DEMO_MODE proposal (S1-S6) and asking for ODD.
- **L4 (evidence):** Railway public projects show services and deployment logs to anyone; environment variables stay private (docs.railway.com/projects). The app logs no secrets or emails, only IPs. Google sign-in adds nothing to a public demo: outsiders are refused by domain.
- **L5 (decision):** demo mode answers every page as the manager view rather than adding a third viewer kind, so no page needs a demo branch; writes are closed at each route, not only hidden in the UI.
- **L6 (state):** Engram unavailable this session (MCP failed to connect); mirror `odd/demo-mode/tasks` pending.
- **L7 (2026-12-12):** T4 done. Demo mode exits the entrypoint early with a `Demo mode:` line, so it also skips the volume warning (demo.db is rebuilt on each start). Partial OIDC still refuses to start. Engram mirror still pending. Next: native review of T2-T4 (item 2), then ask before push/PR.
- **L8 (2026-12-12):** Native review of T1-T4 (2ad063f..c16033a, lenses risk + reliability, lineage review-0bbd1a2eed1eae85): approved and acknowledged. Four non-blocking reliability notes at db.ts:54-57, viewer.ts:34-36, seed.ts:7-13, demo-team.test.ts:59 (texts not exposed). Next: push and PR, on the user's word.
- **L9 (2026-12-13), user, verbatim:** "Pero en demo mode no quiero que este closed, quiero que la gente pueda subir sus datos, esta bien, no quiero que este "closed" como en la imagen.

La gracia es que si es demo, las personas pueden suber los datos y ver los datos de todos, entrar como managers. 

Antes de subir, que diga eso, recorda que como estas subiendo en demo los datos van a ser publico. En si es mostrar el token y este tipo de ccosas y listo, pero el demo es o tendria que ser funcional"
- **L10 (2026-12-13), user answer:** "En demo mode, ¿cómo se autoriza una subida desde el CLI?" = "Token visible (Recommended)". Decided with it (stated to the user, not objected): the monthly refresh touches only the fictional people, and the demo now recommends a volume. S1, S3-S6 rewritten; T3/T4 behavior superseded by T5-T7.
