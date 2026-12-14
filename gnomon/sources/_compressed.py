"""Open session files that agents store zstd-compressed (Codex ``*.jsonl.zst``).

The CLI has zero runtime dependencies, so decoding uses ``compression.zstd`` on
Python 3.14+ and falls back to the ``zstd`` command-line tool on older
interpreters. When neither exists, discovery skips the compressed files and
says so once instead of silently dropping them.

Compressed files are decoded as a stream, line by line, so a long rollout never
sits fully decompressed in memory. A corrupt or truncated file surfaces as
``OSError`` (which every reader already handles by skipping the file) and is
reported once per file on stderr.
"""

import errno
import io
import os
import shutil
import subprocess
import sys
import time

ZSTD_SUFFIX = ".zst"

_warned_skipped = False
_failed_paths = set()


def _stdlib_zstd():
    try:
        from compression import zstd
    except ImportError:
        return None
    return zstd


def zstd_decoder_available():
    return _stdlib_zstd() is not None or shutil.which("zstd") is not None


class _ZstdLines:
    """Line iterator over a zstd stream that reports decode failures as OSError."""

    def __init__(self, fp, text, decode_errors, process=None):
        self._fp = fp
        self._text = text
        self._decode_errors = decode_errors
        self._process = process

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()
        return False

    def __iter__(self):
        try:
            yield from self._text
            if self._process is not None:
                status = self._process.wait()
                if status != 0:
                    raise OSError(f"zstd exited with status {status}")
        except OSError as exc:
            _report_decode_failure(self._fp, exc)
            raise
        except self._decode_errors as exc:
            _report_decode_failure(self._fp, exc)
            raise OSError(f"cannot decompress {self._fp}: {exc}") from exc

    def close(self):
        self._text.close()
        if self._process is not None and self._process.poll() is None:
            # The caller stopped early; do not leave the decoder running.
            self._process.kill()
            self._process.wait()


def open_text(fp, encoding=None):
    """Open a session file for text reading, decompressing ``*.zst`` transparently.

    Plain files open exactly as before (``encoding`` defaults to the locale, the
    historical behavior). Compressed files are decoded as UTF-8, which is what
    Codex writes. Raises ``OSError`` when no decoder is available; a corrupt
    stream raises ``OSError`` while it is being read.
    """
    if not fp.endswith(ZSTD_SUFFIX):
        return open(fp, "r", encoding=encoding, errors="replace")
    zstd = _stdlib_zstd()
    if zstd is not None:
        decode_errors = (zstd.ZstdError, EOFError)
        try:
            text = zstd.open(fp, "rt", encoding="utf-8", errors="replace")
        except decode_errors as exc:
            _report_decode_failure(fp, exc)
            raise OSError(f"cannot decompress {fp}: {exc}") from exc
        return _ZstdLines(fp, text, decode_errors)
    exe = shutil.which("zstd")
    if exe is None:
        raise OSError(f"no zstd decoder available for {fp}")
    process = _spawn_decoder([exe, "-dcq", "--", fp], fp)
    text = io.TextIOWrapper(process.stdout, encoding="utf-8", errors="replace")
    return _ZstdLines(fp, text, (), process)


# A loaded machine can refuse a new process for a moment (EAGAIN, ENOMEM). Waiting a
# little and trying again reads the rollout; giving up silently used to drop its
# sessions from the run.
_SPAWN_RETRY_ERRNOS = frozenset({errno.EAGAIN, errno.ENOMEM})
_SPAWN_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.8, 1.6)
# After this many files in a row run out of retries the shortage is not passing: later
# files try once, so a run over thousands of rollouts reports them instead of waiting for
# hours. A decoder that starts again resets the count.
_SPAWN_GIVE_UP_AFTER = 3
_spawn_exhausted = 0


def _spawn_decoder(argv, fp):
    """Start the zstd decoder, retrying while the system is out of processes. A decoder
    that still cannot start is reported once, like a corrupt file, and raised."""
    global _spawn_exhausted
    delays = _SPAWN_RETRY_DELAYS if _spawn_exhausted < _SPAWN_GIVE_UP_AFTER else ()
    for delay in delays + (None,):
        try:
            process = subprocess.Popen(argv, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL)
        except OSError as exc:
            if delay is None or exc.errno not in _SPAWN_RETRY_ERRNOS:
                if exc.errno in _SPAWN_RETRY_ERRNOS:
                    _spawn_exhausted += 1
                _report_decode_failure(fp, exc)
                raise
            time.sleep(delay)
            continue
        # The shortage is over: the next one gets its retries again.
        _spawn_exhausted = 0
        return process


def _report_decode_failure(fp, exc):
    if fp in _failed_paths:
        return
    _failed_paths.add(fp)
    print(f"  warning: could not decompress {os.path.basename(fp)} ({exc}); "
          "its sessions are skipped", file=sys.stderr)


def warn_skipped_once(count, label):
    """Tell the user, once per process, that compressed sessions were not read."""
    global _warned_skipped
    if not count or _warned_skipped:
        return
    _warned_skipped = True
    print(f"  warning: {count} compressed {label} sessions skipped -- "
          "install the zstd command-line tool or use Python 3.14+ to include them",
          file=sys.stderr)
