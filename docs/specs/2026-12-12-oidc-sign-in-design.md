# OIDC sign-in: proven identity for uploads, own-profile view for members

Phase 2 of the dashboard access model. Phase 1 (#134) split the secrets:
`DASHBOARD_KEY` opens the pages and shows everyone, `TEAM_TOKEN` only
uploads. Two holes remain, and this design closes them.

## Intent

1. **No proof of identity.** `/cli-auth` asks for a name and an email and
   believes them. Anyone with `TEAM_TOKEN` can upload as anyone, or overwrite
   someone else's numbers.
2. **Members cannot see their own metrics.** The only page sign-in is the
   manager's `DASHBOARD_KEY`, which shows the whole team.

The model the user wants: "El manager ve todo, pero cada uno ve solo sus
metricas". Identity comes from the company's identity provider through
standard OpenID Connect, not from Google specifically.

## Goals

- When an installation configures OIDC, the CLI sign-in proves who the
  uploader is: the email comes from the provider, never from a form field.
- With OIDC on, each member signs in to the pages with the provider and sees
  only their own profile.
- The manager keeps signing in with `DASHBOARD_KEY` and keeps seeing
  everyone ("Lo del manager se sigue logueando por el dashboard token
  mientras").
- Without OIDC configured, everything behaves exactly as today ("Si esta el
  oauth se loguean con eso, sino se loguean como ahora").
- With OIDC on, `TEAM_TOKEN` is optional ("Y si lo hacemos opcional?"). When
  it is unset, the UI does not mention it ("Si no esta no se muestra eso en la
  ui y listo").

## Non-goals

- Roles beyond manager and member. No manager emails list, no admin UI; the
  manager is whoever holds `DASHBOARD_KEY`.
- Multiple teams or tenants in one installation.
- Provider-specific integrations (Google `hd`, Entra tenant logic, SCIM).
- Changing the CLI. Its contract stays: it opens
  `{base}/cli-auth?redirect_uri=http://127.0.0.1:<port>/callback&count=N` and
  receives `tokens`, `uploaded` and `uploaded_history` on that loopback URL
  (`gnomon/cli/upload_pipeline.py:269`, `src/app/api/cli-auth/route.ts`).
- Migrating existing data. People already uploaded are matched by email.

## Anti-goals (a failure even if it works)

- A personal account (gmail.com, a side project's workspace) signs in and
  uploads or reads. The domain allowlist is mandatory for exactly this reason.
- A half-configured OIDC silently falls back to the typed-email form, so the
  installation looks protected and is not.
- A member reaches another member's profile, or the team board, by editing a
  URL.
- A member session can stand in for an upload token, or the reverse.

## Constraints

- Next.js 16 App Router; `src/proxy.ts` gates pages and runs on Node.
- Sessions are HS256 JWTs (`jose`) in the `gnomon_session` cookie, keyed off
  `signingSecret()` (`JWT_SECRET` or the persisted one), never off
  `TEAM_TOKEN`, so making `TEAM_TOKEN` optional does not break signing.
- SQLite `people(id, email UNIQUE, name)`; `upsertPerson` lowercases and trims
  the email and owns person identity.
- Deploy targets: Docker image (`scripts/docker-entrypoint.sh`), Railway.
- Rate limiting is per secret scope (`dashboard-key`, `team-token`).

## Approaches

1. **`openid-client` (panva) — chosen.** Same author as `jose`, already a
   dependency. Certified OIDC relying party: discovery, PKCE, state, nonce,
   ID token validation. Small, no framework, fits the custom sessions and the
   CLI loopback.
2. **Auth.js.** Brings its own session and callback model, which conflicts
   with the existing page sessions and the CLI's loopback redirect. Heavy for
   two flows.
3. **Hand-rolled on `jose`.** State, nonce, PKCE and ID token checks are
   exactly where hand-rolled code goes wrong; rejected for a security-critical
   path.

The user approved approach 1.

## Configuration

| Variable | Meaning |
|---|---|
| `OIDC_ISSUER` | Issuer URL; discovery reads `/.well-known/openid-configuration`. |
| `OIDC_CLIENT_ID` | Client registered with the provider. |
| `OIDC_CLIENT_SECRET` | Its secret (confidential client). |
| `OIDC_ALLOWED_DOMAINS` | Comma-separated email domains allowed to sign in, e.g. `xmartlabs.com`. |
| `PUBLIC_URL` | The dashboard's public origin; the callback is `${PUBLIC_URL}/api/oidc/callback`, registered with the provider. |
| `OIDC_PROVIDER_NAME` | Optional label for the button ("Sign in with Google"). Defaults to "Sign in with your company account". |

**OIDC is on** when all five required variables are set and non-empty.

**Designer call: partial configuration refuses to start.** If some but not
all of the five are set, the entrypoint exits with a FATAL naming the missing
ones, and the app treats OIDC as misconfigured (sign-in pages closed, not the
typed-email form). This is the anti-goal above: a typo must not reopen
impersonation.

**`TEAM_TOKEN`:**

- OIDC off: required, as today (entrypoint FATAL when unset).
- OIDC on, `TEAM_TOKEN` set: the CLI sign-in asks for it AND the provider
  sign-in. It narrows who may upload to people who were given the token.
- OIDC on, `TEAM_TOKEN` unset: the CLI sign-in is the provider alone. No
  token field on `/cli-auth`, no "Reveal team token" on the empty board, no
  token step in the upload guide; `POST /api/team-token` returns 404.

`DASHBOARD_KEY` keeps its phase 1 rules. With `TEAM_TOKEN` unset, "equal to
`TEAM_TOKEN`" cannot happen, so any non-empty key is usable.

## Behavior

### CLI sign-in (`/cli-auth`)

OIDC off: unchanged.

OIDC on:

1. The page validates `redirect_uri` (loopback only, as today) and renders a
   "Sign in with …" button, plus the team token field when `TEAM_TOKEN` is
   set. No name or email fields.
2. `POST /api/cli-auth` checks the team token when configured (same
   `team-token` throttle), then starts OIDC with purpose `cli`, carrying
   `redirect_uri` and `count`.
3. The provider redirects to `/api/oidc/callback`, which completes the code
   exchange and validates the ID token (below), then
   `upsertPerson(email, name)` with the provider's claims, issues upload
   tokens and redirects to the loopback exactly as today.

### Page sign-in (`/login`)

- The dashboard key form stays when `DASHBOARD_KEY` is usable.
- When OIDC is on, a "Sign in with …" button is added (`GET /api/oidc/login`,
  carrying a `safeNext` target).
- When neither is available, the existing "Dashboard closed" state.

### What a member sees

- `/` redirects a member to their own latest profile
  (`/p/<personId>/<latestMonth>`).
- A member with no uploads yet (no person row, or no months) gets the
  existing first-upload guide, scoped to them.
- Any other person's profile, and the team board, return 404 to a member —
  not 403, so a member cannot probe which ids exist.
- The manager (`DASHBOARD_KEY` session) sees everything, as today.

**Designer call: page sign-in never creates a person.** Only an upload does.
A member who signs in before uploading sees the guide; this keeps the board
free of empty rows.

**Designer call: members never get "Reveal team token".** When `TEAM_TOKEN`
is set, its point is to limit uploads to people the manager gave it to;
revealing it to every allowlisted member would undo that. The member's guide
says to ask the manager for it. `POST /api/team-token` stays manager-only.

**Designer call: provider outages keep the app running.** Discovery runs
lazily on the first sign-in and is cached; if the provider is unreachable or
its discovery document is invalid, the sign-in button lands on a fixed
"provider unavailable" message. The app never falls back to the typed-email
form, and the manager's key, existing sessions and already-issued upload
tokens keep working. Startup does not contact the provider, so a provider
outage cannot stop a deploy.

### Identity checks on the callback

- Standard `openid-client` validation: state, PKCE verifier, nonce, issuer,
  audience, expiry.
- `email` claim present and `email_verified === true`. **Designer call:** a
  missing `email_verified` counts as false. Google, Okta, Keycloak and Auth0
  send it; Microsoft Entra needs it enabled as an optional claim, which the
  docs will say.
- The email's domain (after the last `@`, lowercased) is in
  `OIDC_ALLOWED_DOMAINS`, compared exactly (no subdomain wildcard).
- Name: `name` claim, else the email's local part.
- Any failure lands on a fixed error message page (no text from the URL, as
  `loginErrorMessage` does today), and logs the reason without tokens.

### Sessions

- **In-flight OIDC state** (purpose, `redirect_uri`, `count`, `next`, state,
  nonce, PKCE verifier) lives in a short-lived (10 min), signed, HttpOnly,
  `SameSite=Lax` cookie scoped to `/api/oidc`, cleared on callback. Signed
  with its own derived key so it cannot be replayed as a session.
- **Member session**: `gnomon_session` with `{ scope: "member", email }`,
  signed with a key derived from `signingSecret()` plus the OIDC issuer and
  client id (changing the client ends every member session).
  **Designer call:** 7 days, shorter than the manager's 30, since re-signing
  in is one click.
- Every request re-checks the session's email domain against the current
  `OIDC_ALLOWED_DOMAINS`, so removing a domain revokes at once. Turning OIDC
  off also invalidates member sessions (no key to verify with).
- The member's person is resolved by email on each request, not by an id in
  the token, so a later first upload is picked up without re-signing in.
- One cookie: signing in as manager replaces a member session and vice versa.

### Gates

- `proxy.ts` accepts either session kind. Its public matcher adds
  `api/oidc`.
- `requireViewer()` becomes role-aware: it returns `{ kind: "manager" }` or
  `{ kind: "member", email, person }`, and each page enforces its own rule
  (board: manager only; profile: manager, or member whose person matches).

## Docs and deploy

- `.env.example` (the user edits it; the design lists the text),
  `docs/teams/dashboard.md`, `dashboard/deploy/RAILWAY.md`,
  `dashboard/deploy/README.md`: the five variables, how to register the
  callback URL, the Entra note, what changes for uploaders.
- `docker-entrypoint.sh`: `TEAM_TOKEN` FATAL only when OIDC is off; partial
  OIDC FATAL; its test (`workflow_test.sh`) covers each case.

## Testing

- Unit and route tests with a fake provider: `openid-client` is pointed at a
  local discovery document and JWKS served in-process, so the real
  validation runs.
- e2e: a tiny mock OIDC provider in the Playwright setup, for one member
  flow and one CLI flow.
- Existing phase 1 tests keep passing with OIDC unset.

## Left to the builder

- Exact route names beyond `/api/oidc/login` and `/api/oidc/callback`.
- The mock provider's implementation for e2e.
- Copy wording on the buttons and error page, in English.
