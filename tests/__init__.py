"""Point the suite at an empty home before gnomon resolves any path under it.

gnomon reads transcripts, `history.jsonl`, its config and its event cache from the
home directory, some of them at import time. Without this, a local run parses the
developer's whole history on every `main()` call and prunes their real cache.
`discover -s tests` does not import this package by itself, so `test_accumulator.py`,
the first module it loads, does; `test_home_isolation.py` fails if that order breaks.
"""

import os
import tempfile

_home = tempfile.TemporaryDirectory(prefix="gnomon-test-home-")
SANDBOX_HOME = _home.name

os.environ["HOME"] = os.environ["USERPROFILE"] = SANDBOX_HOME
for _name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CACHE_HOME", "GNOMON_CACHE_DIR"):
    os.environ.pop(_name, None)
