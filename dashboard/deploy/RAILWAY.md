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

   Add the sign-in variables too, **all empty and optional**, so they show up
   in the Variables tab with their descriptions, ready to fill in after the
   deploy:

   | Variable | Value | Description |
   | --- | --- | --- |
   | `OIDC_ISSUER` | empty, optional | Optional, for sign-in with Google. Set `https://accounts.google.com`. Fill in all five sign-in variables or none: see the gnomon docs, "Set up sign-in with Google". |
   | `OIDC_CLIENT_ID` | empty, optional | Optional, for sign-in with Google. The client ID of the OAuth client you create in Google Cloud. |
   | `OIDC_CLIENT_SECRET` | empty, optional | Optional, for sign-in with Google. That OAuth client's secret. |
   | `OIDC_ALLOWED_DOMAINS` | empty, optional | Optional, for sign-in with Google. Your company's email domain, e.g. `example.com`. Comma-separated for several. |
   | `PUBLIC_URL` | empty, optional | Optional, for sign-in with Google. This service's public URL, e.g. `https://gnomon-production.up.railway.app`, with no trailing path. |
   | `OIDC_PROVIDER_NAME` | empty, optional | Optional. The button label: "Sign in with Google" when set to `Google`. |
   | `OIDC_MANAGER_EMAILS` | empty, optional | Optional. Comma-separated emails that see the whole team after signing in with Google. |

   Never give any of the first five a value in the template, not even
   `PUBLIC_URL` as `https://${{RAILWAY_PUBLIC_DOMAIN}}`. A blank value counts
   as unset, but any one of them set without the other four makes the
   container refuse to start (`FATAL: OIDC is partially configured`), so every
   deploy that doesn't set up Google would fail. Each team registers its own
   client with its own provider once the deploy has a domain, following
   [Set up sign-in with Google](../../docs/teams/company-sign-in.md).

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
