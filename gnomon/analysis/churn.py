import os
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, timedelta


_GIT_QUERY_CACHE = ContextVar("gnomon_git_query_cache", default=None)


def _git_with_cacheability(cwd, args, timeout=30):
    try:
        p = subprocess.run(["git", "-C", cwd] + args, capture_output=True,
                           text=True, timeout=timeout)
        return (p.stdout if p.returncode == 0 else ""), True
    except Exception:
        return "", False


def _git(cwd, args, timeout=30):
    """Run a git command locally; return stdout or '' on any failure. Never raises."""
    return _git_with_cacheability(cwd, args, timeout)[0]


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


@contextmanager
def git_churn_run():
    """Reuse identical git queries for one local analysis run."""
    token = _GIT_QUERY_CACHE.set({})
    try:
        yield
    finally:
        _GIT_QUERY_CACHE.reset(token)


def _git_for_run(cwd, args, timeout=30):
    cache = _GIT_QUERY_CACHE.get()
    if cache is None:
        return _git(cwd, args, timeout)
    key = (cwd, tuple(args), timeout)
    if key in cache:
        return cache[key]
    result, cacheable = _git_with_cacheability(cwd, args, timeout)
    if cacheable:
        cache[key] = result
    return result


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
        top = _git_for_run(cwd, ["rev-parse", "--show-toplevel"]).strip()
        if not top:
            continue
        root = _git_for_run(top, ["rev-list", "--max-parents=0", "HEAD"]).split()
        if root:
            ident = "root:" + ",".join(sorted(root))
        else:
            remote = _git_for_run(top, ["config", "remote.origin.url"]).strip()
            ident = "remote:" + remote if remote else "path:" + top
        tops.setdefault(ident, top)
    per_repo, ins_tot, del_tot, commits_tot = [], 0, 0, 0
    for top in sorted(tops.values()):
        email = _git_for_run(top, ["config", "user.email"]).strip()
        since_bound, until_bound = _git_bounds(since_iso, until_iso)
        args = ["log", "--numstat", "--no-merges",
                f"--since={since_bound}", f"--until={until_bound}",
                "--pretty=tformat:__C__"]
        if email:
            args.append(f"--author={email}")
        out = _git_for_run(top, args)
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
