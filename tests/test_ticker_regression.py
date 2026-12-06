"""Regression guard for the HyperFrames ticker; no network or video needed."""
import re
import unittest
from pathlib import Path

class TestTickerRegression(unittest.TestCase):
    def test_ticker_uses_transform_at_readable_speed(self):
        source = (Path(__file__).resolve().parents[1] / "hyperframes/compor.py").read_text(encoding="utf-8")
        block = source.split('var trilho = document.getElementById("tk-trilho");', 1)[1].split("// 9)", 1)[0]
        self.assertRegex(block, r"tickerMaxPxPorSegundo\s*=\s*30\b")
        motion = re.search(r"tl\.fromTo\(trilho,[^\n]+", block)
        self.assertIsNotNone(motion)
        tween = motion.group()
        self.assertRegex(tween, r"\bx:\s*0")
        self.assertRegex(tween, r"\bx:\s*-tickerDistancia")
        self.assertNotRegex(tween, r"\b(left|top|roundProps|snap)\s*:")
        self.assertIn('ease: "none"', tween)
        self.assertIn("duration: tickerDistancia / tickerMaxPxPorSegundo", tween)

if __name__ == "__main__":
    unittest.main()
