<span class="gn-label">Teams</span>

# Set up sign-in with your company account

<p class="gn-thesis">Turn this on and people sign in to the dashboard with the account your company already gives them. Each person sees their own metrics, managers see the whole team, and nobody can upload under someone else's name. Any OpenID Connect (OIDC) provider works: Google Workspace, Okta, Microsoft Entra, Keycloak, Auth0 and others.</p>

The steps are the same for every provider. The examples use Google Workspace and a dashboard on Railway; where your provider or host differs, the step says what to change.

You need:

- A dashboard that is already deployed and has a public URL. If you don't have one yet, [deploy it first](dashboard.md#deploy-on-railway). Your provider asks for that URL before it gives you a client.
- An admin account on your identity provider, or someone who has one, to register the client.

## How it fits together

Four values have to agree with each other, or sign-in fails:

| Value | Where it lives | Example |
|-------|----------------|---------|
| Dashboard URL | Your host. On Railway: **Settings → Networking** | `https://gnomon-production.up.railway.app` |
| `PUBLIC_URL` | The dashboard's variables | `https://gnomon-production.up.railway.app` |
| Redirect URI | Your provider, on the client you register | `https://gnomon-production.up.railway.app/api/oidc/callback` |
| Client ID and secret | Your provider gives them, the dashboard's variables store them | `1234-abc.apps.googleusercontent.com` |

`PUBLIC_URL` is the dashboard URL. The redirect URI is that same URL followed by `/api/oidc/callback`. Copy them, don't retype them: one extra character breaks sign-in.

## Step 1: Copy your dashboard URL

On Railway, open your gnomon service, then **Settings → Networking**, copy the public domain, such as `gnomon-production.up.railway.app`, and put `https://` in front of it. On any other host, it is the address people type to open the dashboard.

That is your `PUBLIC_URL`. It has no path and no trailing slash: `https://gnomon-production.up.railway.app`, not `https://gnomon-production.up.railway.app/login`.

If you set up a custom domain, such as `gnomon.example.com`, use that one instead. People must open the dashboard on the same address you put in `PUBLIC_URL`, because the sign-in cookie belongs to that host.

## Step 2: Register the dashboard with your provider

Whatever the provider, you register one client with these settings:

| Setting | Value |
|---------|-------|
| Application type | **Web application**: a confidential client, one that has a client secret |
| Redirect URI | Your dashboard URL followed by `/api/oidc/callback` |
| Scopes | `openid`, `email` and `profile` |

The provider must also mark each email as verified, or every sign-in is refused. Google, Okta, Keycloak and Auth0 do this already. On Microsoft Entra, add the `email_verified` optional claim to the app registration.

When you're done, copy the **client ID** and the **client secret** somewhere safe for the next step.

### Example: Google Workspace

