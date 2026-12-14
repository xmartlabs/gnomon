<span class="gn-label">Teams</span>

# Sharing a profile

<p class="gn-thesis">Sharing is opt-in. Running `xl-ai-insights` without `--local` uploads your `summary.json`, the counts and scores with no prompts or file contents, so you can follow your profile over time and your team can see it on a dashboard.</p>

This page covers `xl-ai-insights`, which uploads to the default Xmartlabs server. To share with your own team instead, run the generic `gnomon` command against [your team dashboard](dashboard.md#point-the-cli-at-your-dashboard): `uvx gnomon-cli --dashboard-url=URL`. Signing in, the month plan and the flags below work the same way.

## Share your profile

```bash
uvx --from gnomon-cli xl-ai-insights
```

It accepts the same source names and directory flags as a local run, plus the [sharing flags](../get-started/usage.md#sharing-runs):

```bash
uvx --from gnomon-cli xl-ai-insights claude
uvx --from gnomon-cli xl-ai-insights --no-open
uvx --from gnomon-cli xl-ai-insights --window=3
uvx --from gnomon-cli xl-ai-insights --dry-run
```

To send your profile to your own team's server instead of the default one, see [Point the CLI at your dashboard](dashboard.md#point-the-cli-at-your-dashboard).

## What happens

1. gnomon runs the same local analysis to compute your metrics.
2. It opens your browser for a one-time sign-in. The page sends a token back to the CLI on `127.0.0.1:8799`.
3. It uploads `summary.json`, tied to your account through that sign-in. [Privacy](../project/privacy.md#what-is-uploaded) lists every field.
4. It opens your report page. On a [self-hosted dashboard](dashboard.md) that is an upload confirmation: the profile itself needs the dashboard key, or a sign-in with [your company account](dashboard.md#signing-in-with-your-company-account) if the dashboard uses one.

If the browser can't open, for example on a headless machine or in CI, or the sign-in takes longer than 120 seconds, the command prints a warning and stops. On a self-hosted dashboard, `gnomon` can [sign in without the browser](dashboard.md#sign-in-without-the-browser-form) instead. Nothing is uploaded. If you don't want to share at all, use `--local`.

## Which months are uploaded

With no flags, gnomon uploads the current month. When the previous month is missing on the server or was scored under another scoring contract, it rebuilds and uploads that month first.

- `--backfill[=N]` uploads each of the last N months (default 6, at most 12).
- `--force` re-uploads every month, up to the last 12, whatever the server already has.
- `--dry-run` prints the plan, and why each month is in it, without uploading anything.

Each month is scored over a trailing window of `--window=N` calendar months ending in that month. The default is 1, so a month is scored on that month alone.

Uploads larger than 900 KiB are refused before they are sent, because the server would reject them.

## Release check

Uploading requires the installed CLI to match the latest published release exactly. Before signing in, gnomon makes one request to check. If your version differs, including a newer build from `main`, it stops and prints the refresh command. If the request fails or times out, the run continues. `--local` runs never check: they make no network calls.

`gnomon` checks uploads against PyPI (what `uvx` installs), and prints:

```bash
uvx --refresh gnomon-cli
```

It skips the check for `--help`, for a `--dry-run` with `--force` or `--backfill`, and when it runs from a checkout (no installed package, or a `pip install -e .` / `pip install .` of a local directory).

`xl-ai-insights` checks only uploads to the default server, against GitHub Releases, and prints:

```bash
uvx --refresh --from gnomon-cli xl-ai-insights
```

It skips the check for `--local`, for `--help`, and when you upload to another server.

Pass `--allow-stale-cli` to either command to continue anyway.

## Where the files go

A sharing run writes its files to a new temporary directory and keeps it after the run. It prints the path unless you pass `--quiet`. To keep the files somewhere specific, pass `--output-dir=PATH`, for example `--output-dir=.` for the current directory. Files with the same names there are overwritten.

The files include `narrative_input.md`, which holds excerpts from your transcripts. It is never uploaded; don't share it.
