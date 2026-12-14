"""Keep upload-flow tests off the developer's real Claude history.

`_maybe_offer_retention` runs `_claude_history_preflight` before the (stubbed)
offer, and that preflight discovers and admits every transcript under
~/.claude/projects. On a real machine that is gigabytes and tens of seconds
per `main()` call, and the result depends on whose machine runs the suite.
Tests that only stub the offer use this as their `setUpModule`.
"""

import unittest
from unittest import mock


def isolate_retention_preflight():
    """Report "no Claude history" for the whole module, so no offer is made."""
    patcher = mock.patch("gnomon.cli.local._claude_history_preflight", return_value=False)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)
