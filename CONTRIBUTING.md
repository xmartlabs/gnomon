# Contributing to gnomon

Thanks for considering a contribution. This repo hosts both the CLI (Python,
stdlib-only) and the self-hosted team dashboard (Next.js) — see the root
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
  claim, not an accident — a PR that adds one needs an explicit justification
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
reads three pages of the [docs site](https://xmartlabs.github.io/gnomon/) at
runtime, `docs/get-started/usage.md`, `docs/project/privacy.md`, and
`docs/metrics/scoring-reference.md`, and asserts exact substrings are present
(and a few are absent). Docs and code ship together here — editing docs prose
can break CI just like editing code can. If you touch the scoring contract or its documentation,
run this test explicitly before opening a PR:

```bash
python3 -m unittest tests.test_documentation_contract -v
```

## Changing the scoring contract

`SCORE_CONTRACT_ID` lives in `gnomon/scoring/versioning.py` (currently
`19:19:19`). Any change to scoring inputs, AQ, or GStack requires bumping it
**and** updating the version strings in `docs/metrics/scoring-reference.md`
([Scoring reference](https://xmartlabs.github.io/gnomon/metrics/scoring-reference/))
that `test_documentation_contract.py` checks. Scores are only comparable across
matching contract IDs — that's the entire point of the ID, so silent
recalibration isn't acceptable.

## Code style

No linter or formatter is configured in this repo (no ruff/black/eslint/prettier
config exists) — match the surrounding style rather than assume one:

- 4-space indent, roughly 88-100 column wrap.
- Python 3.8 compatibility in package code: no `match` statements, no PEP 604
  `X | Y` annotations, no `tomllib` (the release workflow uses it, but only
  under 3.11 in CI, not in package code).
- Comments in this codebase explain *why* a rule exists, often citing the bug
  or decision that motivated it — keep that habit rather than describing *what*
  the code does.

## Commit and PR conventions

- Conventional commits, e.g. `feat(dashboard): ...`, `fix(miraudit): ...`,
  `test(miraudit): ...`, `docs: ...`, `chore: ...`.
- PRs target `main`; CI must be green before merge.
- Describe what you tested. For scoring changes, say which contract ID they
  land under.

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
