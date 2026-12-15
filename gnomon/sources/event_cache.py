"""On-disk cache of a transcript's events between runs (#176).

Reading a Codex rollout means decompressing it and running the Codex adapter, and most
rollouts in the six-month horizon never change again. An entry is reused only when all of
these match what produced it:

- the file's path, size and mtime;
- gnomon's own source code, hashed, so any code change starts over;
- every answer the adapter got from the codex_exec link index while it ran. The adapter
  asks the index whether a rollout is a linked child or an orphan, and the index is built
  from Claude transcripts, so an unchanged rollout can still come out different.

Codex rollouts are cached by default: their entries are much smaller than the rollouts.
Claude transcripts are cached only with GNOMON_EVENT_CACHE_CLAUDE=1, because their entries
are about as large as the transcripts. GNOMON_EVENT_CACHE=0 turns the cache off and
GNOMON_CACHE_DIR moves it. Database sources (Cursor, OpenCode) are never cached: their
recent writes can sit in a -wal file while the main file's size and mtime stay the same.
"""

import functools
import hashlib
import os
import pickle
import tempfile
import time
from contextlib import contextmanager
from contextvars import ContextVar

ENV_SWITCH = "GNOMON_EVENT_CACHE"
ENV_CLAUDE = "GNOMON_EVENT_CACHE_CLAUDE"
ENV_DIR = "GNOMON_CACHE_DIR"
_FORMAT_VERSION = 1
_UNUSED_DAYS = 30
_ACTIVE = ContextVar("gnomon_event_cache_active", default=False)


@contextmanager
def event_cache_run():
    """Use the cache for one local analysis run, then drop entries no run has used in
    _UNUSED_DAYS days. Outside a run, iter_events always parses."""
    token = _ACTIVE.set(True)
    try:
        yield
    finally:
        _ACTIVE.reset(token)
        if os.environ.get(ENV_SWITCH, "1") != "0":
            _prune(time.time() - _UNUSED_DAYS * 86400)


def enabled(fmt):
    if not _ACTIVE.get() or os.environ.get(ENV_SWITCH, "1") == "0":
        return False
    if fmt == "codex":
        return True
    return fmt == "claude" and os.environ.get(ENV_CLAUDE) == "1"


def cache_dir():
    base = os.environ.get(ENV_DIR)
    if not base:
        xdg = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
        base = os.path.join(xdg, "gnomon")
    return os.path.join(base, "events")


@functools.lru_cache(maxsize=1)
def code_digest():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    digest = hashlib.sha256()
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(files):
            if name.endswith(".py"):
                path = os.path.join(folder, name)
                digest.update(os.path.relpath(path, root).encode())
                with open(path, "rb") as fh:
                    digest.update(fh.read())
    return digest.hexdigest()


class _RecordingLinks:
    """Stands in for the link index while the adapter runs and records each answer. Any
    other use of the index makes the result uncacheable, since it cannot be replayed."""

    def __init__(self, links):
        self._links = links
        self.answers = []
        self.uncacheable = False
        self.children = _RecordingChildren(self)
        self.orphans = _RecordingOrphans(self)

    def __getattr__(self, name):
        self.uncacheable = True
        return getattr(self._links, name)


class _RecordingChildren:
    def __init__(self, owner):
        self._owner = owner

    def get(self, key, default=None):
        value = self._owner._links.children.get(key)
        self._owner.answers.append(("child", key, value))
        return default if value is None else value


class _RecordingOrphans:
    def __init__(self, owner):
        self._owner = owner

    def __contains__(self, key):
        value = key in getattr(self._owner._links, "orphans", ())
        self._owner.answers.append(("orphan", key, value))
        return value


def _replay(answers, links):
    for kind, key, value in answers:
        if kind == "child":
            current = links.children.get(key)
        else:
            current = key in getattr(links, "orphans", ())
        if current != value:
            return False
    return True


@functools.lru_cache(maxsize=1)
def _temp_root():
    return os.path.realpath(tempfile.gettempdir())


def _under_temp_dir(fp):
    """A file in the system temp dir is about to go away, so an entry for it would only
    be left behind. This also keeps test runs, which build transcripts there, out of the
    user's cache."""
    real = os.path.realpath(fp)
    return real == _temp_root() or real.startswith(_temp_root() + os.sep)


def _entry_path(fp, fmt):
    name = hashlib.sha256(f"{fmt}\0{os.path.abspath(fp)}".encode()).hexdigest()
    return os.path.join(cache_dir(), name[:2], name + ".pkl")


def _stamp(fp):
    st = os.stat(fp)
    return (os.path.abspath(fp), st.st_size, st.st_mtime_ns)


def _load(path, stamp, links):
    try:
        with open(path, "rb") as fh:
            entry = pickle.load(fh)
    except Exception:
        return None
    if (not isinstance(entry, dict) or entry.get("version") != _FORMAT_VERSION
            or entry.get("stamp") != stamp or entry.get("code") != code_digest()):
        return None
    answers = entry.get("answers")
    if answers is None:
        if links is not None:
            return None
    elif links is None or not _replay(answers, links):
        return None
    return entry.get("events")


def _store(path, entry):
    folder = os.path.dirname(path)
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(fd, "wb") as fh:
            pickle.dump(entry, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except Exception:
            pass


def cached_events(fp, fmt, links, compute):
    """`compute(links)` returns the file's event list. Return it from the cache when the
    entry still matches, else compute it, store it and return it. Only Codex reads the
    link index, so it is the only format whose answers are recorded and replayed."""
    if fmt != "codex":
        links = None
    if _under_temp_dir(fp):
        return compute(links)
    try:
        stamp = _stamp(fp)
    except OSError:
        return compute(links)
    path = _entry_path(fp, fmt)
    cached = _load(path, stamp, links)
    if cached is not None:
        try:
            os.utime(path)
        except OSError:
            pass
        return cached
    recorder = _RecordingLinks(links) if links is not None else None
    events = compute(recorder)
    if recorder is not None and recorder.uncacheable:
        return events
    try:
        if _stamp(fp) != stamp:
            return events
    except OSError:
        return events
    _store(path, {"version": _FORMAT_VERSION, "stamp": stamp, "code": code_digest(),
                  "answers": recorder.answers if recorder is not None else None,
                  "events": events})
    return events


def _prune(cutoff):
    root = cache_dir()
    if not os.path.isdir(root):
        return
    for folder, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(folder, name)
            try:
                if os.path.getmtime(path) < cutoff:
                    os.unlink(path)
            except OSError:
                pass