1. Open the [Google Cloud console](https://console.cloud.google.com/apis/credentials) and pick, or create, a project for the dashboard.
2. Set up the **OAuth consent screen** and choose **Internal** as its audience, so only accounts in your Workspace can sign in. **Internal** is only offered when the project belongs to your Workspace organization; if you don't see it, create the project under that organization.
3. Go to **Credentials → Create credentials → OAuth client ID**.
4. As **Application type**, choose **Web application**, and give it a name, such as `gnomon dashboard`.
5. Under **Authorized redirect URIs**, add your dashboard URL followed by `/api/oidc/callback`:

   ```text
   https://gnomon-production.up.railway.app/api/oidc/callback
   ```

   Leave **Authorized JavaScript origins** empty; the dashboard doesn't need it.
6. Click **Create**, then copy the **Client ID** and the **Client secret**.

Google can take a few minutes to apply a new redirect URI. If you try to sign in right away and see `redirect_uri_mismatch`, wait and try again.

## Step 3: Set the variables

On Railway, open your gnomon service, then the **Variables** tab, and add each of these. On another host, put them wherever the container reads its settings, such as the `.env` file.

| Variable | Value |
|----------|-------|
| `OIDC_ISSUER` | Your provider's issuer URL. See [Finding your issuer](#finding-your-issuer) |
| `OIDC_CLIENT_ID` | The client ID from step 2 |
| `OIDC_CLIENT_SECRET` | The client secret from step 2 |
| `OIDC_ALLOWED_DOMAINS` | Your company's email domain, such as `example.com`. Several go comma-separated: `example.com,example.org`. `*` lets anyone in, see [Open sign-in to any account](#open-sign-in-to-any-account) |
| `PUBLIC_URL` | The dashboard URL from step 1 |
| `OIDC_PROVIDER_NAME` | The name your team knows the provider by, such as `Google` or `Okta`. The button then reads "Sign in with Google". Optional: without it, the button reads "Sign in with your company account" |
| `OIDC_MANAGER_EMAILS` | The emails that should see the whole team, comma-separated: `ana@example.com,bo@example.com`. Optional, but without it only the `DASHBOARD_KEY` holder sees the team |

The first five are required together. With only some of them set, the dashboard refuses to start and its log names the missing ones, so it never runs half-configured.

On Railway, variable changes are staged: press **Deploy** on the banner to apply them. The service restarts with sign-in on. Elsewhere, restart the container.

For Google, the whole set looks like this. On Railway you can paste it into the Variables tab's **RAW Editor**:

```bash
OIDC_ISSUER=https://accounts.google.com
OIDC_CLIENT_ID=1234-abc.apps.googleusercontent.com
OIDC_CLIENT_SECRET=GOCSPX-...
OIDC_ALLOWED_DOMAINS=example.com
PUBLIC_URL=https://gnomon-production.up.railway.app
OIDC_PROVIDER_NAME=Google
OIDC_MANAGER_EMAILS=you@example.com
```

### Finding your issuer

The issuer is the base address of your provider's OIDC configuration. Adding `/.well-known/openid-configuration` to it opens a JSON document, and that document's `"issuer"` field must be exactly the value you set, so copy it from there. Typical values:

| Provider | `OIDC_ISSUER` |
|----------|---------------|
| Google Workspace | `https://accounts.google.com` |
| Microsoft Entra | `https://login.microsoftonline.com/<tenant-id>/v2.0` |
| Okta | `https://<your-org>.okta.com` |
| Keycloak | `https://<your-keycloak-host>/realms/<realm>` |
| Auth0 | `https://<your-tenant>.auth0.com/` |

The dashboard reads that document on the first sign-in, not when it starts. A wrong issuer therefore deploys fine and shows up when someone tries to sign in.

## Step 4: Check that it works

When the deploy finishes:

- [ ] Open the dashboard URL. The sign-in page shows the **Sign in with …** button, named after `OIDC_PROVIDER_NAME`.
- [ ] Sign in with an email listed in `OIDC_MANAGER_EMAILS`. You land on the team page.
- [ ] Sign in as a teammate who is not a manager and has uploaded. They land on their own metrics, and the team page is not found for them.
- [ ] Try an account outside `OIDC_ALLOWED_DOMAINS`, such as a personal Gmail account. It is refused.
- [ ] Run `uvx gnomon-cli --dashboard-url=https://gnomon-production.up.railway.app`. The CLI sends you to your provider instead of asking for your name and email, and the upload is filed under the email the provider verified.

## What changes for your team

| | Before | With company sign-in |
|---|---|---|
| Uploading | `TEAM_TOKEN` plus a typed name and email | Provider sign-in, plus `TEAM_TOKEN` while it is set |
| Teammates | Can't see their own metrics on the dashboard | See their own metrics, nobody else's |
| Managers | Sign in with `DASHBOARD_KEY` | Sign in with the provider if listed in `OIDC_MANAGER_EMAILS`; `DASHBOARD_KEY` still works |
| Typed names and emails | Accepted | Refused: the CLI says to sign in in the browser. With `OIDC_ALLOW_TEAM_TOKEN=1`, accepted for emails outside your company's domains |

`TEAM_TOKEN` becomes optional. The Railway template generated one, and while it is set the CLI asks for it as well as the provider sign-in, so only people you gave it to can upload. Delete the variable if you want the provider alone to decide who uploads.

`DASHBOARD_KEY` keeps working. Keep it as a way in for when the provider is down, or delete it and rely on `OIDC_MANAGER_EMAILS`.

## People without a company account

By default, turning on company sign-in means only people with an account on the provider can upload. If some of your team don't have one, such as contractors or guests, let them keep the team token sign-in:

1. Keep `TEAM_TOKEN` set and share it with them.
2. Set `OIDC_ALLOW_TEAM_TOKEN=1`, then deploy again.

The CLI sign-in page then shows two ways in. People with an account press **Sign in with …** as before. Below it, under **No … account?**, the others enter the team token with their name and an email, and press **Authorize with the team token**. The headless sign-in (`--team-token`, `--name` and `--email`) works for them too.

The token sign-in only takes emails **outside** `OIDC_ALLOWED_DOMAINS`. A company address, such as `ana@example.com`, or one on a company subdomain, such as `ana@eng.example.com`, is sent back to the provider's button, so nobody holding the token can upload as a teammate. Emails that only look like a company address, with a lookalike character or a trailing dot, are refused as well.

What these people get is the same as on a dashboard without company sign-in: they upload under the email they typed, and they read their results in the CLI and its `profile.html`. They can't sign in to the dashboard, because the provider doesn't know them. Their uploads show on the team page like everyone else's.

Without `TEAM_TOKEN`, `OIDC_ALLOW_TEAM_TOKEN` does nothing: there is no token to check, and the log warns about it at start.

## Open sign-in to any account

To let anyone with an account on the provider sign in, such as every Gmail user, set:

```text
OIDC_ALLOWED_DOMAINS=*
```

Only the bare `*` works. A pattern like `*.example.com` matches nothing, and an empty value still counts as unset, so a forgotten variable stops the container instead of opening the dashboard to everyone. The provider must still mark the email as verified.

With Google, the client must also accept accounts outside your Workspace: choose **External** as the audience instead of **Internal**, then **Publish app** so it leaves testing mode. While in testing, only the test users you list can sign in.

Know what you are opening up:

- Anyone who signs in can upload their profile. Their uploads use space on the volume and count in the team's averages.
- Each person still sees only their own profile. Seeing the whole team still takes `DASHBOARD_KEY` or an email in `OIDC_MANAGER_EMAILS`.
- Nobody is outside the allowed domains, so `OIDC_ALLOW_TEAM_TOKEN` does nothing and the token sign-in stays closed. A [public demo](dashboard.md#run-a-public-demo) is the exception: it keeps the token sign-in open beside the provider.

## When something goes wrong

| What you see | Cause | Fix |
|--------------|-------|-----|
| The log says `FATAL: OIDC is partially configured — missing: …` and the dashboard doesn't start | One of the five required variables is empty or missing | Add the variables it names, then deploy again |
| The log says `FATAL: OIDC is misconfigured — invalid: …` | A URL is malformed, or `OIDC_ALLOWED_DOMAINS` has no domain in it | Check that `OIDC_ISSUER` and `PUBLIC_URL` start with `https://` and that `PUBLIC_URL` has no path |
| The provider shows a redirect URI error, such as Google's `redirect_uri_mismatch` | The redirect URI on the client is not exactly `PUBLIC_URL/api/oidc/callback`, or the provider hasn't applied it yet | Compare both character by character, then wait a few minutes |
| The server log shows `invalid_client` | Wrong client ID or client secret | Copy both again from the provider |
| The sign-in page says "The sign-in provider is unavailable. Try again later." and the log shows `[oidc] provider unavailable` | The dashboard can't reach the provider, or `OIDC_ISSUER` is wrong | Check the issuer against [Finding your issuer](#finding-your-issuer). Meanwhile, sign in with `DASHBOARD_KEY`; existing sessions and uploads keep working |
| Every sign-in comes back to the sign-in page | The dashboard was opened on another address than `PUBLIC_URL`, so the browser drops the cookie | Open it on the exact `PUBLIC_URL` address |
| Every sign-in is refused, even for allowed domains | The provider doesn't send `email_verified` | On Microsoft Entra, add the `email_verified` optional claim |
| One teammate is refused | Their email's domain is not in `OIDC_ALLOWED_DOMAINS`. Subdomains don't count: `eng.example.com` needs its own entry | Add their domain |
| A manager sees only their own metrics | Their email is not in `OIDC_MANAGER_EMAILS`, or is spelled differently | Fix the list and deploy again. It is checked on every page load |

On Railway, the log is under the service's **Deployments → View logs**. It names the variables that are wrong, never their values.

## Day-to-day

- **Add a manager:** add their email to `OIDC_MANAGER_EMAILS` and deploy.
- **Remove a manager:** remove their email and deploy. They lose the team view on their next page load.
- **Someone leaves the company:** once their account is disabled at the provider, they can't sign in again, but a session they already have lasts up to 7 days. To end it sooner, register a new client and set its ID and secret. A new client ID signs every teammate out; a new secret on the same client signs nobody out.
- **Move to a new address:** update `PUBLIC_URL` and the redirect URI on the client together.

## Try it on your machine first

Add `http://localhost:3000/api/oidc/callback` to the client's redirect URIs, put the variables in `dashboard/.env.local` with `PUBLIC_URL=http://localhost:3000` and a `DASHBOARD_KEY`, and run `pnpm dev` from `dashboard/`. Open `http://localhost:3000`, not `127.0.0.1`: the cookie belongs to the host in `PUBLIC_URL`. Upload as yourself with `uvx gnomon-cli --dashboard-url=http://localhost:3000`.

For every setting the dashboard reads, see [Settings](dashboard.md#settings).
