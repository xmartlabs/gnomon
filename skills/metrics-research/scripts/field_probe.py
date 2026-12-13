"""Two scoring questions only a person's own transcripts can answer, measured on their machine.

The uploaded summary.json carries per-session counts, not the sessions behind them, so two
things cannot be checked from the dashboard:

  1. test_detection: how many test-covered change sessions have no Bash command whose head is a
     test runner. Their "ran a test" credit comes from a match elsewhere in the command line, such
     as a commit message, a heredoc or a grep that names pytest.
  2. review_link: how many unreviewed change sessions had their pull request reviewed later, in
     another session. Today the review credit is per session, so a PR opened in one session and
     reviewed in the next counts as unreviewed.

It runs gnomon's own pipeline over the person's Claude Code transcripts for the window, then
reads the same transcripts again for the pull requests each session opened and reviewed. The
result is a flat JSON of counts under fixed keys: no paths, session ids, repo or branch names.
A check refuses to write the file if any text got in. Run it from a gnomon checkout:

    python3 skills/metrics-research/scripts/field_probe.py --since=2026-11-01 --until=2026-11-30
"""
import argparse, collections, glob, json, os, re, shutil, subprocess, sys, tempfile
from datetime import datetime

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

# Commands that print or search text. A test name in their arguments is not a test run.
TEXT_HEADS = {"git", "gh", "grep", "rg", "ag", "ack", "echo", "printf", "cat", "sed", "awk", "head",
              "tail", "less", "more", "ls", "find", "jq", "tee", "wc", "sort"}
# Commands that run a quoted argument as a command line: `bash -c "pytest -q"`, `ssh host "make test"`.
EXEC_HEADS = {"bash", "sh", "zsh", "dash", "ssh", "docker", "podman", "kubectl", "eval", "nix-shell"}
TRUNK = {"main", "master", "development", "develop", "staging", "uat", "production", "HEAD", ""}
PR_URL = re.compile(r"github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")
REVIEW_NUMBER = re.compile(
    r"(?:review-pr|tribunal-engine\s+run|gh\s+pr\s+review)[^\n]{0,60}?(?<![\w./-])(\d{1,5})\b")
REVIEW_REPO = re.compile(r"--repo[= ]+([\w.-]+/[\w.-]+)")


def claude_root(override=None):
    return override or os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude"))


def credited_tests(acc, facts, errors):
    """tool_use_ids of the test calls that alone earn the session gnomon's test credit."""
    tests = [f for f in facts if f.get("runs_tests")]
    others = [f for f in facts if not f.get("runs_tests")]
    return {t.get("tool_use_id") for t in tests
            if acc.derive_session_ordered_facts(others + [t], errors).get("ran_test")}


def session_rows(since, until, root, out):
    """{session_id: (eligible, reviewed, ran_test, credited test ids)}, as gnomon derives them."""
    import gnomon.cli.accumulator as acc
    from gnomon.cli.gnomon_cli import main
    captured = {}
    orig = acc.Accumulator.to_corpus_stats

    def wrapped(self, *a, **k):
        res = orig(self, *a, **k)
        if "rows" in captured:  # local.main scores the window first, then each trend month
            return res
        rows = {}
        for (_src, sid), facts in self.session_ordered_tools.items():
            d = acc.derive_session_ordered_facts(facts, self._tool_result_is_error)
            ran = bool(d.get("ran_test"))
            credited = credited_tests(acc, facts, self._tool_result_is_error) if ran else set()
            rows[sid] = (bool(d["eligible"]), bool(d.get("reviewed")), ran, credited)
        captured["rows"] = rows
        return res

    acc.Accumulator.to_corpus_stats = wrapped
    os.environ["BROWSER"] = "true"
    argv = ["claude", "--local", f"--since={since}", f"--until={until}", "--no-open", "--quiet",
            "--include-low-volume", f"--claude-dir={root}", f"--output-dir={out}"]
    try:
        main(argv)
    except SystemExit as e:
        if e.code not in (0, None):
            raise
    finally:
        acc.Accumulator.to_corpus_stats = orig
    if "rows" not in captured:
        raise SystemExit("gnomon finished without scoring any session in this window")
    return captured["rows"]


