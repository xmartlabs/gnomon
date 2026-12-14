# Maintaining the Railway template

The "Deploy on Railway" button in the README and in
[`docs/teams/dashboard.md`](../../docs/teams/dashboard.md) opens a Railway
template. Railway keeps templates in its dashboard, not in this repository, so
this file is the record of how ours is built. Rebuild it from here if it is
ever lost or needs changing.

## Building the template

In Railway, open **Templates → New Template** and add one service:

1. **Source:** the GitHub repository `xmartlabs/gnomon`, **Root Directory**
   `dashboard`. Railway builds `dashboard/Dockerfile`. The Dockerfile must not
   declare `VOLUME`: Railway refuses to build one that does
   (`tests/dockerfile.test.ts` pins this).
2. **Variables:**

   | Variable | Value | Why |
   | --- | --- | --- |
   | `TEAM_TOKEN` | `${{secret(48, "0123456789abcdef")}}` | A random 48-character hex token for each deploy. The container refuses to start without it |
   | `DASHBOARD_KEY` | `${{secret(48, "0123456789abcdef")}}` | A second random token, the only one that opens the dashboard. Without it the dashboard stays closed |
   | `PORT` | `3000` | The port the image listens on |
   | `RAILWAY_RUN_UID` | `0` | Railway mounts volumes as root, and the image runs as `node`, which could not write `/data` otherwise. This runs the container as root on Railway only |
   | `LLM_API_KEY` | empty, optional | Turns on the AI coach |

   Each variable also takes a description, which the person deploying sees:

   | Variable | Description |
   | --- | --- |
   | `TEAM_TOKEN` | Shared token your team uses to upload from the CLI. It does not open the dashboard. Generated for you; copy it from this service's Variables tab. |
   | `DASHBOARD_KEY` | Key that opens the dashboard, which shows everyone's metrics. Keep it for whoever reads the whole team. Generated for you; rotating it signs every browser out. |
   | `PORT` | Port the dashboard listens on inside the container. Leave it at 3000. |
   | `RAILWAY_RUN_UID` | Runs the container as root so it can write to the volume, which Railway mounts as root. Leave it at 0. |
   | `LLM_API_KEY` | Optional. An Anthropic API key that turns on the AI coach. Leave it empty to run without the coach. |

   Leave the sign-in variables (`OIDC_ISSUER`, `OIDC_CLIENT_ID`,
   `OIDC_CLIENT_SECRET`, `OIDC_ALLOWED_DOMAINS`, `PUBLIC_URL`,
   `OIDC_PROVIDER_NAME`, `OIDC_MANAGER_EMAILS`) out of the template, even as
   empty optional entries. They can't be filled in at deploy time: each team
   registers its own client with its own provider, and the provider needs the
   service's domain first. Shown on the deploy page, they invite filling in
   only some of them, and any of the first five set without the other four
   makes the container refuse to start
   (`FATAL: OIDC is partially configured`). For the same reason, never prefill
   `PUBLIC_URL` with `https://${{RAILWAY_PUBLIC_DOMAIN}}`: every deploy that
   doesn't set up sign-in would fail. Teams add the variables after the deploy,
   following
   [Set up sign-in with your company account](../../docs/teams/company-sign-in.md).

   Leave `TRUST_PROXY` unset. All traffic reaches the container through
   Railway's proxy, and with `TRUST_PROXY=1` the sign-in throttle would key on
   the leftmost `x-forwarded-for` address, which the client controls. Unset,
   every client shares one throttle bucket per secret, so a flood of wrong secrets can
   lock sign-in for a minute but cannot buy unlimited guesses.

   Leave `JWT_SECRET` unset as well. A service with a volume runs one replica,
   and the app keeps a generated secret on the volume.
3. **Volume:** right-click the service, **Attach Volume**, mount path `/data`.
   All dashboard state lives there: the SQLite database, the persisted JWT
   secret and the coach cache.
4. **Networking:** generate a public domain on port 3000.
5. **Healthcheck path:** `/api/health`. It answers 200 only when the database
   opens, and needs no sign-in.
6. **Backups:** on the volume, tick **Daily** under **Backup Schedule** (kept
   for 6 days). Weekly and monthly add storage for little gain, since usage is
   uploaded again from the CLI.
7. **Template settings:** name `gnomon`, icon
   `https://raw.githubusercontent.com/xmartlabs/gnomon/main/dashboard/src/app/icon.svg`,
   description (75 characters at most)
   `Self-hosted gnomon dashboard for your team's AI-assisted coding profiles.`

Then **Create** the template. Its **Share** link, or the address of its
"Deploy Gnomon" page, is what the buttons in `README.md` and
`docs/teams/dashboard.md` point at: `https://railway.com/deploy/WjICSD`.
Publishing to the Railway marketplace is optional; an unpublished template
deploys from its link.

## Checking a template change

Deploy from an account that has never deployed it, then:

1. Open the public URL: it redirects to `/login`.
2. Sign in with the `DASHBOARD_KEY` from the service's Variables tab. The
   `TEAM_TOKEN` must be refused there.
3. Upload from a machine with transcripts:
   `uvx gnomon-cli --dashboard-url=https://<the-domain>`. Enter a wrong token
   once first: the form must come back on the public domain, not on
   `0.0.0.0`.
4. Redeploy the service. The browser stays signed in, because the session
   key lives on the volume, and the upload is still there.

## Running the public demo

The demo is its own Railway project, deployed from this repository with
`DEMO_MODE=1`. Anyone can open it, read the fictional team and upload their
own profile with the team token it shows; each visitor sees only their own
uploads, in their browser. Make the project public too, so its builds and
logs are visible; variables stay private.

1. Create a project from the GitHub repository and set **Root Directory** to
   `dashboard`, as in the template.
2. Add `DEMO_MODE=1`, a `TEAM_TOKEN` and a `DEMO_DASHBOARD_KEY`, each its own
   value. The demo shows both to everyone, so easy words such as `gnomon-demo`
   and `gnomon-demo-key` are fine; never reuse a real dashboard's token. A demo
   ignores `DASHBOARD_KEY`, so leave it out.
3. Add a volume mounted on `/data`, so visitors' uploads survive a redeploy.
   The deploy log shows `Demo mode: a fictional team, plus each visitor's own
   uploads` and no warnings; without `DEMO_DASHBOARD_KEY` it stops with a FATAL.
4. Open **Settings → Networking → Generate Domain** on port 3000.
5. In the project's settings, set its visibility to public.
6. In the template's settings, pick this project as its demo.

To check it, open the public URL: the sign-in page shows the dashboard key
filled in, and signing in opens the team page under the demo banner. Then run
`uvx gnomon-cli --dashboard-url=https://<the-domain>`: the sign-in page
comes with the token filled in and says the upload stays in this browser.
The upload then shows on the team page in that browser, and not in a
private window.

## When a deploy goes wrong

- **The build log says `Railpack` and `Detected Python`.** Railway is building
  the repository root, where `pyproject.toml` belongs to the CLI, instead of
  `dashboard/`. Set **Root Directory** to `dashboard` in the service's
  **Settings**, press Enter, then apply the staged change with **Deploy**.
  Railway keeps settings edits staged until then, so a plain **Redeploy**
  still builds the old way. Fix it in the template too, or every new deploy
  fails the same way.
- **The service shows "Unexposed service".** It has no public domain. Open
  **Settings → Networking → Generate Domain** on port 3000, and enable public
  networking in the template as well.
