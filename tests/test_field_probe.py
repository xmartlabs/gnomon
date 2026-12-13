"""The metrics-research field probe: what it counts, and that nothing but numbers leaves."""
import contextlib, importlib.util, io, json, os, shutil, tempfile, unittest
from unittest import mock

_PATH = os.path.join(os.path.dirname(__file__), "..", "skills", "metrics-research", "scripts", "field_probe.py")
_spec = importlib.util.spec_from_file_location("field_probe", _PATH)
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)

PR = "https://github.com/acme/shop/pull/7"


def _probe(root, since="2026-06-01", until="2026-06-30", out=None):
    """Runs the probe; its SystemExit would end the whole test run, so it becomes a failure."""
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return probe.main([f"--since={since}", f"--until={until}", f"--claude-dir={root}",
                               f"--out={out or os.path.join(root, 'r.json')}"])
    except SystemExit as e:
        raise AssertionError(f"probe exited: {e}") from None


class _Transcripts:
    def __init__(self, root):
        self.dir = os.path.join(root, "projects", "-work-shop")
        os.makedirs(self.dir)
        self.n = 0

    def session(self, sid, branch, minute, calls, agent=None):
        """calls: [(tool, input, result_text, is_error)], one event pair per call. With `agent`,
        the calls go to a subagent transcript of session `sid`, where Claude Code keeps them."""
        extra = {"isSidechain": True, "agentId": agent} if agent else {}
        lines = [{"type": "user", "sessionId": sid, "cwd": "/work/shop", "gitBranch": branch,
                  "timestamp": f"2026-06-10T10:{minute:02d}:00.000Z",
                  "message": {"role": "user", "content": "go"}, **extra}]
        for i, (tool, inp, out, err) in enumerate(calls):
            self.n += 1
            tid = f"toolu_{self.n}"
            ts = f"2026-06-10T10:{minute:02d}:{i + 1:02d}.000Z"
            base = {"sessionId": sid, "cwd": "/work/shop", "gitBranch": branch, "timestamp": ts, **extra}
            lines.append({**base, "type": "assistant", "message": {
                "role": "assistant", "model": "claude-opus-4-8",
                "content": [{"type": "tool_use", "id": tid, "name": tool, "input": inp}]}})
            lines.append({**base, "type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": tid, "content": out, "is_error": err}]}})
        path = os.path.join(self.dir, f"{sid}.jsonl")
        if agent:
            os.makedirs(os.path.join(self.dir, sid, "subagents"), exist_ok=True)
            path = os.path.join(self.dir, sid, "subagents", f"agent-{agent}.jsonl")
        with open(path, "w") as fh:
            fh.write("\n".join(json.dumps(x) for x in lines) + "\n")


def _writes(*names):
    return [("Write", {"file_path": f"/work/shop/src/{n}", "content": "x = 1\n" * 30}, "ok", False)
            for n in names]


