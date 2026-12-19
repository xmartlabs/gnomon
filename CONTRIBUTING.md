# Contributing to gnomon

Thanks for considering a contribution. This repo hosts both the CLI (Python,
stdlib-only) and the self-hosted team dashboard (Next.js). See the root
[README](https://github.com/xmartlabs/gnomon/blob/main/README.md) for what each does.

A Code of Conduct and a security-reporting policy are coming soon; this file
will link them once they exist.

## Development setup

- Python 3.8+ (`pyproject.toml` requires `>=3.8`; CI runs 3.11).
- No install step for the CLI itself:

  ```bash
  git clone https://github.com/xmartlabs/gnomon
  cd gnomon
  python3 paxel.py --help
  ```

- **Hard rule: the CLI has zero runtime dependencies** (`dependencies = []` in
  `pyproject.toml`). "No dependencies, stdlib only" is a headline product
  claim, not an accident. A PR that adds one needs an explicit justification
  in the PR description.
- Dashboard (`dashboard/`): Node 22 + pnpm.

  ```bash
  cd dashboard
  pnpm install --frozen-lockfile
  ```

## Running the tests

```bash
# CLI
python3 -m py_compile paxel.py
python3 -m unittest discover -s tests -v

# Dashboard
cd dashboard
pnpm test                                        # unit
pnpm exec playwright install --with-deps chromium
pnpm test:e2e                                     # e2e, against the standalone build
```

Both suites gate every PR via `.github/workflows/ci.yml`.

### A test that will surprise you

[`tests/test_documentation_contract.py`](https://github.com/xmartlabs/gnomon/blob/main/tests/test_documentation_contract.py)
reads three pages of the [docs site](https://xmartlabs.github.io/gnomon/get-started/why-gnomon/) at
runtime, `docs/get-started/usage.md`, `docs/project/privacy.md`, and
`docs/metrics/scoring-reference.md`, and asserts exact substrings are present
(and a few are absent). Docs and code ship together here. Editing docs prose
can break CI just like editing code can. If you touch the scoring contract or its documentation,
run this test explicitly before opening a PR:

```bash
python3 -m unittest tests.test_documentation_contract -v
```

### Faster local runs while testing

A local run also builds six trend months and a six-month self-heal window for the upload,
so it reads about six months of transcripts even for a one-month window. When you only
need the scored window (comparing two branches, checking a fix on your own month), set
`GNOMON_WINDOW_ONLY=1`:

```bash
GNOMON_WINDOW_ONLY=1 gnomon claude --local --no-open --since=2026-11-01 --until=2026-11-30 --output-dir=out
```

The scored window (`stats.json`'s behavior, volume and tools, and the AQ computed from
them) comes out the same. It writes no `summary.json`, and every upload path refuses to
run while it is set, because the monthly block an upload restates would hold one month
instead of six. Only the value `1` turns it on.

## Changing the scoring contract

`SCORE_CONTRACT_ID` lives in `gnomon/scoring/versioning.py` (currently
`21:21:21`). Any change to scoring inputs, AQ, or GStack requires bumping all three
versions, adding a replay input-version boundary when persisted inputs cannot reproduce the
new measure, appending the computed calibration fingerprint (never rewriting history), and
updating the version strings in `docs/metrics/scoring-reference.md` and the metrics data.
([Scoring reference](https://xmartlabs.github.io/gnomon/metrics/scoring-reference/))
that `test_documentation_contract.py` checks. Scores are only comparable across
matching contract IDs. That's the point of the ID, so silent
recalibration isn't acceptable.

Before proposing a recalibration, load the `metrics-research` skill
(`skills/metrics-research/SKILL.md`). It checks whether a model or harness change,
rather than developer practice, moved a metric, and simulates each proposal on a real
corpus before anyone decides. Every contract bump also adds an entry to
`docs/metrics/whats-new.md`.

To see how a contract bump moves one person's score, load the `metrics-version-diff`
skill (`skills/metrics-version-diff/SKILL.md`). It scores the same local corpus with two
gnomon versions and explains each axis move as a documented measurement change, a suspect
measurement for `skills/miraudit`, or a practice gap.

## Code style

No linter or formatter is configured in this repo (no ruff/black/eslint/prettier
config exists). Match the surrounding style rather than assume one:

- 4-space indent, roughly 88-100 column wrap.
- Python 3.8 compatibility in package code: no `match` statements, no PEP 604
  `X | Y` annotations, no `tomllib` (the release workflow uses it, but only
  under 3.11 in CI, not in package code).
- Comments in this codebase explain *why* a rule exists, often citing the bug
  or decision that motivated it. Keep that habit rather than describing *what*
  the code does.

## Commit and PR conventions

- Conventional commits, e.g. `feat(dashboard): ...`, `fix(miraudit): ...`,
  `test(miraudit): ...`, `docs: ...`, `chore: ...`.
- PRs target `main`; CI must be green before merge.
- Describe what you tested. For scoring changes, say which contract ID they
  land under.
- For an AI review, add the `review:tribunal` label (see below).

### AI review (tribunal)

Adding the `review:tribunal` label to a PR runs `.github/workflows/tribunal.yml`,
which uses the
[tribunal action](https://github.com/xmartlabs/agent-skills/tree/main/actions/tribunal)
to review the diff and post the result as a comment review from
`github-actions[bot]`.

- The label is the only trigger. The action removes it when it ends, so adding
  it again starts a new review; a later review re-checks what the earlier one
  found and says which findings are fixed.
- A push while a review runs makes its post refuse (the head moved): add the
  label again after pushing. Adding the label during a run cancels it and
  starts a new one.
- GitHub does not run `pull_request` workflows on a PR with merge conflicts;
  resolve them first.
- It never blocks merge and is not a required check. A run that does not post
  leaves a "Tribunal pending" comment with the reason and a link to the run.
- Fork and bot PRs are skipped. The review's model calls run shell commands
  with the job token, so adding the label means trusting the PR's content.
- Every model call is billed to the account behind the
  `CLAUDE_CODE_OAUTH_TOKEN` secret; the review's footer shows the cost.
- `.claude/review-profile.json` lists `riskPaths` (scoring, upload, CI and
  release). A PR that touches them gets a "Needs a person" note under the
  verdict; it does not change what the reviewers find. The profile is read
  from the PR's base branch, so a PR cannot change the profile it is
  reviewed under.
- gnomon is public, so the action uploads no artifacts and keeps the report
  out of the job summary and the job log. The PR's comment review is the only
  place to read it.
- The action is pinned to an exact `tribunal-action-v1.x.y` tag, never to the
  moving `tribunal-action-v1`. From v1.7.0 on, each exact tag is published as
  an immutable GitHub Release: the tag cannot be moved or deleted, so the pin
  runs the same commit every time, as a SHA would. Dependabot opens a PR when a newer tag comes out.
  It runs with no cooldown: Dependabot does not read the version out of the
  prefixed tag it is replacing, so with its default 3-day cooldown it once
  skipped a fresh release and proposed an older one (#199 moved v1.7.0 back to
  v1.6.1). Let Dependabot do the bumps instead of editing the pin by hand.
  Before merging one, check that its title goes to a higher version than the
  current pin, that the new tag has a release marked immutable
  (`gh api repos/xmartlabs/agent-skills/releases/tags/<tag> --jq .immutable`
  prints `true`) and read its section in the action's
  [release notes](https://github.com/xmartlabs/agent-skills/blob/main/actions/tribunal/RELEASES.md).

## Releases (maintainers)

Bump the version in `pyproject.toml`, merge to `main`, then run the "Stable
release" `workflow_dispatch` workflow with the matching `X.Y.Z`. It tags
`vX.Y.Z`, creates the GitHub Release, and moves the `latest` tag. Then
`build-dist` builds that same commit with no credentials, and `publish-pypi`
uploads exactly those files to PyPI as
[`gnomon-cli`](https://pypi.org/project/gnomon-cli/), so `uvx gnomon-cli`
runs the release. `publish-pypi` is the only job that can get a PyPI
credential, and it runs no repository code. The package installs three
commands: `gnomon-cli` and `gnomon` (the same generic client) and
`xl-ai-insights`.

If a release fails, rerun it with "Re-run failed jobs". The tag and GitHub
Release steps accept what already exists at the same commit, and a rerun of
`publish-pypi` reuses the `build-dist` artifact, so it uploads the same bytes
and skips the files PyPI already has. Re-running all jobs rebuilds the
package, and the rebuilt sdist will not match one PyPI already has. PyPI
never accepts a version twice, so a bad upload needs a new version.

The upload uses PyPI trusted publishing, with no stored token. It needs this
one-time setup before the first release:

1. On PyPI, add a pending trusted publisher for the project `gnomon-cli`:
   owner `xmartlabs`, repository `gnomon`, workflow `release.yml`,
   environment `pypi`.
2. In the GitHub repository settings, create an environment named `pypi`.
   Restrict it to the `main` branch, and optionally require a reviewer
   before each upload.

The `gnomon` name on PyPI belongs to an unrelated project with no files,
archived since 2012; a PEP 541 request could transfer it later.
