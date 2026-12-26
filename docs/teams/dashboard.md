<span class="gn-label">Teams</span>

# Self-hosted dashboard

<p class="gn-thesis">The team dashboard collects the profiles your teammates share and shows the team's AQ, its trend and each person's profile. You run it yourself: one container and one volume, and the data stays on your server.</p>

## Deploy on Railway

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/deploy/gnomon?utm_medium=integration&utm_source=button&utm_campaign=gnomon)

1. Click the button, sign in to Railway and press **Deploy**. The template creates the dashboard, a volume for its data, a random `TEAM_TOKEN` and a random `DASHBOARD_KEY`. Fill in `LLM_API_KEY` if you want the AI coach.
2. When the deploy finishes, open the service's **Settings → Networking** for its public URL, such as `https://gnomon-production.up.railway.app`.
3. Copy `TEAM_TOKEN` from the service's **Variables** tab and share it with your team privately, together with the URL. Keep `DASHBOARD_KEY` for whoever reads the team's metrics: it is the only secret that opens the dashboard.
4. Each teammate [points the CLI](#point-the-cli-at-your-dashboard) at that URL.
5. Optional: [set up sign-in with your company account](company-sign-in.md), such as Google Workspace, so each person signs in with it and sees their own metrics.

Railway's free plan is enough for a team: its 0.5 GB volume holds one upload per person per month, each at most 900 KiB, and usually much smaller. Two limits matter. When the plan's $5 monthly credit runs out, the dashboard stops until the next billing cycle; the data stays on the volume. And Railway deletes volumes created during the free trial 30 days after the trial's credits expire, so move the account to the Free or Hobby plan before then. See [Railway's plans](https://docs.railway.com/pricing/plans).

## Run it with Docker

```bash
git clone https://github.com/xmartlabs/gnomon && cd gnomon
cp .env.example .env          # set TEAM_TOKEN and DASHBOARD_KEY (openssl rand -hex 24, once each)
docker compose up -d          # the dashboard runs at http://localhost:3000
```

The container refuses to start without `TEAM_TOKEN`, so a misconfigured deploy fails loudly instead of accepting uploads from anyone. Without `DASHBOARD_KEY` it starts and accepts uploads, but the dashboard stays closed: the sign-in page says the key is missing.

All dashboard state (the SQLite database, the signing secret, the coach cache) lives in `/data` inside the container. The compose file mounts the `gnomon-data` volume there. If you run the image some other way, mount a volume or a host directory on `/data` yourself, or every upload is lost when the container is recreated. The container logs a `WARNING` at start when `/data` is not a mount.

To deploy to your own Linux VM with a GitHub Actions workflow, follow [Deploying to a Linux VM](#deploying-to-a-linux-vm) below.

## Point the CLI at your dashboard

Each teammate runs a [sharing run](sharing.md) against your server. The `gnomon` command is the generic client: it has no default server, no mirdash branding and no release check, so it fits a self-hosted dashboard best:

```bash
uvx gnomon-cli --dashboard-url=http://localhost:3000
```

`xl-ai-insights` takes the same `--dashboard-url`, and keeps its mirdash default when no URL is set.

They sign in with the shared `TEAM_TOKEN` plus their name and email. Both commands choose the server with the same rules, in this order; the first match wins, and every flag beats every environment variable:

| Method | How |
|--------|-----|
| Flag | `--dashboard-url=https://your-server.example.com` |
| Environment variable | `GNOMON_DASHBOARD_URL=https://your-server.example.com` |
| Config file | `~/.config/gnomon/config.json` containing `{"dashboard_url": "https://your-server.example.com"}` |
| Default | `https://mirdash.xmartlabs.com` for `xl-ai-insights`; none for `gnomon` |

Because the rules are shared, an exported `GNOMON_DASHBOARD_URL` or a `dashboard_url` config entry also sends `xl-ai-insights` uploads to that server. Pass `--dashboard-url` to send a single run elsewhere. The older names `--mirdash-base`, `GNOMON_MIRDASH_BASE` and `mirdash_base` are no longer read. A run where one of them would have chosen the server stops before analyzing or uploading anything, and names the replacement; rename it and run again.

### Sign in without the browser form

`gnomon` can take the sign-in values itself, so nobody has to paste `TEAM_TOKEN` into the form on every run:

```bash
export GNOMON_TEAM_TOKEN=...   # or --team-token=...
uvx gnomon-cli --dashboard-url=https://your-server.example.com --name="Grace Hopper" --email=grace@company.com
```

| Value | Flag | Environment variable |
|-------|------|----------------------|
| Team token | `--team-token=TOKEN` | `GNOMON_TEAM_TOKEN` |
| Name | `--name=NAME` | `GNOMON_NAME` |
| Email | `--email=EMAIL` | `GNOMON_EMAIL` |

Each flag beats its environment variable. With all three set, `gnomon` signs in and uploads without opening a browser, which also works on a headless machine or in CI. With only the team token, it opens the usual form with the token already filled in, and you type your name and email.

This is for a dashboard without OIDC. With [sign-in with your company account](#signing-in-with-your-company-account) on, a typed name and email prove nothing, so the dashboard refuses this sign-in and `gnomon` reports why: run it without `--name` and `--email`, and sign in in the browser. The one exception is a dashboard with `OIDC_ALLOW_TEAM_TOKEN=1`, where someone without an account on the provider can still sign in this way with an email outside the company's domains.

Prefer the environment variable for the token: a flag stays in your shell history. A prefilled form carries the token in its URL (`/cli-auth?team_token=...`), so it also reaches your browser history and the server's request logs. `TEAM_TOKEN` only uploads, but anyone holding it can upload under any name, so rotate it if it leaks.

After an upload, the CLI opens a confirmation page that anyone can see. It shows no metrics. Its link to your profile asks for `DASHBOARD_KEY`. With [OIDC](#signing-in-with-your-company-account) on, it asks you to sign in with your company account instead, and that opens your own profile.

The config file lives outside the repository, so it is never committed. Without any of these, `xl-ai-insights` keeps using the default server, so a self-hosted dashboard is entirely opt-in. Without a URL, `gnomon` still runs the local analysis and then exits with `dashboard URL required to upload; use --local or --dashboard-url=URL`; `gnomon --local` behaves like `xl-ai-insights --local`.

### From Python

The same pipeline is available as an API for scripts:

```python
from gnomon.gnomon import Gnomon, GnomonRunError

summary = Gnomon(sources=["claude"]).analyze()  # local only, returns summary.json
Gnomon(dashboard_url="http://localhost:3000").run(mode="backfill", months=3)
```

`run()` returns `None` when the pipeline exits 0, which includes runs that shared nothing, such as a cancelled login. Any other exit raises `GnomonRunError`.

Only `summary.json` is uploaded; prompts and file contents never leave each machine. See [Privacy](../project/privacy.md#what-is-uploaded).

## Settings

`.env.example` at the root of the repository lists every setting:

| Variable | Required | What it does |
|----------|----------|--------------|
| `TEAM_TOKEN` | Yes, unless OIDC is on | Shared secret your team enters in the CLI to upload. It does not open the dashboard. Without OIDC the container won't start without it; with OIDC it is optional, and when unset nobody is asked for it |
| `COPY_COMMAND_WITH_TOKEN` | No | A manager's Copy on the upload command includes `TEAM_TOKEN`, so whoever runs it never pastes the token. Set to `0` to copy the command without it; each person then pastes the token in the browser tab |
| `DASHBOARD_KEY` | Yes, to read the dashboard, unless OIDC is on with `OIDC_MANAGER_EMAILS` set | The secret that opens the dashboard on every person's metrics. Give it only to whoever should see the whole team. Unset, empty or equal to `TEAM_TOKEN`, the key sign-in stays closed and only `OIDC_MANAGER_EMAILS` can see the team; uploads keep working |
| `OIDC_ISSUER` | No, see [Signing in with your company account](#signing-in-with-your-company-account) | Your identity provider's issuer URL, e.g. `https://accounts.google.com` |
| `OIDC_CLIENT_ID` | With OIDC | The client you registered with the provider |
| `OIDC_CLIENT_SECRET` | With OIDC | That client's secret |
| `OIDC_ALLOWED_DOMAINS` | With OIDC | Comma-separated email domains allowed to sign in, e.g. `example.com`. Matched exactly: subdomains are not included. `*` lets any verified email sign in; see [Open sign-in to any account](company-sign-in.md#open-sign-in-to-any-account). Empty is not `*`: it counts as unset |
| `PUBLIC_URL` | With OIDC | The dashboard's public address, e.g. `https://gnomon.example.com`. The provider sends people back to `PUBLIC_URL/api/oidc/callback`, and the upload command the pages show points at it rather than at the address the request came in on |
| `OIDC_MANAGER_EMAILS` | No | Comma-separated emails that see the whole team after signing in with the provider, e.g. `ana@example.com,bo@example.com`. Matched exactly, ignoring case. Each must also be on an allowed domain |
| `OIDC_ALLOW_TEAM_TOKEN` | No | Set to `1` to let people without an account on the provider upload with `TEAM_TOKEN` and a typed name and email, as without OIDC. Only emails outside `OIDC_ALLOWED_DOMAINS` and their subdomains are accepted that way, so nobody can upload as a teammate. Needs `TEAM_TOKEN`. See [People without a company account](company-sign-in.md#people-without-a-company-account) |
| `OIDC_PROVIDER_NAME` | No | The button label: "Sign in with *Google*". Defaults to "your company account" |
| `JWT_SECRET` | No | Signing secret for the short-lived upload tokens. When unset, one is generated on first boot and kept in the data volume. Set it only if you run more than one replica |
| `TRUST_PROXY` | No | Set to `1` only when a reverse proxy sits in front of the container and the port is unreachable any other way. Left unset, sign-in throttling can't be bypassed by faking `x-forwarded-for` |
| `LLM_API_KEY` | No | An Anthropic API key. Turns on the AI coach: short written suggestions on each profile and for the team. Without it the coach is hidden, and a coach failure never breaks a page |
| `LLM_MODEL` | No | The coach's model. Defaults to `claude-haiku-4-5` |
| `MAX_INGEST_BYTES` | No | Largest accepted upload, in bytes. Defaults to 900 KiB, the same limit the CLI applies before sending |
| `DEMO_MODE` | No | Set to `1` to run a public demo: a fictional team, seen as the manager view after a sign-in whose dashboard key is filled in, with the team token shown to everyone too. Each visitor sees only their own uploads, in their own browser. Needs `TEAM_TOKEN` and a different `DEMO_DASHBOARD_KEY`. See [Run a public demo](#run-a-public-demo) |
| `DEMO_DASHBOARD_KEY` | With `DEMO_MODE=1` | The key a demo signs in with. Its sign-in page shows it filled in, so it is public; set it to something other than `TEAM_TOKEN`. A demo never reads `DASHBOARD_KEY`, so a real one left in the environment is never shown |
| `DEMO_MAX_VISITOR_MB` | No | Demo mode only: how much space the visitors' databases may use before the demo takes no new visitors or uploads. Databases unused for 30 days are deleted. Default `1024` |

## Run a public demo

To let people outside your team try gnomon, run a second copy with `DEMO_MODE=1`, its own `TEAM_TOKEN` and a `DEMO_DASHBOARD_KEY`. Visitors sign in as on any dashboard, but `/login` shows `DEMO_DASHBOARD_KEY` filled in and says it is because this is a demo, so they walk through the real sign-in without hunting for a secret. The same page previews the made-up team, explains what each way to sign in opens on a real dashboard, and lists what to do next. It also says that uploads are private and when they are deleted. Whoever signs in, with the key or through the provider, sees the team view. A second button on that page and a link in the banner open one made-up teammate's own view instead. It is what a [company account](#signing-in-with-your-company-account) shows on a real dashboard, and the banner switches back to the team. That view has no Upload metrics button, since a visitor's upload shows up in the team view only. A wrong key is not throttled in demo mode, for the same reason as the token below. Company sign-in works in the demo too: set the OIDC variables with `OIDC_ALLOWED_DOMAINS=*` and the CLI sign-in page offers both ways in, the provider's button and, below it, the team token with a name and any email. Either way the upload stays in the browser that signed in.

It shows a team of made-up people whose months follow the calendar, so the demo never looks stale. Visitors can upload their own profile from the header's Upload metrics button: the team token is shown to everyone, filled in on the CLI sign-in page and in the copied upload command. They sign in with their own email; the made-up people's addresses are turned away, so nobody can pose as one of them.

Each visitor's upload is private to their browser. Signing in from the browser gives it a visitor cookie, the upload is stored in a database of that visitor's own, and the pages show the fictional team plus that visitor's uploads, nobody else's. So nobody can deface the demo or overwrite someone else's data. The CLI sign-in page and the banner say so. Clearing cookies or switching browsers hides the upload. The sign-in without a browser (`--team-token`, `--name`, `--email`) is refused in demo mode, since it has no browser to keep the visitor.

When the month changes, the made-up people move forward and the visitors' uploads stay. Mount a volume as for any dashboard, or the uploads are lost on the next deploy. Each visitor who signs in adds a small database under `demo-visitors/` on it. Since the token is public, two guards keep a script from filling the volume: at most 30 new visitors a minute (one count for everyone behind Railway's proxy), and once `demo-visitors/` reaches `DEMO_MAX_VISITOR_MB` (1024 by default) the demo takes no new visitors or uploads. Returning visitors still see what they uploaded. A visitor's database that nobody opened for 30 days is deleted, so a full demo takes visitors again as old ones go. A wrong token is not throttled in demo mode: the token is public anyway, and a shared count would let one script lock everyone out.

The demo keeps its data next to the real database, in `demo.db` and `demo-visitors/`. If you set `DEMO_MODE=1` on your real dashboard by mistake, your team's data is hidden, not shown and not deleted: unset it and the data is back. Your `DASHBOARD_KEY` is never shown: a demo signs in with `DEMO_DASHBOARD_KEY` only, and the container refuses to start in demo mode without it. The team token is another matter: the demo shows it to everyone who signs in, so if the flag was on with a `DEMO_DASHBOARD_KEY` set, anyone could copy your real token. Rotate `TEAM_TOKEN` after you turn the flag off, and give a demo a token of its own.

To try it locally, run `DATA_DIR=/tmp/gnomon-demo DEMO_MODE=1 TEAM_TOKEN=demo DEMO_DASHBOARD_KEY=demo-key pnpm dev` in `dashboard/`. `DATA_DIR` points the databases at a folder you can write to; without it the dashboard uses `/data`, which only exists in the container.

## What the dashboard shows

Everything is computed when a page loads, from the raw `summary.json` uploads, so a newer CLI never needs a server migration. Each upload belongs to one person and one month. The calculations live in [`dashboard/src/lib/metrics.ts`](https://github.com/xmartlabs/gnomon/blob/main/dashboard/src/lib/metrics.ts). For what the scores mean, see [How scoring works](../metrics/how-scoring-works.md).

### Team page

A month selector offers the three most recent months with uploads. Every team figure is for the selected month and counts only the people who uploaded that month. The tier distribution says how many people that is.

- **Team AQ and its change.** The average AQ of the people who uploaded, rounded. The change is the average of each person's change from their previous upload.
- **Team trend.** The team AQ for each of the three months in the selector.
- **Tokens and cost.** Total tokens for the month, and an estimated cost, each with the change from the previous month. Each person counts once, from their upload for that exact month.
- **Pillar averages.** The average 0-100 score of each AQ pillar, with its share of AQ beside it.
- **Model mix.** Each model's share of the month's tokens. The three largest models are shown and the rest are grouped as "Other".
- **Tier distribution.** How many people are at each of the six AQ levels, from Novice to Elite. Levels with nobody in them are still shown.
- **People table.** One row per person from their latest upload: AQ, level, change from the previous upload, an AQ sparkline, their strongest pillar, tokens and cost. The strongest pillar is the one with the highest 0-100 score. A pillar's weight is only its share of AQ, so it doesn't factor into the pick.

Cost is an estimate, not a bill. Tokens are priced per model from approximate list prices in [`dashboard/src/lib/pricing.ts`](https://github.com/xmartlabs/gnomon/blob/main/dashboard/src/lib/pricing.ts): input, output, cache reads and cache writes each have their own price per million tokens. The price is picked by matching the model name (`opus`, `sonnet`, `haiku`, `gpt`, `gemini`), and an unknown model gets the mid-tier price. Edit that file to match your team's prices.

### Person page

One person's profile for one month, with links to their previous and next months:

- **AQ and level**, the change from the previous upload, and the level over time.
- **GStack scorecard**: the three build axes, each with its trend.
- **AQ breakdown**: every pillar and its axes with their scores.
- **Counters**: planning ratio, error recovery, errors per 100 tool calls, average iteration depth, git churn, median fan-out, compounding writes and active days. These are plain counts from the upload. They don't judge.
- **Usage**: sessions, prompts and tool calls per prompt for the month.
- **Model mix**: each model's share of the person's turns.
- **Archetype**, and AI coaching suggestions when `LLM_API_KEY` is set.

## Signing in to the dashboard

Seeing the whole team needs `DASHBOARD_KEY`, a secret separate from the `TEAM_TOKEN` your team uploads with, or, with OIDC on, signing in under an email listed in `OIDC_MANAGER_EMAILS`. Everyone who uploads has `TEAM_TOKEN`; only whoever should see the whole team gets `DASHBOARD_KEY`. The first visit opens a sign-in page, and the browser then keeps a session for 30 days.

"Sign out" in the header ends the session in that browser. Sessions are signed cookies, not server records, so ending them everywhere still takes a key change: changing `DASHBOARD_KEY` signs every browser out at once. Changing `TEAM_TOKEN` signs nobody out of the dashboard; rotate it when someone leaves the team, and the CLI asks for the new one at its next sign-in.

The key form stays closed while `DASHBOARD_KEY` is unset, empty or equal to `TEAM_TOKEN`: an equal key would let everyone who uploads read everyone else's metrics again. Without OIDC, teammates cannot see their own profile on the dashboard; they read their results in the CLI and in the `profile.html` each run writes. So that they still know how to upload, `/login` shows the upload command for this server under the key form, with a reminder to ask the manager for the team token (never the token itself). With OIDC on, that hint is gone: teammates sign in and find the command behind "Upload metrics" in the header.

While nobody has uploaded yet, the dashboard shows the upload steps. The manager's **Copy** puts `TEAM_TOKEN` into the copied command, so it can go to the team as is; the page shows the token masked and nowhere else. With `COPY_COMMAND_WITH_TOKEN=0`, or when the browser blocks the copy, a **Reveal** button shows the token on its own instead. Either way the token is fetched only on that click, never written into the page, and a revealed token hides itself again after 30 seconds. This means a browser session can recover `TEAM_TOKEN`: if a laptop with a session is lost, rotate `DASHBOARD_KEY`, which signs that browser out, and `TEAM_TOKEN`. A manager signed in with the provider is signed out by removing their email from `OIDC_MANAGER_EMAILS` instead: rotating the key does not touch that session.

`DASHBOARD_KEY` is still one shared secret, and without OIDC an upload does not prove who sent it, so a private network is still the safer place for the dashboard when you can choose. `/api/health` needs no sign-in and answers only whether the database opens; deploy health checks use it.

## Signing in with your company account

Turn on OpenID Connect (OIDC) and your identity provider (Google Workspace, Okta, Keycloak, Auth0, Microsoft Entra and others) proves who everyone is:

- **Uploads carry a proven identity.** The CLI sign-in no longer asks for a name and email; the person signs in with the provider, and the upload is filed under the email the provider verified. Nobody can upload as somebody else.
- **Each teammate sees their own metrics.** On `/login`, "Sign in with …" opens the dashboard on the person's own latest month. "My metrics" in the header takes them back to their profile. Other people's profiles and the team page are not found for them. Signing in does not add anyone to the team page; their first upload does.
- **Managers can sign in with their own account.** List their emails in `OIDC_MANAGER_EMAILS` and, signed in with the provider, they see everyone, as the `DASHBOARD_KEY` holder does. The list is checked on every page load, so removing an email takes the team view away right away. `DASHBOARD_KEY` keeps working and stays optional: keep it for a dashboard without OIDC, or as a way in when the provider is down.
- **`TEAM_TOKEN` becomes optional.** Set, the CLI asks for it and the provider sign-in, so only people you gave it to can upload, and only the manager can reveal it. Unset, the provider alone decides, and no page mentions a team token.
- **People without a company account can still upload, if you allow it.** With `OIDC_ALLOW_TEAM_TOKEN=1` and `TEAM_TOKEN` set, the CLI sign-in also takes the team token with a typed name and email, for emails outside `OIDC_ALLOWED_DOMAINS` only. See [People without a company account](company-sign-in.md#people-without-a-company-account).

To set it up, follow [Set up sign-in with your company account](company-sign-in.md). It works for any OIDC provider, with Google Workspace on Railway as the worked example. In short: register a web application with your provider whose redirect URI is `PUBLIC_URL/api/oidc/callback`, set `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_ALLOWED_DOMAINS` and `PUBLIC_URL`, and restart the container. All five are needed: with only some of them set, the container refuses to start and names the missing ones, rather than quietly falling back to the typed-email sign-in.

`OIDC_ALLOWED_DOMAINS` is what keeps out personal accounts: someone who picks their own Gmail account by mistake is refused, unless you set it to `*`. The provider must also mark the email as verified.

### Sessions and outages

A teammate's session lasts 7 days. Removing a domain from `OIDC_ALLOWED_DOMAINS` signs its people out on their next page load, and changing the provider or client signs every teammate out. If the provider is down, its sign-in shows "provider unavailable"; the dashboard key, existing sessions and uploads in progress keep working.

## Deploying to a Linux VM

This guide is maintained next to the deploy code, in [`dashboard/deploy/README.md`](https://github.com/xmartlabs/gnomon/blob/main/dashboard/deploy/README.md).

--8<-- "dashboard/deploy/README.md:2"