def runs_a_test(acc, bash_runs_tests, cmd):
    """A test runs when some command matches gnomon's test pattern on its own words: not inside a
    quoted argument, not as the argument of a text command, not in a heredoc body. None when the
    line cannot be split into commands (gnomon's tokenizer gives up on unbalanced quotes)."""
    segments = list(acc._shell_commands(cmd))
    if not segments:
        return None
    delim = None
    for seg in segments:
        if delim is not None:
            if [x.strip() for x in seg] == [delim]:
                delim = None
            continue
        toks = list(acc._strip_launch_prefix(seg))
        at = next((i for i, x in enumerate(seg) if x.startswith("<<") and not x.startswith("<<<")), None)
        if at is not None:
            word = seg[at].lstrip("<-") or (seg[at + 1] if at + 1 < len(seg) else "")
            delim = word.strip("'\"") or None
        head = os.path.basename(toks[0]) if toks else ""
        if (toks and head not in TEXT_HEADS
                and bash_runs_tests(" ".join(x for x in toks if not any(c.isspace() for c in x)))):
            return True
        if ({head, os.path.basename(seg[0]) if seg else ""} & EXEC_HEADS
                and any(runs_a_test(acc, bash_runs_tests, x) for x in seg if any(c.isspace() for c in x))):
            return True
    return False


def text_of(c):
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(text_of(x.get("text", "") if isinstance(x, dict) else x) for x in c)
    return ""


def repo_name(cwd, cache):
    """The GitHub repo name of a working directory, from its origin remote; the directory name
    when there is none. Worktree and subdirectory paths resolve to the same repo."""
    if cwd not in cache:
        name = os.path.basename(cwd.split("/.claude/worktrees/")[0].rstrip("/"))
        url = ""
        if cwd and os.path.isdir(cwd):
            try:
                url = subprocess.run(["git", "-C", cwd, "remote", "get-url", "origin"], capture_output=True,
                                     text=True, timeout=10).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                pass
        m = re.search(r"[:/]([\w.-]+?)(?:\.git)?/?$", url)
        cache[cwd] = m.group(1) if m else name
    return cache[cwd]


def scan_transcripts(since, until, root):
    """Per session, subagent transcripts included: test calls whose head is a runner, PRs
    created, PRs reviewed (with time), branches. The window is gnomon's: local midnights.
    Reviews after the window are returned apart: a PR opened in the window may be reviewed later."""
    import gnomon.cli.accumulator as acc
    from gnomon.sources.discovery import parse_window
    from gnomon.taxonomy import bash_runs_tests
    lo, hi = parse_window([f"--since={since}", f"--until={until}"])
    info = collections.defaultdict(lambda: {"test_calls": set(), "runner_calls": set(), "unknown_calls": set(),
                                            "created": set(), "reviewed": [], "branches": set(),
                                            "last": None, "pending": set()})
    late, repos = [], {}
    for f in glob.glob(os.path.join(root, "projects", "**", "*.jsonl"), recursive=True):
        try:
            fh = open(f, errors="ignore")
        except OSError:
            continue
        with fh:
            for line in fh:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                ts = str(ev.get("timestamp", ""))
                sid = ev.get("sessionId")
                try:
                    when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except ValueError:
                    continue
                if not sid or when.tzinfo is None or when < lo:
                    continue
                after = when >= hi
                s = {"reviewed": late, "pending": info[sid]["pending"] if sid in info else set(),
                     "created": info[sid]["created"] if sid in info else set()} if after else info[sid]
                if not after and (not s["last"] or when > s["last"]):
                    s["last"] = when
                repo = repo_name(str(ev.get("cwd") or ""), repos)
                branch = ev.get("gitBranch") or ""
                if not after and branch not in TRUNK:
                    s["branches"].add((repo, branch))
                message = ev.get("message")
                content = message.get("content") if isinstance(message, dict) else None
                for b in content if isinstance(content, list) else []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                        cmd = str(inp.get("command", ""))
                        if after:
                            if acc._is_review_call(b.get("name"), inp, cmd):
                                late.extend(reviewed_prs(inp, repo, sid, when))
                            continue
                        if b.get("name") == "Bash" and bash_runs_tests(cmd):
                            s["test_calls"].add(b.get("id"))
                            ran = runs_a_test(acc, bash_runs_tests, cmd)
                            if ran is not False:
                                s["runner_calls" if ran else "unknown_calls"].add(b.get("id"))
                        if re.search(r"\bgh\s+pr\s+create\b", cmd):
                            s["pending"].add(b.get("id"))
                        if acc._is_review_call(b.get("name"), inp, cmd):
                            s["reviewed"].extend((pr, when) for pr, _o, when in reviewed_prs(inp, repo, sid, when))
                    elif b.get("type") == "tool_result" and b.get("tool_use_id") in s["pending"]:
                        for m in PR_URL.finditer(text_of(b.get("content"))[:5000]):
                            s["created"].add((m.group(1).split("/")[-1], m.group(2)))
    return info, late


