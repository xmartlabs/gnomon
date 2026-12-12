"""The metrics-research field probe: what it counts, and that nothing but numbers leaves."""
import contextlib, importlib.util, io, json, os, shutil, tempfile, unittest
from unittest import mock

_PATH = os.path.join(os.path.dirname(__file__), "..", "skills", "metrics-research", "scripts", "field_probe.py")
_spec = importlib.util.spec_from_file_location("field_probe", _PATH)
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)

PR = "https://github.com/acme/shop/pull/7"


class _Transcripts:
    def __init__(self, root):
        self.dir = os.path.join(root, "projects", "-work-shop")
        os.makedirs(self.dir)
        self.n = 0

    def session(self, sid, branch, minute, calls):
        """calls: [(tool, input, result_text, is_error)], one event pair per call."""
        lines = [{"type": "user", "sessionId": sid, "cwd": "/work/shop", "gitBranch": branch,
                  "timestamp": f"2026-06-10T10:{minute:02d}:00.000Z",
                  "message": {"role": "user", "content": "go"}}]
        for i, (tool, inp, out, err) in enumerate(calls):
            self.n += 1
            tid = f"toolu_{self.n}"
            ts = f"2026-06-10T10:{minute:02d}:{i + 1:02d}.000Z"
            base = {"sessionId": sid, "cwd": "/work/shop", "gitBranch": branch, "timestamp": ts}
            lines.append({**base, "type": "assistant", "message": {
                "role": "assistant", "model": "claude-opus-4-8",
                "content": [{"type": "tool_use", "id": tid, "name": tool, "input": inp}]}})
            lines.append({**base, "type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": tid, "content": out, "is_error": err}]}})
        with open(os.path.join(self.dir, f"{sid}.jsonl"), "w") as fh:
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
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(probe.tempfile, "mkdtemp", return_value=cls.work):
            cls.result = probe.main(["--since=2026-06-01", "--until=2026-06-30",
                                     f"--claude-dir={cls.root}", f"--out={cls.out}"])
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

    def test_gnomon_is_left_as_it_was(self):
        self.assertIs(self.hooks[1], self.hooks[0])
        self.assertFalse(os.path.exists(self.work))

    def test_the_file_holds_no_names(self):
        with open(self.out) as fh:
            text = fh.read()
        self.assertEqual(json.loads(text), self.result)
        for name in ("acme", "shop", "cart", "feat", "s-opens", "work"):
            self.assertNotIn(name, text)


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
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            result = probe.main(["--since=2026-06-05", "--until=2026-06-12", f"--claude-dir={root}",
                                 f"--out={os.path.join(root, 'r.json')}"])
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
        with open(os.path.join(t.dir, "late.jsonl"), "w") as fh:
            fh.write(json.dumps({"type": "user", "sessionId": "late", "timestamp": "2026-07-02T10:00:00Z",
                                 "message": {"content": "go"}}) + "\n")
        self.info = probe.scan_transcripts("2026-06-01", "2026-06-30", self.root)

    def test_trunk_branches_are_not_linked(self):
        self.assertEqual(self.info["on-trunk"]["branches"], set())
        self.assertEqual(self.info["by-number"]["branches"], {("shop", "feat/x")})

    def test_a_review_by_number_names_the_repo(self):
        self.assertEqual([pr for pr, _ in self.info["by-number"]["reviewed"]], [("shop", "12")])

    def test_sessions_outside_the_window_are_left_out(self):
        self.assertNotIn("late", self.info)


def _info(first, created=(), reviewed=(), branches=()):
    return {"first": first, "created": set(created), "reviewed": list(reviewed),
            "branches": set(branches), "any_test": False, "real_test": False}


class ReviewLink(unittest.TestCase):
    rows = {"a": (True, False, False)}

    def test_a_review_before_the_session_started_does_not_count(self):
        info = {"a": _info("2026-06-10T10", created=[("shop", "7")]),
                "b": _info("2026-06-09T10", reviewed=[(("shop", "7"), "2026-06-09T11")])}
        self.assertEqual(probe.review_link(self.rows, info)["reviewed_later_one_hop"], 0)

    def test_a_review_in_the_same_session_does_not_count(self):
        info = {"a": _info("2026-06-10T10", created=[("shop", "7")],
                           reviewed=[(("shop", "7"), "2026-06-10T12")])}
        self.assertEqual(probe.review_link(self.rows, info)["reviewed_later_one_hop"], 0)

    def test_a_session_on_two_branches_does_not_lend_its_prs(self):
        x, y = ("shop", "feat/x"), ("shop", "feat/y")
        rows = {"a": (True, False, False), "b": (True, False, False)}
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


if __name__ == "__main__":
    unittest.main()
