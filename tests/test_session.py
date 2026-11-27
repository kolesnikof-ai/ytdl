import unittest
from pathlib import Path

from ytdl import __version__
from ytdl.session import source_banner

ROOT = Path(__file__).resolve().parents[1]


def _rows(parts: list[tuple[str, str]]) -> list[str]:
    text = "".join(piece for _, piece in parts)
    return [line for line in text.split("\n") if line]


class SourceBannerTests(unittest.TestCase):
    def test_padding_stays_even_when_the_version_grows(self) -> None:
        for version in ("0.1.0", "0.10.0"):
            lines = _rows(source_banner(version))
            self.assertEqual(len(lines), 3)
            self.assertEqual(len(set(map(len, lines))), 1)
            inner = lines[1][1:-1]
            self.assertEqual(inner, f" YTDL | {version} ")
            self.assertEqual(inner[0], " ")
            self.assertEqual(inner[-1], " ")
            self.assertNotEqual(inner[1], " ")
            self.assertNotEqual(inner[-2], " ")
            self.assertEqual(lines[0], "╭" + "─" * len(inner) + "╮")
            self.assertEqual(lines[2], "╰" + "─" * len(inner) + "╯")
            self.assertIn("YTDL", lines[1])
            self.assertIn(" | ", lines[1])
            self.assertIn(version, lines[1])

    def test_name_and_version_use_separate_styles(self) -> None:
        parts = source_banner("0.1.0")
        styled = {text: style for style, text in parts}
        self.assertEqual(styled["YTDL"], "class:app_name")
        self.assertEqual(styled[" | 0.1.0"], "class:app_version")
        self.assertTrue(all(style == "class:app_border" for style, text in parts if "╭" in text or "╰" in text))

    def test_readmes_state_the_package_version(self) -> None:
        english = (ROOT / "README.md").read_text(encoding="utf-8")
        russian = (ROOT / "README.ru.md").read_text(encoding="utf-8")
        self.assertIn(f"Version {__version__}", english)
        self.assertIn(f"Версия {__version__}", russian)
