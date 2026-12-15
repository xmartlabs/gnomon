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
import locale
import os
import json
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from contextvars import ContextVar

ENV_SWITCH = "GNOMON_EVENT_CACHE"
ENV_CLAUDE = "GNOMON_EVENT_CACHE_CLAUDE"
ENV_DIR = "GNOMON_CACHE_DIR"
_FORMAT_VERSION = 2
_UNUSED_DAYS = 30
_POSIX = os.name == "posix"
_ACTIVE = ContextVar("gnomon_event_cache_active", default=False)


@contextmanager
def event_cache_run():
    """Use the cache for one local analysis run, then drop entries no run has used in
    _UNUSED_DAYS days. Outside a run, iter_events always parses."""
    safe = _root_is_safe()
    on = os.environ.get(ENV_SWITCH, "1") != "0"
    token = _ACTIVE.set(on and safe and code_digest() is not None)
    try:
        yield
    finally:
        _ACTIVE.reset(token)
        if safe:
            _prune(time.time() - _UNUSED_DAYS * 86400)


def _root_is_safe():
    """Entries hold transcript content, so they are kept in a directory that this user
    owns and nobody else can write to. A missing directory is fine: the first stored
    entry creates it. Pruning runs even with the cache switched off, so turning it off
    does not leave old entries behind for good."""
    root = cache_dir()
    try:
        st = os.stat(root)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if not _POSIX:
        # Windows reports a writable directory as 0o777 and has no uid to compare.
        return True
    return st.st_uid == os.getuid() and not st.st_mode & 0o022


def enabled(fmt):
    if not _ACTIVE.get() or os.environ.get(ENV_SWITCH, "1") == "0":
        return False
    if fmt == "codex":
        return True
    return fmt == "claude" and os.environ.get(ENV_CLAUDE) == "1"


def cache_dir():
    base = os.environ.get(ENV_DIR)
    if base:
        base = os.path.abspath(os.path.expanduser(base))
    else:
        xdg = os.environ.get("XDG_CACHE_HOME", "")
        # The XDG spec says to ignore a relative XDG_CACHE_HOME.
        if not os.path.isabs(xdg):
            xdg = os.path.expanduser("~/.cache")
        base = os.path.join(xdg, "gnomon")
    return os.path.join(base, "events")


@functools.lru_cache(maxsize=1)
def code_digest():
    """A hash of gnomon's source, or None when it cannot be read (a bytecode-only or
    frozen install), in which case nothing is cached: an empty hash would match across
    versions."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    digest = hashlib.sha256()
    seen = 0
    try:
        for folder, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for name in sorted(files):
                if name.endswith(".py"):
                    path = os.path.join(folder, name)
                    digest.update(os.path.relpath(path, root).encode())
                    with open(path, "rb") as fh:
                        digest.update(fh.read())
                    seen += 1
    except OSError:
        return None
    return digest.hexdigest() if seen else None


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


class _RecordingMember:
    """A member of the index. Lookups by key are recorded; anything else (iterating,
    len, keys, items) cannot be replayed, so it marks the result uncacheable and is
    answered by the real member."""

    def __init__(self, owner, name):
        self._owner = owner
        self._name = name

    def _real(self):
        return getattr(self._owner._links, self._name, ())

    def __getattr__(self, name):
        self._owner.uncacheable = True
        return getattr(self._real(), name)

    def __iter__(self):
        self._owner.uncacheable = True
        return iter(self._real())

    def __len__(self):
        self._owner.uncacheable = True
        return len(self._real())


class _RecordingChildren(_RecordingMember):
    def __init__(self, owner):
        super().__init__(owner, "children")

    def _lookup(self, key):
        value = self._real().get(key)
        self._owner.answers.append(("child", key, value))
        return value

    def get(self, key, default=None):
        value = self._lookup(key)
        return default if value is None else value

    def __getitem__(self, key):
        value = self._lookup(key)
        if value is None:
            raise KeyError(key)
        return value

    def __contains__(self, key):
        return self._lookup(key) is not None


class _RecordingOrphans(_RecordingMember):
    def __init__(self, owner):
        super().__init__(owner, "orphans")

    def __contains__(self, key):
        value = key in self._real()
        self._owner.answers.append(("orphan", key, value))
        return value


def _replay(answers, links):
    try:
        for kind, key, value in answers:
            if kind == "child":
                current = links.children.get(key)
            else:
                current = key in getattr(links, "orphans", ())
            if _plain(current) != value:
                return False
    except (TypeError, ValueError):
        return False
    return True


def _plain(value):
    """What `value` reads back as from JSON, where tuples become lists."""
    return json.loads(json.dumps(value))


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
    # fsencode keeps paths that are not valid UTF-8 (surrogate escapes) hashable.
    name = hashlib.sha256(fmt.encode() + b"\0" + os.fsencode(os.path.abspath(fp))).hexdigest()
    return os.path.join(cache_dir(), name[:2], name + ".json")


def _stamp(fp):
    """The Codex adapter splits token usage by local calendar month, so the timezone is
    part of what produced an entry."""
    st = os.stat(fp)
    tz = (os.environ.get("TZ"), time.tzname, time.timezone, time.altzone)
    # Plain rollouts are decoded with the locale encoding.
    encoding = (locale.getpreferredencoding(False), sys.flags.utf8_mode)
    return (os.path.abspath(fp), st.st_size, st.st_mtime_ns, tz, encoding,
            tuple(sys.version_info[:3]))


def _load(path, stamp, links):
    try:
        with open(path, encoding="utf-8") as fh:
            entry = json.load(fh)
    except Exception:
        return None
    if (not isinstance(entry, dict) or entry.get("version") != _FORMAT_VERSION
            or entry.get("stamp") != _plain(stamp) or entry.get("code") != code_digest()):
        return None
    answers = entry.get("answers")
    if answers is None:
        if links is not None:
            return None
    elif not isinstance(answers, list) or links is None or not _replay(answers, links):
        return None
    events = entry.get("events")
    return events if isinstance(events, list) else None


def _store(path, entry):
    folder = os.path.dirname(path)
    try:
        # makedirs applies the mode to the last directory only, so the root gets its own call.
        os.makedirs(cache_dir(), mode=0o700, exist_ok=True)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(entry, fh, separators=(",", ":"))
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
    # The adapters report a file they could not open or decompress as no events at all.
    # Storing that would hide the file until it changed, so an empty result is not kept.
    if not events or (recorder is not None and recorder.uncacheable):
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


_SHARD = re.compile(r"[0-9a-f]{2}")
_ENTRY = re.compile(r"[0-9a-f]{64}\.json|tmp[A-Za-z0-9_]+\.tmp")


def _prune(cutoff):
    """Delete only the files this module writes: <2 hex>/<64 hex>.json and its temp files."""
    root = cache_dir()
    try:
        shards = [d for d in os.scandir(root) if d.is_dir() and _SHARD.fullmatch(d.name)]
    except OSError:
        return
    for shard in shards:
        try:
            names = [e for e in os.scandir(shard.path)
                     if e.is_file() and _ENTRY.fullmatch(e.name)]
        except OSError:
            continue
        for entry in names:
            try:
                if entry.stat().st_mtime < cutoff:
                    os.unlink(entry.path)
            except OSError:
                pass