def _corpus(root):
    t = _Transcripts(root)
    # Opens PR 7; its only "test" is a commit message that names pytest.
    t.session("s-opens", "feat/cart", 0, _writes("cart.py", "price.py") + [
        ("Bash", {"command": 'git commit -am "make pytest happy"'}, "1 file changed", False),
        ("Bash", {"command": "gh pr create --fill"}, PR + "\n", False)])
    # Same branch, works on the change, opens nothing itself.
    t.session("s-same-branch", "feat/cart", 5, _writes("cart.py", "tax.py"))
    # Reviews PR 7 later; not a change session.
    t.session("s-reviews", "feat/cart", 20, [("Bash", {"command": f"gh pr review {PR} --approve"}, "ok", False)])
    # Runs a real test runner and opens no PR.
    t.session("s-tests", "feat/search", 30, _writes("search.py", "index.py") + [
        ("Bash", {"command": "pytest -q"}, "3 passed", False)])


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gnomon.cli.accumulator as acc
        cls.root = tempfile.mkdtemp(prefix="probe-test-")
        cls.addClassCleanup(shutil.rmtree, cls.root, ignore_errors=True)
        _corpus(cls.root)
        cls.out = os.path.join(cls.root, "result.json")
        cls.work = os.path.join(cls.root, "gnomon-out")
        os.makedirs(cls.work)
        cls.hooks = [acc.Accumulator.__dict__["to_corpus_stats"]]
        with mock.patch.object(probe.tempfile, "mkdtemp", return_value=cls.work), \
                mock.patch.object(probe, "credited_tests", wraps=probe.credited_tests) as cls.credited:
            cls.result = _probe(cls.root, out=cls.out)
        cls.hooks.append(acc.Accumulator.__dict__["to_corpus_stats"])

    def test_gnomon_scored_the_change_sessions(self):
        self.assertEqual(self.result["sessions_scored"], 4)
        self.assertEqual(self.result["claude_sessions_scanned"], 4)
        self.assertEqual(self.result["test_detection"]["test_covered_change_sessions"], 2)
        self.assertEqual(self.result["review_link"]["unreviewed_change_sessions"], 3)

    def test_a_commit_message_is_a_suspect_test_and_pytest_is_not(self):
        self.assertEqual(self.result["test_detection"]["only_suspect_matches"], 1)
        self.assertEqual(self.result["test_detection"]["covered_without_bash_test"], 0)

    def test_a_later_review_links_by_pr_and_by_branch(self):
        link = self.result["review_link"]
        self.assertEqual(link["reviewed_later_one_hop"], 1)
        self.assertEqual(link["reviewed_later_two_hop"], 2)
        self.assertEqual(link["no_pr_found"], 1)

    def test_credit_is_traced_only_for_the_window_not_the_trend_months(self):
        self.assertEqual(self.credited.call_count, 2)

    def test_gnomon_is_left_as_it_was(self):
        self.assertIs(self.hooks[1], self.hooks[0])
        self.assertFalse(os.path.exists(self.work))

    def test_the_file_holds_no_names(self):
        with open(self.out) as fh:
            text = fh.read()
        self.assertEqual(json.loads(text), self.result)
        for name in ("acme", "shop", "cart", "feat", "s-opens", "work"):
            self.assertNotIn(name, text)




