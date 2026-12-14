"""The published distribution: its name, its commands, and the version it reports."""

import importlib.metadata
import pathlib
import tomllib
import unittest
from unittest.mock import patch

from gnomon import config
import gnomon.cli.insights as insights


ROOT = pathlib.Path(__file__).resolve().parents[1]


def _versions(**installed):
    """Fake importlib.metadata.version for the given distribution -> version map."""
    def version(name):
        if name in installed:
            return installed[name]
        raise importlib.metadata.PackageNotFoundError(name)
    return version


class TestDistribution(unittest.TestCase):
    def setUp(self):
        with open(ROOT / "pyproject.toml", "rb") as handle:
            self.project = tomllib.load(handle)["project"]

    def test_is_published_as_gnomon_cli(self):
        # `gnomon` is taken on PyPI, so the distribution is gnomon-cli.
        self.assertEqual(self.project["name"], "gnomon-cli")

    def test_exposes_a_command_named_like_the_package_for_uvx(self):
        # `uvx gnomon-cli` runs the command named gnomon-cli, so it must exist.
        scripts = self.project["scripts"]
        self.assertEqual(scripts["gnomon-cli"], "gnomon.cli.gnomon_cli:main")
        self.assertEqual(scripts["gnomon"], "gnomon.cli.gnomon_cli:main")
        self.assertEqual(scripts["xl-ai-insights"], "gnomon.cli.insights:main")


class TestInstalledVersion(unittest.TestCase):
    def test_reads_the_gnomon_cli_distribution(self):
        with patch.object(importlib.metadata, "version", _versions(**{"gnomon-cli": "0.5.0"})):
            self.assertEqual(config.installed_version(), "0.5.0")
            self.assertEqual(config._client_version(), "0.5.0")

    def test_falls_back_to_the_legacy_xl_ai_insights_distribution(self):
        # Installs made before the rename still carry the old distribution name.
        with patch.object(importlib.metadata, "version", _versions(**{"xl-ai-insights": "0.4.0"})):
            self.assertEqual(config.installed_version(), "0.4.0")
            self.assertEqual(config._client_version(), "0.4.0")

    def test_reports_none_and_keeps_the_payload_fallback_when_not_installed(self):
        with patch.object(importlib.metadata, "version", _versions()):
            self.assertIsNone(config.installed_version())
            self.assertEqual(config._client_version(), "0.1.0")

    def test_release_check_compares_the_gnomon_cli_version(self):
        latest = b'{"tag_name": "v0.5.0"}'
        response = unittest.mock.MagicMock()
        response.__enter__.return_value.read.return_value = latest
        with patch.object(importlib.metadata, "version", _versions(**{"gnomon-cli": "0.5.0"})), \
                patch.object(insights.urllib.request, "urlopen", return_value=response):
            result = insights._check_latest_cli_release()
        self.assertEqual(result["status"], "current")
        self.assertEqual(result["current"], "0.5.0")


if __name__ == "__main__":
    unittest.main()
