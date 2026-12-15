import os
import subprocess
from datetime import date, timedelta


def _git(cwd, args, timeout=30):
    """Run a git command locally; return stdout or '' on any failure. Never raises."""
    try:
        p = subprocess.run(["git", "-C", cwd] + args, capture_output=True,
                           text=True, timeout=timeout)
        return p.stdout if p.returncode == 0 else ""
    except Exception:
        return ""


def _git_bounds(since_iso, until_iso):
    """Explicit local-time bounds for `git log`. Git completes a bare date with the
    current time of day, so `--until=2026-12-01` would move every commit made that day
    before the run's clock time into the previous month. `until_iso` is exclusive, and
    `--until` is inclusive, so it ends one second before that day starts."""
    try:
        since = f"{date.fromisoformat(since_iso).isoformat()} 00:00:00"
    except (TypeError, ValueError):
        since = since_iso
    try:
        last = date.fromisoformat(until_iso) - timedelta(days=1)
        until = f"{last.isoformat()} 23:59:59"
    except (TypeError, ValueError):
        until = until_iso
    return since, until


_REPO_ROOTS = {}                    # cwd -> (toplevel, root commits), only when both resolved


def _repo_root(cwd):
    """Toplevel and root commits of the repo holding `cwd`. A run asks this for the same
    cwds once per window, trend month and self-heal month, and each answer costs two git
    processes (#176), so a resolved answer is kept for the process. A cwd outside a repo,
    or a repo with no commit yet, is asked again every time, as before."""
    cached = _REPO_ROOTS.get(cwd)
    if cached is not None:
        return cached
    top = _git(cwd, ["rev-parse", "--show-toplevel"]).strip()
    if not top:
        return None, []
    root = _git(top, ["rev-list", "--max-parents=0", "HEAD"]).split()
    if root:
        _REPO_ROOTS[cwd] = (top, root)
    return top, root


def git_churn(cwds, since_iso, until_iso):
    """Gold-standard churn: real insertions/deletions from `git log --numstat`,
    capturing EVERY committed change regardless of how it was made (Edit, Bash,
    vim, etc.). 100% local — git reads .git on disk, nothing is uploaded.
    Repos that are missing/non-git are reported as unavailable, not silently dropped.
    """
    # Dedupe by repo IDENTITY (root-commit SHA), not path — otherwise multiple
    # clones/worktrees of the same project (e.g. a fork + a worktree + a copy)
    # each contribute the same commits and inflate the total.
    tops = {}                       # identity -> toplevel path (first seen)
    for cwd in cwds:
        if not cwd or not os.path.isdir(cwd):
            continue
        top, root = _repo_root(cwd)
        if not top:
            continue
        if root:
            ident = "root:" + ",".join(sorted(root))
        else:
            remote = _git(top, ["config", "remote.origin.url"]).strip()
            ident = "remote:" + remote if remote else "path:" + top
        tops.setdefault(ident, top)
    per_repo, ins_tot, del_tot, commits_tot = [], 0, 0, 0
    for top in sorted(tops.values()):
        email = _git(top, ["config", "user.email"]).strip()
        since_bound, until_bound = _git_bounds(since_iso, until_iso)
        args = ["log", "--numstat", "--no-merges",
                f"--since={since_bound}", f"--until={until_bound}",
                "--pretty=tformat:__C__"]
        if email:
            args.append(f"--author={email}")
        out = _git(top, args)
        ins = dels = commits = 0
        for ln in out.splitlines():
            if ln == "__C__":
                commits += 1
                continue
            parts = ln.split("\t")
            if len(parts) == 3:
                a, d, _ = parts
                if a.isdigit():
                    ins += int(a)
                if d.isdigit():
                    dels += int(d)
        if ins or dels or commits:
            per_repo.append((os.path.basename(top), ins, dels, commits))
            ins_tot += ins
            del_tot += dels
            commits_tot += commits
    per_repo.sort(key=lambda x: -(x[1] + x[2]))
    return {
        "repos_seen": len(tops),
        "repos_with_commits": len(per_repo),
        "insertions": ins_tot,
        "deletions": del_tot,
        "churn": ins_tot + del_tot,
        "commits": commits_tot,
        "per_repo": per_repo[:12],
    }