class WhichCallEarnedTheCredit(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="probe-credit-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.t = _Transcripts(self.root)

    def test_a_runner_before_the_change_does_not_clear_a_commit_message_credit(self):
        self.t.session("s", "feat/a", 0, [("Bash", {"command": "pytest -q"}, "3 passed", False)]
                       + _writes("a.py", "b.py")
                       + [("Bash", {"command": 'git commit -am "make pytest happy"'}, "ok", False)])
        result = _probe(self.root)["test_detection"]
        self.assertEqual((result["test_covered_change_sessions"], result["only_suspect_matches"]), (1, 1))

    def test_work_done_in_a_subagent_counts_for_its_session(self):
        self.t.session("s", "feat/a", 0, _writes("a.py", "b.py"))
        self.t.session("s", "feat/a", 1, [("Bash", {"command": "pytest -q"}, "3 passed", False),
                                          ("Bash", {"command": "gh pr create --fill"}, PR, False)],
                       agent="a1")
        self.t.session("r", "feat/a", 9, [("Bash", {"command": f"gh pr review {PR}"}, "ok", False)])
        result = _probe(self.root)
        self.assertEqual(result["test_detection"]["test_covered_change_sessions"], 1)
        self.assertEqual(result["test_detection"]["covered_without_bash_test"], 0)
        self.assertEqual(result["review_link"]["reviewed_later_one_hop"], 1)


class Window(unittest.TestCase):
    def test_only_sessions_inside_a_partial_month_are_scored(self):
        root = tempfile.mkdtemp(prefix="probe-window-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        t = _Transcripts(root)
        t.session("inside", "feat/a", 0, _writes("a.py", "b.py"))
        t.session("outside", "feat/b", 1, _writes("c.py", "d.py"))
        path = os.path.join(t.dir, "outside.jsonl")
        with open(path) as fh:
            text = fh.read().replace("2026-06-10", "2026-06-20")
        with open(path, "w") as fh:
            fh.write(text)
        result = _probe(root, since="2026-06-05", until="2026-06-12")
        self.assertEqual(result["sessions_scored"], 1)
        self.assertEqual(result["review_link"]["unreviewed_change_sessions"], 1)


class Scan(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="probe-scan-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        t = _Transcripts(self.root)
        t.session("on-trunk", "main", 0, [])
        t.session("by-number", "feat/x", 1, [
            ("Bash", {"command": "gh pr review 12 --repo acme/shop --comment -b ok"}, "ok", False)])
        t.session("repo-first", "feat/x", 3, [
            ("Bash", {"command": "gh pr review --repo acme/shop2 31 --approve"}, "ok", False)])
        t.session("by-url", "feat/x", 2, [
            ("Bash", {"command": 'gh pr review https://github.com/acme2/shop/pull/7 --approve -b "2 nits"'}, "ok", False)])
        with open(os.path.join(t.dir, "late.jsonl"), "w") as fh:
            fh.write(json.dumps({"type": "user", "sessionId": "late", "timestamp": "2026-07-02T10:00:00Z",
                                 "message": {"content": [{"type": "tool_use", "id": "t-late", "name": "Bash",
                                                          "input": {"command": f"gh pr review {PR}"}}]}}) + "\n")
        with open(os.path.join(t.dir, "early.jsonl"), "w") as fh:
            fh.write(json.dumps({"type": "user", "sessionId": "early", "timestamp": "2026-05-20T10:00:00Z",
                                 "message": {"content": [{"type": "tool_use", "id": "t-early", "name": "Bash",
                                                          "input": {"command": f"gh pr review {PR}"}}]}}) + "\n")
        with open(os.path.join(t.dir, "odd.jsonl"), "w") as fh:
            fh.write("null\n3\n\"text\"\n" + json.dumps({"sessionId": "odd", "timestamp": "2026-06-10T10:00:00Z",
                                                          "message": "plain text"}) + "\n")
        self.info, self.late = probe.scan_transcripts("2026-06-01", "2026-06-30", self.root)

    def test_a_session_ends_at_its_latest_event(self):
        from datetime import datetime, timezone
        self.assertEqual(self.info["by-number"]["last"], datetime(2026, 6, 10, 10, 1, 1, tzinfo=timezone.utc))

    def test_trunk_branches_are_not_linked(self):
        self.assertEqual(self.info["on-trunk"]["branches"], set())
        self.assertEqual(self.info["by-number"]["branches"], {("shop", "feat/x")})

    def test_a_review_by_number_names_the_repo(self):
        self.assertEqual([pr for pr, _ in self.info["by-number"]["reviewed"]], [("shop", "12")])

    def test_digits_in_the_repo_name_are_not_the_pr_number(self):
        self.assertEqual([pr for pr, _ in self.info["repo-first"]["reviewed"]], [("shop2", "31")])

    def test_digits_in_a_pr_url_are_not_read_as_another_pr(self):
        self.assertEqual([pr for pr, _ in self.info["by-url"]["reviewed"]], [("shop", "7")])

    def test_sessions_outside_the_window_are_left_out(self):
        self.assertNotIn("late", self.info)
        self.assertNotIn("early", self.info)

    def test_a_review_after_the_window_is_kept_apart(self):
        self.assertEqual([(pr, who) for pr, who, _ in self.late], [(("shop", "7"), "late")])

    def test_lines_of_another_shape_are_skipped(self):
        self.assertIn("odd", self.info)

    def test_a_pr_created_just_before_the_window_ends_is_kept(self):
        from datetime import timedelta, timezone
        from gnomon.sources.discovery import parse_window
        _lo, hi = parse_window(["--since=2026-06-01", "--until=2026-06-30"])
        root = tempfile.mkdtemp(prefix="probe-edge-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        d = os.path.join(root, "projects", "p")
        os.makedirs(d)

        def at(delta):
            return (hi + delta).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        lines = [{"sessionId": "s", "timestamp": at(timedelta(minutes=-1)), "message": {"content": [
                     {"type": "tool_use", "id": "c1", "name": "Bash", "input": {"command": "gh pr create --fill"}}]}},
                 {"sessionId": "s", "timestamp": at(timedelta(minutes=1)), "message": {"content": [
                     {"type": "tool_result", "tool_use_id": "c1", "content": PR}]}}]
        with open(os.path.join(d, "s.jsonl"), "w") as fh:
            fh.write("\n".join(json.dumps(x) for x in lines) + "\n")
        info, _late = probe.scan_transcripts("2026-06-01", "2026-06-30", root)
        self.assertEqual(list(info["s"]["created"]), [("shop", "7")])

    def test_the_window_ends_at_local_midnight_as_in_gnomon(self):
        from datetime import timedelta, timezone
        from gnomon.sources.discovery import parse_window
        _lo, hi = parse_window(["--since=2026-06-01", "--until=2026-06-30"])
        t = _Transcripts(tempfile.mkdtemp(prefix="probe-edge-"))
        self.addCleanup(shutil.rmtree, os.path.dirname(os.path.dirname(t.dir)), ignore_errors=True)
        for sid, when in (("last-minute", hi - timedelta(minutes=1)), ("next-day", hi)):
            stamp = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            with open(os.path.join(t.dir, f"{sid}.jsonl"), "w") as fh:
                fh.write(json.dumps({"type": "user", "sessionId": sid, "timestamp": stamp,
                                     "message": {"content": "go"}}) + "\n")
        info, _late = probe.scan_transcripts("2026-06-01", "2026-06-30", os.path.dirname(os.path.dirname(t.dir)))
        self.assertIn("last-minute", info)
        self.assertNotIn("next-day", info)


class TestDetection(unittest.TestCase):
    def test_a_line_that_cannot_be_split_is_undetermined_not_suspect(self):
        import gnomon.cli.accumulator as acc
        from gnomon.taxonomy import bash_runs_tests
        self.assertIsNone(probe.runs_a_test(acc, bash_runs_tests, "pytest tests/ && cat > notes <<'EOF'\ndon't\nEOF"))
        rows = {"a": (True, False, True, {"t1"}), "b": (True, False, True, {"t2"})}
        info = {"a": {**_info("x"), "test_calls": {"t1"}, "unknown_calls": {"t1"}},
                "b": {**_info("x"), "test_calls": {"t2"}}}
        result = probe.test_detection(rows, info)
        self.assertEqual((result["only_suspect_matches"], result["undetermined_matches"]), (1, 1))


class RepoName(unittest.TestCase):
    def test_the_origin_remote_names_the_repo_from_any_directory_inside_it(self):
        import subprocess
        root = tempfile.mkdtemp(prefix="probe-repo-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        checkout = os.path.join(root, "shop-wt-155")
        os.makedirs(os.path.join(checkout, "web"))
        subprocess.run(["git", "init", "-q", checkout], check=True)
        subprocess.run(["git", "-C", checkout, "remote", "add", "origin", "https://github.com/acme/shop.git"], check=True)
        cache = {}
        self.assertEqual(probe.repo_name(os.path.join(checkout, "web"), cache), "shop")
        self.assertEqual(probe.repo_name(checkout, cache), "shop")

    def test_without_a_remote_the_directory_name_is_used(self):
        self.assertEqual(probe.repo_name("/gone/shop/.claude/worktrees/wt1", {}), "shop")
        self.assertEqual(probe.repo_name("", {}), "")


class RunsATest(unittest.TestCase):
    def check(self, cmd):
        import gnomon.cli.accumulator as acc
        from gnomon.taxonomy import bash_runs_tests
        self.assertTrue(bash_runs_tests(cmd), cmd)
        return probe.runs_a_test(acc, bash_runs_tests, cmd)

    def test_test_runs_in_any_form(self):
        for cmd in ("pytest -q", "npm test", "FOO=1 pytest -q", "./manage.py test", "sudo pytest",
                    "docker compose run web pytest", "cd api && go test ./...", 'bash -c "cd app && pytest -q"',
                    'docker compose run app sh -c "cd /app && pytest tests"',
                    'python3 - <<< "x" && pytest tests'):
            self.assertTrue(self.check(cmd), cmd)

    def test_a_test_name_inside_text_is_not_a_run(self):
        for cmd in ('git commit -am "make pytest happy"', "grep -rn pytest .", 'echo "run pytest later"',
                    "cat <<EOF\npytest\nEOF", "cat <<'EOF' > notes.md\nnpm test\nEOF",
                    './release.sh "after pytest passes"', "cat << EOF > run.md\npytest -q\nEOF",
                    'bash -c "echo run pytest later"'):
            self.assertFalse(self.check(cmd), cmd)


def _info(last, created=(), reviewed=(), branches=()):
    """A session whose last event is at `last`."""
    return {"created": set(created), "reviewed": list(reviewed), "last": last,
            "branches": set(branches), "test_calls": set(), "runner_calls": set(), "unknown_calls": set()}


class ReviewLink(unittest.TestCase):
    rows = {"a": (True, False, False, set())}

    def test_a_review_before_the_session_ended_does_not_count(self):
        info = {"a": _info("2026-06-10T10", created=[("shop", "7")]),
                "b": _info("2026-06-09T10", reviewed=[(("shop", "7"), "2026-06-09T11")])}
        self.assertEqual(probe.review_link(self.rows, info)["reviewed_later_one_hop"], 0)

    def test_a_review_while_the_session_still_works_does_not_count(self):
        info = {"a": _info("2026-06-10T18", created=[("shop", "7")]),
                "b": _info("2026-06-10T12", reviewed=[(("shop", "7"), "2026-06-10T12")])}
        self.assertEqual(probe.review_link(self.rows, info)["reviewed_later_one_hop"], 0)
        info["b"]["reviewed"] = [(("shop", "7"), "2026-06-10T19")]
        self.assertEqual(probe.review_link(self.rows, info)["reviewed_later_one_hop"], 1)

    def test_an_old_pr_on_a_reused_branch_does_not_count(self):
        x = ("shop", "feat/x")
        info = {"a": _info("2026-06-10T10", branches=[x]),
                "o": _info("2026-06-01T10", created=[("shop", "7")], branches=[x]),
                "r": _info("2026-06-02T10", reviewed=[(("shop", "7"), "2026-06-02T10")])}
        self.assertEqual(probe.review_link(self.rows, info)["reviewed_later_two_hop"], 0)

    def test_a_review_in_the_same_session_does_not_count(self):
        info = {"a": _info("2026-06-10T10", created=[("shop", "7")],
                           reviewed=[(("shop", "7"), "2026-06-10T12")])}
        self.assertEqual(probe.review_link(self.rows, info)["reviewed_later_one_hop"], 0)

    def test_a_review_after_the_window_still_links(self):
        info = {"a": _info("2026-06-30T10", created=[("shop", "7")])}
        late = [(("shop", "7"), "r", "2026-07-02T10")]
        self.assertEqual(probe.review_link(self.rows, info)["reviewed_later_one_hop"], 0)
        self.assertEqual(probe.review_link(self.rows, info, late)["reviewed_later_one_hop"], 1)

    def test_a_session_on_two_branches_does_not_lend_its_prs(self):
        x, y = ("shop", "feat/x"), ("shop", "feat/y")
        rows = {"a": (True, False, False, set()), "b": (True, False, False, set())}
        info = {"a": _info("2026-06-10T10", branches=[x]), "b": _info("2026-06-10T10", branches=[y]),
                "o": _info("2026-06-10T09", created=[("shop", "7")], branches=[x, y]),
                "r": _info("2026-06-11T10", reviewed=[(("shop", "7"), "2026-06-11T10")])}
        self.assertEqual(probe.review_link(rows, info)["reviewed_later_two_hop"], 0)
        info["o"]["branches"] = {x}
        self.assertEqual(probe.review_link(rows, info)["reviewed_later_two_hop"], 1)


class Privacy(unittest.TestCase):
    def test_text_is_refused(self):
        for bad in ({"x": "feat/cart"}, {"Repo": 1}, {"a": [{"b": "shop"}]}):
            with self.assertRaises(SystemExit):
                probe.assert_private(bad)

    def test_counts_dates_and_the_contract_pass(self):
        probe.assert_private({"since": "2026-06-01", "contract": "21:21:21", "n": 3, "x": [1.5, None, True]})


class Arguments(unittest.TestCase):
    def _main(self, *argv):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            probe.main(list(argv))
        return cm.exception.code

    def test_a_missing_transcript_dir_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self._main("--since=2026-06-01", "--until=2026-06-30", f"--claude-dir={d}"), 2)

    def test_a_malformed_date_is_an_error(self):
        self.assertEqual(self._main("--since=June", "--until=2026-06-30"), 2)

    def test_a_date_that_does_not_exist_is_an_error_before_any_work(self):
        with mock.patch.object(probe, "session_rows") as rows:
            self.assertEqual(self._main("--since=2026-11-01", "--until=2026-11-31"), 2)
            self.assertEqual(self._main("--since=2026-07-01", "--until=2026-06-30"), 2)
            self.assertEqual(self._main("--since=2026-6-1", "--until=2026-06-30"), 2)
        rows.assert_not_called()


if __name__ == "__main__":
    unittest.main()
