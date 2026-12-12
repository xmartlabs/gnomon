"""The gnomon mark is the sun angle (a gnomon's style over its ground line, with the angle read in pink) on every surface that shows the logo."""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The arc that reads the sun's angle in pink; only the angle drawing has it.
READING = "M37.2 43.5A27 27 0 0 0 29.8 30.6"
# The gnomon's style and the ground line, one ink stroke.
ANGLE = "M32 13.6L11 50H53"
# Earlier marks this one replaces: the two-triangle mark and the C1a dial "g".
OLD_MARKS = ("M32 8 L32 52", "M43 11v31")

SURFACES = [
    "dashboard/src/components/ds/Mark.tsx",
    "dashboard/src/app/icon.svg",
    "overrides/partials/logo.html",
    "docs/assets/gnomon-mark.svg",
    ".github/assets/gnomon-mark-light.svg",
    ".github/assets/gnomon-mark-dark.svg",
    "gnomon/output/profile/brand.py",
]
FAVICONS = ["dashboard/src/app/icon.svg", "docs/assets/gnomon-mark.svg"]
# Archived design handoffs and planning notes keep the history as it was.
ARCHIVES = ("docs/design/design-system-v2/", "docs/superpowers/")


def _read(rel: str) -> str:
    path = ROOT / rel
    return path.read_text(encoding="utf-8") if path.is_file() else ""


class BrandMarkTest(unittest.TestCase):
    def test_every_surface_draws_the_angle_mark(self):
        for rel in SURFACES:
            with self.subTest(surface=rel):
                text = _read(rel)
                self.assertIn(READING, text)
                self.assertIn(ANGLE, text)

    def test_no_shipped_file_keeps_an_old_mark(self):
        files = subprocess.run(
            ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.splitlines()
        offenders = []
        for rel in files:
            if rel.startswith(ARCHIVES) or rel == "tests/test_brand_mark.py":
                continue
            try:
                text = (ROOT / rel).read_text(encoding="utf-8")
            except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
                continue
            if any(old in text for old in OLD_MARKS):
                offenders.append(rel)
        self.assertEqual(offenders, [], "files still drawing an old mark")

    def test_favicons_switch_to_the_dark_pair(self):
        for rel in FAVICONS:
            with self.subTest(favicon=rel):
                text = _read(rel)
                self.assertIn("prefers-color-scheme: dark", text)
                self.assertIn("#E3E5E8", text)
                self.assertIn("#F4508A", text)

    def test_readme_files_use_the_light_and_dark_pairs(self):
        light = _read(".github/assets/gnomon-mark-light.svg")
        dark = _read(".github/assets/gnomon-mark-dark.svg")
        self.assertIn("#222831", light)
        self.assertIn("#EE1A64", light)
        self.assertIn("#E3E5E8", dark)
        self.assertIn("#F4508A", dark)



class SharePosterMarkTest(unittest.TestCase):
    """The profile's share card is drawn on a canvas, so it carries the mark as paths, not SVG."""

    def test_poster_draws_the_angle_mark_on_its_light_card(self):
        source = _read("gnomon/output/profile/poster.py")
        self.assertIn(f'new Path2D("{READING}")', source)
        self.assertIn(f'new Path2D("{ANGLE}")', source)
        # The poster is always light, so the reading uses the light accent.
        self.assertIn('"mark_accent": "#EE1A64"', source)
        self.assertNotIn("mark_shadow", source)


if __name__ == "__main__":
    unittest.main()
