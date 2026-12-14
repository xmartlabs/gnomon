import os
import pathlib
import subprocess
import tempfile
import textwrap
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW = pathlib.Path(os.environ.get(
    "RELEASE_WORKFLOW_UNDER_TEST",
    ROOT / ".github" / "workflows" / "release.yml",
))


def _workflow_run_block(workflow_text, step_name):
    lines = workflow_text.splitlines()
    step_index = next(
        index for index, line in enumerate(lines)
        if line.strip() == f"- name: {step_name}"
    )
    run_index = next(
        index for index in range(step_index + 1, len(lines))
        if lines[index].strip() == "run: |"
    )
    run_indent = len(lines[run_index]) - len(lines[run_index].lstrip())
    block = []
    for line in lines[run_index + 1:]:
        indent = len(line) - len(line.lstrip())
        if line.strip() and indent <= run_indent:
            break
        block.append(line)
    return textwrap.dedent("\n".join(block))


class TestReleaseWorkflowContract(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_is_manual_and_main_only(self):
        self.assertIn("workflow_dispatch:", self.text)
        self.assertIn("version:", self.text)
        self.assertIn("required: true", self.text)
        self.assertIn("github.ref == 'refs/heads/main'", self.text)

    def test_validates_version_and_runs_repository_ci(self):
        self.assertIn("pyproject.toml", self.text)
        self.assertIn("requested version", self.text.lower())
        self.assertIn("python3 -m py_compile paxel.py", self.text)
        self.assertIn("python3 -m unittest discover -s tests -v", self.text)

    def test_checkout_and_tagging_are_pinned_to_event_sha(self):
        self.assertIn("ref: ${{ github.sha }}", self.text)
        self.assertIn('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"', self.text)

    def test_creates_or_accepts_matching_immutable_version_tag(self):
        self.assertIn('git tag -a "$TAG"', self.text)
        self.assertIn('git push origin "refs/tags/$TAG"', self.text)
        self.assertIn('REMOTE_VERSION_SHA', self.text)
        self.assertIn('"$REMOTE_VERSION_SHA" != "$GITHUB_SHA"', self.text)
        self.assertIn("already exists at expected SHA", self.text)

    def test_release_retry_is_accepted_and_latest_moves_after_release_exists(self):
        version_push = self.text.index('git push origin "refs/tags/$TAG"')
        release_guard = self.text.index('gh release view "$TAG"')
        release_create = self.text.index('gh release create "$TAG"')
        release_verify = self.text.index('releases/tags/$TAG')
        latest_tag = self.text.index('git tag -fa latest')
        latest_push = self.text.index('git push origin "+refs/tags/latest"')

        self.assertLess(version_push, release_guard)
        self.assertLess(release_guard, release_create)
        self.assertLess(release_create, release_verify)
        self.assertLess(release_verify, latest_tag)
        self.assertLess(latest_tag, latest_push)
        self.assertIn("Release $TAG already exists at expected tag", self.text)
        self.assertNotIn('git push --atomic origin "refs/tags/$TAG" "+refs/tags/latest"', self.text)

    def test_latest_promotion_is_serialized_live_main_and_monotonic(self):
        self.assertIn("concurrency:", self.text)
        self.assertIn("group: stable-release", self.text)
        self.assertIn("cancel-in-progress: false", self.text)
        self.assertIn("queue: max", self.text)
        guard = _workflow_run_block(
            self.text, "Guard latest promotion against stale releases")
        self.assertIn('refs/heads/main', guard)
        self.assertIn('"$LIVE_MAIN_SHA" != "$GITHUB_SHA"', guard)
        self.assertIn("sort -V", guard)
        self.assertIn('"$VERSION" != "$HIGHEST_VERSION"', guard)

    def test_workflow_input_is_passed_through_env_not_shell_interpolation(self):
        self.assertIn("REQUESTED_VERSION: ${{ inputs.version }}", self.text)
        self.assertIn('REQUESTED="$REQUESTED_VERSION"', self.text)
        self.assertNotIn("REQUESTED='${{ inputs.version }}'", self.text)

        lines = self.text.splitlines()
        in_run = False
        run_indent = None
        run_lines = []
        for line in lines:
            indent = len(line) - len(line.lstrip())
            if line.strip() == "run: |":
                in_run = True
                run_indent = indent
                continue
            if in_run and line.strip() and indent <= run_indent:
                in_run = False
            if in_run:
                run_lines.append(line)
        self.assertNotIn("${{ inputs.version }}", "\n".join(run_lines))

    def test_creates_and_verifies_github_release_refs(self):
        self.assertIn('gh release create "$TAG"', self.text)
        self.assertIn('releases/tags/$TAG', self.text)
        self.assertIn('git/ref/tags/$TAG', self.text)
        self.assertIn('git/ref/tags/latest', self.text)
        self.assertIn('GITHUB_SHA', self.text)


def _job_block(workflow_text, job_name):
    """Return the text of one job under `jobs:`, up to the next job."""
    lines = workflow_text.splitlines()
    start = lines.index(f"  {job_name}:")
    block = [lines[start]]
    for line in lines[start + 1:]:
        if line.startswith("  ") and not line.startswith("    ") and line.strip():
            break
        block.append(line)
    return "\n".join(block)


class TestPublishToPyPI(unittest.TestCase):
    """Build without credentials, then upload those exact files with them."""

    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")
        self.release = _job_block(self.text, "release")
        self.build = _job_block(self.text, "build-dist")
        self.publish = _job_block(self.text, "publish-pypi")

    def test_builds_after_the_release_and_publishes_after_the_build(self):
        self.assertIn("needs: release", self.build)
        self.assertIn("needs: build-dist", self.publish)
        for job in (self.build, self.publish):
            self.assertIn("github.ref == 'refs/heads/main'", job)

    def test_only_the_publish_job_can_mint_an_oidc_token(self):
        # Trusted publishing needs id-token: write. Only the upload job holds
        # it; the release job runs the test suite and the build job runs the
        # build backend, and neither may hold a token PyPI would accept.
        self.assertIn("id-token: write", self.publish)
        self.assertIn("environment: pypi", self.publish)
        for job in (self.release, self.build):
            self.assertNotIn("id-token", job)
        top_level = self.text.split("\njobs:", 1)[0]
        self.assertNotIn("id-token", top_level)

    def test_the_token_job_runs_no_build_and_no_checkout(self):
        self.assertNotIn("uv build", self.publish)
        self.assertNotIn("actions/checkout", self.publish)
        self.assertIn("actions/download-artifact@", self.publish)

    def test_builds_the_dispatched_commit_and_checks_the_version(self):
        self.assertIn("ref: ${{ github.sha }}", self.build)
        build = _workflow_run_block(self.build, "Build the distribution")
        self.assertIn('SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)"', build)
        self.assertLess(build.index("SOURCE_DATE_EPOCH"), build.index("uv build"))
        self.assertIn("REQUESTED_VERSION: ${{ inputs.version }}", self.build)
        self.assertIn('dist/gnomon_cli-${REQUESTED_VERSION}-py3-none-any.whl', build)
        self.assertIn('dist/gnomon_cli-${REQUESTED_VERSION}.tar.gz', build)
        self.assertIn("actions/upload-artifact@", self.build)

    def test_publish_uses_trusted_publishing_and_skips_identical_files(self):
        # "Re-run failed jobs" reuses the build-dist artifact, so a rerun after
        # a partial upload sends the same bytes and check-url skips them.
        publish = _workflow_run_block(self.publish, "Publish to PyPI")
        self.assertIn("uv publish --trusted-publishing always", publish)
        self.assertIn("--check-url https://pypi.org/simple/", publish)
        self.assertNotIn("PYPI_TOKEN", self.text)
        self.assertNotIn("password", self.publish.lower())

    def test_actions_in_the_build_and_publish_jobs_are_pinned_to_commits(self):
        # A tag can be moved by whoever controls the action's repository;
        # these jobs produce or upload what PyPI serves, so pin commit SHAs.
        refs = [line.split("@", 1)[1].split()[0]
                for job in (self.build, self.publish)
                for line in job.splitlines() if "uses:" in line]
        self.assertGreaterEqual(len(refs), 4)
        for ref in refs:
            self.assertRegex(ref, r"^[0-9a-f]{40}$")


class TestReleaseWorkflowFinalVerification(unittest.TestCase):
    def setUp(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.script = _workflow_run_block(text, "Verify release API and tag SHAs")

    def _run_verification(self, *, local_version_tag="lightweight",
                          version_ref_type=None, version_ref_sha=None,
                          latest_ref_sha=None):
        with tempfile.TemporaryDirectory() as temp_dir:
            repo = pathlib.Path(temp_dir) / "repo"
            fake_bin = pathlib.Path(temp_dir) / "bin"
            repo.mkdir()
            fake_bin.mkdir()

            def git(*args, capture=False):
                command = ["git", *args]
                if capture:
                    return subprocess.check_output(
                        command, cwd=repo, text=True).strip()
                subprocess.run(command, cwd=repo, check=True,
                               stdout=subprocess.DEVNULL)
                return None

            git("init", "-q", "-b", "main")
            git("config", "user.name", "Release Test")
            git("config", "user.email", "release-test@example.com")
            (repo / "artifact.txt").write_text("release\n", encoding="utf-8")
            git("add", "artifact.txt")
            git("commit", "-qm", "release fixture")
            commit_sha = git("rev-parse", "HEAD", capture=True)
            if local_version_tag == "annotated":
                git("tag", "-a", "v1.2.3", "-m", "Release v1.2.3")
            else:
                git("tag", "v1.2.3")
            git("tag", "-a", "latest", "-m", "Latest stable release")

            version_ref_type = version_ref_type or (
                "tag" if local_version_tag == "annotated" else "commit")
            if version_ref_sha is None:
                version_ref_sha = (git("rev-parse", "v1.2.3^{tag}", capture=True)
                                   if version_ref_type == "tag" else commit_sha)
            if latest_ref_sha is None:
                latest_ref_sha = git("rev-parse", "latest^{tag}", capture=True)

            fake_gh = fake_bin / "gh"
            fake_gh.write_text(textwrap.dedent("""\
                #!/usr/bin/env bash
                set -euo pipefail
                case "$*" in
                  *"releases/tags/$TAG"*)
                    printf '%s\n' "$TAG"
                    ;;
                  *"git/ref/tags/$TAG"*)
                    if [[ "$*" == *"@tsv"* ]]; then
                      printf '%s\t%s\n' "$FAKE_VERSION_REF_TYPE" "$FAKE_VERSION_REF_SHA"
                    else
                      printf '%s\n' "$FAKE_VERSION_REF_SHA"
                    fi
                    ;;
                  *"git/ref/tags/latest"*)
                    printf '%s\n' "$FAKE_LATEST_REF_SHA"
                    ;;
                  *)
                    echo "Unexpected fake gh request: $*" >&2
                    exit 2
                    ;;
                esac
                """), encoding="utf-8")
            fake_gh.chmod(0o755)

            env = dict(os.environ)
            env.update({
                "PATH": f"{fake_bin}{os.pathsep}{env['PATH']}",
                "GITHUB_REPOSITORY": "example/gnomon",
                "GITHUB_SHA": commit_sha,
                "TAG": "v1.2.3",
                "FAKE_VERSION_REF_TYPE": version_ref_type,
                "FAKE_VERSION_REF_SHA": version_ref_sha,
                "FAKE_LATEST_REF_SHA": latest_ref_sha,
            })
            return subprocess.run(
                ["bash", "-c", self.script], cwd=repo, env=env,
                text=True, capture_output=True,
            )

    def test_matching_lightweight_version_tag_passes(self):
        result = self._run_verification(local_version_tag="lightweight")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_matching_annotated_version_tag_passes(self):
        result = self._run_verification(local_version_tag="annotated")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unexpected_version_ref_type_fails(self):
        result = self._run_verification(version_ref_type="tree")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unexpected version ref type", result.stderr)

    def test_version_ref_sha_mismatch_fails(self):
        result = self._run_verification(version_ref_sha="deadbeef")

        self.assertNotEqual(result.returncode, 0)

    def test_latest_ref_sha_mismatch_fails(self):
        result = self._run_verification(latest_ref_sha="deadbeef")

        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
