"""Codex stores older rollouts zstd-compressed (rollout-*.jsonl.zst) and moves
archived threads to ~/.codex/archived_sessions. Both must still be read, or whole
months of Codex work silently vanish from the profile."""

import contextlib
import errno
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gnomon.sources import _compressed, discovery, iter_events  # noqa: E402
from gnomon.sources.codex_exec_links import _rows  # noqa: E402


ROLLOUT = [
    {"type": "session_meta", "timestamp": "2026-10-10T11:00:00Z",
     "payload": {"id": "sess-1", "cwd": "/x", "originator": "codex_cli_rs"}},
    {"type": "turn_context", "timestamp": "2026-10-10T11:00:01Z",
     "payload": {"model": "gpt-5.4"}},
    {"type": "response_item", "timestamp": "2026-10-10T11:00:02Z",
     "payload": {"type": "message", "role": "user",
                 "content": [{"type": "input_text", "text": "fix the parser"}]}},
    {"type": "response_item", "timestamp": "2026-10-10T11:00:03Z",
     "payload": {"type": "message", "role": "assistant",
                 "content": [{"type": "output_text", "text": "done"}]}},
]


def _stdlib_zstd():
    try:
        from compression import zstd
    except ImportError:
        return None
    return zstd


def _can_compress():
    return _stdlib_zstd() is not None or shutil.which("zstd") is not None


def _write_rollout(path, rows, compressed):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = ("\n".join(json.dumps(r) for r in rows) + "\n").encode("utf-8")
    if not compressed:
        with open(path, "wb") as fh:
            fh.write(data)
        return
    zstd = _stdlib_zstd()
    if zstd is not None:
        with open(path, "wb") as fh:
            fh.write(zstd.compress(data))
        return
    subprocess.run([shutil.which("zstd"), "-q", "-o", path, "-"],
                   input=data, check=True)


def _decoders():
    """Each decoder available here, as (name, context that forces it)."""
    found = []
    if _stdlib_zstd() is not None:
        found.append(("stdlib", contextlib.nullcontext()))
    if shutil.which("zstd") is not None:
        found.append(("zstd-cli", mock.patch.object(_compressed, "_stdlib_zstd",
                                                    return_value=None)))
    return found


class CodexCompressedRolloutTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="gnomon-codex-zst-")
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.sessions = os.path.join(self.home, "sessions")
        self.archived = os.path.join(self.home, "archived_sessions")
        _compressed._warned_skipped = False
        self.addCleanup(setattr, _compressed, "_warned_skipped", False)
        _compressed._failed_paths.clear()
        self.addCleanup(_compressed._failed_paths.clear)
        _compressed._spawn_exhausted = 0
        self.addCleanup(setattr, _compressed, "_spawn_exhausted", 0)

    def _discover(self):
        with mock.patch.object(discovery, "CODEX_DIR", self.sessions):
            return [fp for src, fp, fmt in discovery.discover_sources(["codex"])
                    if src == "codex" and fmt == "codex"]

    @unittest.skipUnless(_can_compress(), "needs Python 3.14+ or the zstd CLI")
    def test_discovers_compressed_and_archived_rollouts(self):
        day = os.path.join(self.sessions, "2026", "10", "10")
        plain = os.path.join(day, "rollout-2026-10-10T11-00-00-aaa.jsonl")
        packed = os.path.join(day, "rollout-2026-10-10T12-00-00-bbb.jsonl.zst")
        archived = os.path.join(self.archived, "rollout-2026-10-11T09-00-00-ccc.jsonl.zst")
        for path, compressed in ((plain, False), (packed, True), (archived, True)):
            _write_rollout(path, ROLLOUT, compressed)

        self.assertEqual(sorted(self._discover()), sorted([plain, packed, archived]))

    @unittest.skipUnless(_can_compress(), "needs Python 3.14+ or the zstd CLI")
    def test_same_rollout_in_plain_and_compressed_form_counts_once(self):
        day = os.path.join(self.sessions, "2026", "10", "10")
        plain = os.path.join(day, "rollout-2026-10-10T11-00-00-aaa.jsonl")
        _write_rollout(plain, ROLLOUT, compressed=False)
        _write_rollout(plain + ".zst", ROLLOUT, compressed=True)
        _write_rollout(os.path.join(self.archived, os.path.basename(plain) + ".zst"),
                       ROLLOUT, compressed=True)

        self.assertEqual(self._discover(), [plain])

    @unittest.skipUnless(_can_compress(), "needs Python 3.14+ or the zstd CLI")
    def test_compressed_rollout_yields_the_same_events_as_plain(self):
        day = os.path.join(self.sessions, "2026", "10", "10")
        plain = os.path.join(day, "rollout-a.jsonl")
        packed = os.path.join(day, "rollout-b.jsonl.zst")
        _write_rollout(plain, ROLLOUT, compressed=False)
        _write_rollout(packed, ROLLOUT, compressed=True)

        plain_events = list(iter_events(plain, "codex"))
        self.assertTrue(plain_events)
        for ev in plain_events:
            ev.pop("sessionId", None)
        for name, decoder in _decoders():
            with self.subTest(decoder=name), decoder:
                packed_events = list(iter_events(packed, "codex"))
                for ev in packed_events:
                    ev.pop("sessionId", None)
                self.assertEqual(packed_events, plain_events)
                self.assertEqual(list(_rows(packed)), ROLLOUT)

    @unittest.skipUnless(_can_compress(), "needs Python 3.14+ or the zstd CLI")
    def test_compressed_rollout_is_read_as_a_stream(self):
        """Decoding must not hold the whole decompressed rollout in memory."""
        day = os.path.join(self.sessions, "2026", "10", "10")
        packed = os.path.join(day, "rollout-b.jsonl.zst")
        _write_rollout(packed, ROLLOUT, compressed=True)

        for name, decoder in _decoders():
            with self.subTest(decoder=name), decoder:
                with _compressed.open_text(packed) as handle:
                    self.assertNotIsInstance(handle, io.StringIO)
                    self.assertEqual(json.loads(next(iter(handle))), ROLLOUT[0])

    @unittest.skipUnless(_can_compress(), "needs Python 3.14+ or the zstd CLI")
    def test_corrupt_compressed_rollout_is_skipped_with_one_warning(self):
        day = os.path.join(self.sessions, "2026", "10", "10")
        good = os.path.join(day, "rollout-a.jsonl.zst")
        _write_rollout(good, ROLLOUT, compressed=True)
        with open(good, "rb") as fh:
            frame = fh.read()
        truncated = os.path.join(day, "rollout-truncated.jsonl.zst")
        garbage = os.path.join(day, "rollout-garbage.jsonl.zst")
        with open(truncated, "wb") as fh:
            fh.write(frame[: len(frame) // 2])
        with open(garbage, "wb") as fh:
            fh.write(b"\x28\xb5\x2f\xfd" + b"not a zstd frame" * 8)

        for name, decoder in _decoders():
            for path in (truncated, garbage):
                with self.subTest(decoder=name, file=os.path.basename(path)), decoder:
                    _compressed._failed_paths.clear()
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        self.assertEqual(list(iter_events(path, "codex")), [])
                        list(_rows(path))
                        list(iter_events(path, "codex"))
                    self.assertEqual(err.getvalue().count("warning:"), 1, err.getvalue())
                    self.assertIn(os.path.basename(path), err.getvalue())

    def _cli_decoder(self, spawn):
        """Force the zstd CLI decoder, start its processes through `spawn`, never wait."""
        return contextlib.ExitStack(), [
            mock.patch.object(_compressed, "_stdlib_zstd", return_value=None),
            mock.patch.object(_compressed.subprocess, "Popen", side_effect=spawn),
            mock.patch("time.sleep"),
        ]

    @unittest.skipUnless(shutil.which("zstd"), "needs the zstd CLI")
    def test_a_decoder_that_cannot_start_at_first_is_retried(self):
        """A busy machine refuses a new process for a moment (EAGAIN): the rollout is
        still read once the decoder starts, without a warning."""
        packed = os.path.join(self.sessions, "2026", "10", "10", "rollout-b.jsonl.zst")
        _write_rollout(packed, ROLLOUT, compressed=True)
        real_popen = subprocess.Popen
        refusals = [BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")] * 2

        def spawn(*args, **kwargs):
            if refusals:
                raise refusals.pop()
            return real_popen(*args, **kwargs)

        stack, patches = self._cli_decoder(spawn)
        err = io.StringIO()
        with stack, contextlib.redirect_stderr(err):
            for patch in patches:
                stack.enter_context(patch)
            self.assertEqual(list(_rows(packed)), ROLLOUT)
        self.assertEqual(refusals, [])
        self.assertEqual(err.getvalue(), "")

    @unittest.skipUnless(shutil.which("zstd"), "needs the zstd CLI")
    def test_a_decoder_that_never_starts_is_reported_once(self):
        """When the decoder cannot start at all, the skipped rollout is named on stderr
        instead of vanishing from the run (#176)."""
        packed = os.path.join(self.sessions, "2026", "10", "10", "rollout-b.jsonl.zst")
        _write_rollout(packed, ROLLOUT, compressed=True)

        def spawn(*args, **kwargs):
            raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")

        stack, patches = self._cli_decoder(spawn)
        err = io.StringIO()
        with stack, contextlib.redirect_stderr(err):
            for patch in patches:
                stack.enter_context(patch)
            self.assertEqual(list(iter_events(packed, "codex")), [])
            self.assertEqual(list(_rows(packed)), [])
            list(iter_events(packed, "codex"))
        self.assertEqual(err.getvalue().count("warning:"), 1, err.getvalue())
        self.assertIn("rollout-b.jsonl.zst", err.getvalue())

    @unittest.skipUnless(shutil.which("zstd"), "needs the zstd CLI")
    def test_a_lasting_process_shortage_stops_retrying_after_a_few_files(self):
        """Once a few rollouts ran out of retries, later ones try once and are reported,
        so a run over thousands of rollouts does not wait seconds on each."""
        day = os.path.join(self.sessions, "2026", "10", "10")
        paths = [os.path.join(day, f"rollout-{n}.jsonl.zst") for n in range(5)]
        for path in paths:
            _write_rollout(path, ROLLOUT, compressed=True)
        attempts = []

        def spawn(*args, **kwargs):
            attempts.append(args[0][-1])
            raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")

        stack, patches = self._cli_decoder(spawn)
        err = io.StringIO()
        with stack, contextlib.redirect_stderr(err):
            for patch in patches:
                stack.enter_context(patch)
            for path in paths:
                self.assertEqual(list(_rows(path)), [])
        retries = len(_compressed._SPAWN_RETRY_DELAYS) + 1
        self.assertEqual([attempts.count(path) for path in paths],
                         [retries] * _compressed._SPAWN_GIVE_UP_AFTER + [1, 1])
        self.assertEqual(err.getvalue().count("warning:"), len(paths))

    @unittest.skipUnless(shutil.which("zstd"), "needs the zstd CLI")
    def test_a_decoder_that_cannot_run_at_all_is_not_retried(self):
        """Only a passing shortage is retried: a decoder the system refuses to run
        (permission, missing file) is reported on the first attempt."""
        packed = os.path.join(self.sessions, "2026", "10", "10", "rollout-b.jsonl.zst")
        _write_rollout(packed, ROLLOUT, compressed=True)
        attempts = []

        def spawn(*args, **kwargs):
            attempts.append(1)
            raise PermissionError(errno.EACCES, "Permission denied")

        stack, patches = self._cli_decoder(spawn)
        err = io.StringIO()
        with stack, contextlib.redirect_stderr(err):
            for patch in patches:
                stack.enter_context(patch)
            self.assertEqual(list(_rows(packed)), [])
        self.assertEqual(attempts, [1])
        self.assertEqual(err.getvalue().count("warning:"), 1)

    def test_open_text_raises_oserror_without_a_decoder(self):
        packed = os.path.join(self.home, "rollout-b.jsonl.zst")
        with open(packed, "wb") as fh:
            fh.write(b"\x28\xb5\x2f\xfd")
        with mock.patch.object(_compressed, "_stdlib_zstd", return_value=None), \
                mock.patch.object(_compressed.shutil, "which", return_value=None):
            with self.assertRaises(OSError):
                _compressed.open_text(packed)
            self.assertEqual(list(_rows(packed)), [])

    def test_plain_rollouts_with_the_same_name_in_different_days_are_all_kept(self):
        first = os.path.join(self.sessions, "2026", "10", "10", "rollout-same.jsonl")
        second = os.path.join(self.sessions, "2026", "10", "11", "rollout-same.jsonl")
        for path in (first, second):
            _write_rollout(path, ROLLOUT, compressed=False)

        self.assertEqual(self._discover(), [first, second])

    def test_custom_codex_dir_does_not_read_an_unrelated_archived_sessions_sibling(self):
        export = os.path.join(self.home, "codex-export")
        own = os.path.join(export, "rollout-a.jsonl")
        _write_rollout(own, ROLLOUT, compressed=False)
        _write_rollout(os.path.join(self.archived, "rollout-b.jsonl"), ROLLOUT,
                       compressed=False)

        with mock.patch.object(discovery, "CODEX_DIR", export):
            found = [fp for src, fp, _fmt in discovery.discover_sources(["codex"])
                     if src == "codex"]
        self.assertEqual(found, [own])

    def test_missing_codex_directories_discover_nothing_silently(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self._discover(), [])
        self.assertEqual(err.getvalue(), "")

    def test_compressed_rollouts_are_skipped_with_a_warning_without_a_decoder(self):
        day = os.path.join(self.sessions, "2026", "10", "10")
        plain = os.path.join(day, "rollout-a.jsonl")
        _write_rollout(plain, ROLLOUT, compressed=False)
        # Content is irrelevant here: without a decoder the file is never opened.
        os.makedirs(day, exist_ok=True)
        for name in ("rollout-b.jsonl.zst", "rollout-c.jsonl.zst"):
            with open(os.path.join(day, name), "wb") as fh:
                fh.write(b"\x28\xb5\x2f\xfd")

        err = io.StringIO()
        with mock.patch.object(_compressed, "zstd_decoder_available", return_value=False), \
                contextlib.redirect_stderr(err):
            found = self._discover()
            self._discover()

        self.assertEqual(found, [plain])
        self.assertEqual(err.getvalue().count("warning:"), 1)
        self.assertIn("2 compressed Codex sessions skipped", err.getvalue())


if __name__ == "__main__":
    unittest.main()