def reviewed_prs(inp, repo, sid, when):
    """(pr, reviewing session, time) for one review call: its PR URLs, else a PR number."""
    blob = json.dumps(inp)
    urls = [(m.group(1).split("/")[-1], m.group(2)) for m in PR_URL.finditer(blob)]
    if not urls:
        m, r = REVIEW_NUMBER.search(blob), REVIEW_REPO.search(blob)
        if m:
            urls = [((r.group(1) if r else repo).split("/")[-1], m.group(1))]
    return [(pr, sid, when) for pr in urls]


def test_detection(rows, info):
    """Looks only at the calls that earned the credit: a runner elsewhere in the session does not
    clear a credit earned by a commit message."""
    covered = [s for s, (eligible, _r, ran_test, _c) in rows.items() if eligible and ran_test]
    seen = [s for s in covered if s in info]

    def found(s):
        return rows[s][3] & info[s]["test_calls"]

    def no_runner(s):
        return found(s) and not found(s) & info[s]["runner_calls"]
    return {"test_covered_change_sessions": len(covered),
            "seen_in_claude_transcripts": len(seen),
            "only_suspect_matches": sum(1 for s in seen if no_runner(s) and not found(s) & info[s]["unknown_calls"]),
            "undetermined_matches": sum(1 for s in seen if no_runner(s) and found(s) & info[s]["unknown_calls"]),
            "covered_without_bash_test": sum(1 for s in seen if not found(s))}


def review_link(rows, info, late=()):
    """One hop: a PR this session opened was reviewed elsewhere after the session's last event. Two
    hops: also a PR opened from the same branch by a session that worked on only that branch."""
    unreviewed = [s for s, (eligible, reviewed, _t, _c) in rows.items() if eligible and not reviewed]
    reviews_of = collections.defaultdict(list)
    for owner, s in info.items():
        for pr, ts in s["reviewed"]:
            reviews_of[pr].append((owner, ts))
    for pr, owner, ts in late:
        reviews_of[pr].append((owner, ts))
    pr_by_branch = collections.defaultdict(set)
    for s in info.values():
        if s["created"] and len(s["branches"]) == 1:
            pr_by_branch[next(iter(s["branches"]))] |= s["created"]

    def prs(sid):
        out = set(info[sid]["created"])
        for br in info[sid]["branches"]:
            out |= pr_by_branch.get(br, set())
        return out

    def reviewed_later(sid, nodes):
        return any(owner != sid and ts >= info[sid]["last"]
                   for pr in nodes for owner, ts in reviews_of.get(pr, []))

    seen = [s for s in unreviewed if s in info]
    return {"unreviewed_change_sessions": len(unreviewed),
            "seen_in_claude_transcripts": len(seen),
            "reviewed_later_one_hop": sum(1 for s in seen if reviewed_later(s, info[s]["created"])),
            "reviewed_later_two_hop": sum(1 for s in seen if reviewed_later(s, prs(s))),
            "no_pr_found": sum(1 for s in seen if not prs(s))}


def assert_private(obj):
    """Fail closed: only numbers, booleans, dates, the contract id and lower-case keys."""
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if not re.fullmatch(r"[a-z0-9_]+", k):
                    raise SystemExit(f"privacy check failed on key {k!r}")
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d+:\d+:\d+", o):
            raise SystemExit("privacy check failed on a string value")
    walk(obj)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True)
    ap.add_argument("--until", required=True)
    ap.add_argument("--claude-dir", help="default: $CLAUDE_CONFIG_DIR or ~/.claude")
    ap.add_argument("--out", default="gnomon-field-probe-result.json")
    args = ap.parse_args(argv)
    try:
        days = [datetime.strptime(getattr(args, flag), "%Y-%m-%d") for flag in ("since", "until")
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", getattr(args, flag))]
        if len(days) != 2:
            raise ValueError
    except ValueError:
        ap.error("--since and --until must be calendar dates, YYYY-MM-DD")
    if days[0] > days[1]:
        ap.error("--since is after --until")
    root = claude_root(args.claude_dir)
    if not os.path.isdir(os.path.join(root, "projects")):
        ap.error(f"no Claude Code transcripts under {root}/projects")
    from gnomon.scoring.versioning import SCORE_CONTRACT_ID
    tmp = tempfile.mkdtemp(prefix="gnomon-probe-")
    try:
        rows = session_rows(args.since, args.until, root, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    info, late = scan_transcripts(args.since, args.until, root)
    result = {"since": args.since, "until": args.until, "contract": SCORE_CONTRACT_ID,
              "sessions_scored": len(rows), "claude_sessions_scanned": len(info),
              "test_detection": test_detection(rows, info), "review_link": review_link(rows, info, late)}
    assert_private(result)
    with open(args.out, "w") as fh:
        json.dump(result, fh, indent=2)
    print(json.dumps(result, indent=2))
    print(f"\nWritten to {args.out}. Read it, then send it.", file=sys.stderr)
    return result


if __name__ == "__main__":
    main()
