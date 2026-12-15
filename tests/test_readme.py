"""The README's logo: the phone view's own logo on dark themes, and
docs/logo-light.svg, the same drawing with its white in GitHub's text color,
on light ones, where white would vanish."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LOGO = REPO / "scout" / "phoneview" / "static" / "logo.svg"
LIGHT = REPO / "docs" / "logo-light.svg"


def drawing(svg: str) -> str:
    """The SVG without its comment, its white in GitHub's text color."""
    return re.sub(r"<!--.*?-->", "", svg).replace('fill="#ffffff"', 'fill="#1f2328"')


class ReadmeLogoTest(unittest.TestCase):
    def test_the_light_logo_is_the_phone_view_logo_in_dark_ink(self):
        light = LIGHT.read_text()
        self.assertEqual(drawing(light), drawing(LOGO.read_text()))
        self.assertNotIn('fill="#ffffff"', light)

    def test_the_readme_shows_each_logo_for_its_theme(self):
        readme = (REPO / "README.md").read_text()
        self.assertIn('<source media="(prefers-color-scheme: dark)" srcset="scout/phoneview/static/logo.svg">', readme)
        self.assertIn('<img src="docs/logo-light.svg"', readme)


if __name__ == "__main__":
    unittest.main()
