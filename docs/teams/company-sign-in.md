<span class="gn-label">Teams</span>

# Set up sign-in with Google

<p class="gn-thesis">Turn this on and people sign in to the dashboard with their company Google account. Each person sees their own metrics, managers see the whole team, and nobody can upload under someone else's name. This page sets it up on a Railway deploy, from the Google client to the first sign-in.</p>

You need:

- A dashboard that is already deployed and has a public URL. If you don't have one yet, [deploy it first](dashboard.md#deploy-on-railway). Google needs that URL before it gives you a client.
- An admin account in your Google Workspace, or someone who has one, to create the OAuth client.

Plan for 15 minutes. Other providers (Okta, Keycloak, Auth0, Microsoft Entra) work the same way; see [Other providers](#other-providers).

## How it fits together

Four values have to agree with each other, or sign-in fails:

| Value | Where it lives | Example |
|-------|----------------|---------|
| Dashboard URL | Railway, **Settings → Networking** | `https://gnomon-production.up.railway.app` |
| `PUBLIC_URL` | Railway, **Variables** | `https://gnomon-production.up.railway.app` |
| Redirect URI | Google, on the OAuth client | `https://gnomon-production.up.railway.app/api/oidc/callback` |
| Client ID and secret | Google gives them, Railway stores them | `1234-abc.apps.googleusercontent.com` |

`PUBLIC_URL` is the dashboard URL. The redirect URI is that same URL followed by `/api/oidc/callback`. Copy them, don't retype them: one extra character breaks sign-in.

## Step 1: Copy your dashboard URL

In Railway, open your gnomon service, then **Settings → Networking**. Copy the public domain, such as `gnomon-production.up.railway.app`, and put `https://` in front of it.

That is your `PUBLIC_URL`. It has no path and no trailing slash: `https://gnomon-production.up.railway.app`, not `https://gnomon-production.up.railway.app/login`.

If you set up a custom domain, such as `gnomon.example.com`, use that one instead. People must open the dashboard on the same address you put in `PUBLIC_URL`, because the sign-in cookie belongs to that host.

## Step 2: Create the OAuth client in Google

1. Open the [Google Cloud console](https://console.cloud.google.com/apis/credentials) and pick, or create, a project for the dashboard.
2. Set up the **OAuth consent screen** and choose **Internal** as its audience. Only accounts in your Workspace can sign in then. **Internal** is only offered when the project belongs to your Workspace organization; if you don't see it, create the project under that organization.
3. Go to **Credentials → Create credentials → OAuth client ID**.
4. As **Application type**, choose **Web application**. Give it a name, such as `gnomon dashboard`.
5. Under **Authorized redirect URIs**, add your dashboard URL followed by `/api/oidc/callback`:

   ```text
   https://gnomon-production.up.railway.app/api/oidc/callback
   ```

   Leave **Authorized JavaScript origins** empty; the dashboard doesn't need it.
6. Click **Create**. Copy the **Client ID** and the **Client secret** somewhere safe for the next step.

Google can take a few minutes to apply a new redirect URI. If you try to sign in right away and see `redirect_uri_mismatch`, wait and try again.

## Step 3: Add the variables in Railway

Open your gnomon service, then the **Variables** tab. Add each of these, or fill it in if the template already created it empty:

| Variable | Value |
|----------|-------|
| `OIDC_ISSUER` | `https://accounts.google.com`, exactly |
| `OIDC_CLIENT_ID` | The client ID from step 2 |
| `OIDC_CLIENT_SECRET` | The client secret from step 2 |
| `OIDC_ALLOWED_DOMAINS` | Your company's email domain, such as `example.com`. Several go comma-separated: `example.com,example.org` |
| `PUBLIC_URL` | The dashboard URL from step 1 |
| `OIDC_PROVIDER_NAME` | `Google`, so the button reads "Sign in with Google". Optional |
| `OIDC_MANAGER_EMAILS` | The emails that should see the whole team, comma-separated: `ana@example.com,bo@example.com`. Optional, but without it only the `DASHBOARD_KEY` holder sees the team |

The first five are required together. With only some of them set, the dashboard refuses to start and its deploy log names the missing ones, so it never runs half-configured.

Railway stages variable changes. Press **Deploy** on the banner it shows to apply them; the service restarts with sign-in on.

Pasted into Railway's **RAW Editor**, the whole set looks like this:

```bash
OIDC_ISSUER=https://accounts.google.com
OIDC_CLIENT_ID=1234-abc.apps.googleusercontent.com
OIDC_CLIENT_SECRET=GOCSPX-...
OIDC_ALLOWED_DOMAINS=example.com
PUBLIC_URL=https://gnomon-production.up.railway.app
OIDC_PROVIDER_NAME=Google
OIDC_MANAGER_EMAILS=you@example.com
```

## Step 4: Check that it works

When the deploy finishes:

- [ ] Open the dashboard URL. The sign-in page shows **Sign in with Google**.
- [ ] Sign in with an email listed in `OIDC_MANAGER_EMAILS`. You land on the team page.
- [ ] Sign in as a teammate who is not a manager and has uploaded. They land on their own metrics, and the team page is not found for them.
- [ ] Try a personal Gmail account. It is refused.
- [ ] Run `uvx gnomon-cli --dashboard-url=https://gnomon-production.up.railway.app`. The CLI sends you to Google instead of asking for your name and email, and the upload is filed under your Google email.

## What changes for your team

| | Before | With Google sign-in |
|---|---|---|
| Uploading | `TEAM_TOKEN` plus a typed name and email | Google sign-in, plus `TEAM_TOKEN` while it is set |
| Teammates | Can't see their own metrics on the dashboard | See their own metrics, nobody else's |
| Managers | Sign in with `DASHBOARD_KEY` | Sign in with Google if listed in `OIDC_MANAGER_EMAILS`; `DASHBOARD_KEY` still works |
| Typed names and emails | Accepted | Refused: the CLI says to sign in in the browser |

`TEAM_TOKEN` becomes optional. The Railway template generated one, and while it is set the CLI asks for it as well as the Google sign-in, so only people you gave it to can upload. Delete the variable if you want Google alone to decide who uploads.

`DASHBOARD_KEY` keeps working. Keep it as a way in for when Google is down, or delete it and rely on `OIDC_MANAGER_EMAILS`.

## When something goes wrong

| What you see | Cause | Fix |
|--------------|-------|-----|
| The deploy log says `FATAL: OIDC is partially configured — missing: …` | One of the five required variables is empty or missing | Add the variables it names, then **Deploy** |
| The deploy log says `FATAL: OIDC is misconfigured — invalid: …` | A URL is malformed, or `OIDC_ALLOWED_DOMAINS` has no domain in it | Check that `OIDC_ISSUER` and `PUBLIC_URL` start with `https://` and that `PUBLIC_URL` has no path |
| Google shows `redirect_uri_mismatch` | The redirect URI on the Google client is not exactly `PUBLIC_URL/api/oidc/callback`, or Google hasn't applied it yet | Compare both character by character, then wait a few minutes |
| The server log shows `invalid_client` | Wrong client ID or client secret | Copy both again from the Google client |
| Every sign-in comes back to the sign-in page | The dashboard was opened on another address than `PUBLIC_URL`, so the browser drops the cookie | Open it on the exact `PUBLIC_URL` address |
| A teammate is refused | Their email's domain is not in `OIDC_ALLOWED_DOMAINS`. Subdomains don't count: `eng.example.com` needs its own entry | Add their domain |
| A manager sees only their own metrics | Their email is not in `OIDC_MANAGER_EMAILS`, or is spelled differently | Fix the list and **Deploy**. It is checked on every page load |
| The button says "provider unavailable" | Google could not be reached | Sign in with `DASHBOARD_KEY` meanwhile; existing sessions and uploads keep working |

The server log is in Railway under the service's **Deployments → View logs**. It names the variables that are wrong, never their values.

## Day-to-day

- **Add a manager:** add their email to `OIDC_MANAGER_EMAILS` and **Deploy**.
- **Remove a manager:** remove their email and **Deploy**. They lose the team view on their next page load.
- **Someone leaves the company:** once their Google account is disabled, they can't sign in again, but a session they already have lasts up to 7 days. To end it sooner, create a new OAuth client in Google and put its ID and secret in Railway. A new client ID signs every teammate out; a new secret on the same client signs nobody out.
- **Move to a new domain:** update `PUBLIC_URL` and the redirect URI on the Google client together.

## Try it on your machine first

Add `http://localhost:3000/api/oidc/callback` to the client's redirect URIs, put the variables in `dashboard/.env.local` with `PUBLIC_URL=http://localhost:3000` and a `DASHBOARD_KEY`, and run `pnpm dev` from `dashboard/`. Open `http://localhost:3000`, not `127.0.0.1`: the cookie belongs to the host in `PUBLIC_URL`. Upload as yourself with `uvx gnomon-cli --dashboard-url=http://localhost:3000`.

## Other providers

Any OpenID Connect provider works. The steps are the same; only step 2 and `OIDC_ISSUER` change:

1. Register a **web application** (a confidential client, one with a secret) with your provider.
2. Set its redirect URI to `PUBLIC_URL/api/oidc/callback`.
3. Set `OIDC_ISSUER` to the provider's issuer URL. It is the address that serves `/.well-known/openid-configuration`, such as `https://your-org.okta.com` for Okta.
4. Set `OIDC_PROVIDER_NAME` to the name your team knows, such as `Okta`.

The provider must mark each email as verified, or the sign-in is refused. Google, Okta, Keycloak and Auth0 do. On Microsoft Entra, add the `email_verified` optional claim to the app registration.

For every setting the dashboard reads, see [Settings](dashboard.md#settings).
