"""子刊粉紫配色（2026-12-27 用户确认）：新色系与连续色图。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from xrd_toolkit.gui.plot import colors as c  # noqa: E402


class TestSubjournalPalette(unittest.TestCase):
    def test_fixed_family_registered_and_default_unchanged(self):
        self.assertIn("子刊粉紫", c._GRADIENT_FAMILY_ORDER)
        self.assertEqual(c._family_label("子刊粉紫"), "子刊粉紫")
        self.assertEqual(c._family_label("蓝"), "蓝色渐变")
        self.assertEqual(c._family_label("经典色"), "经典色")
        self.assertEqual(c._gradient_color("蓝", 0, 1), "#2a78d6")
        self.assertEqual(c._gradient_color("经典色", 0, 1), "#0072B2")
        self.assertEqual(c._gradient_color("子刊粉紫", 0, 1), "#8866B8")

    def test_subjournal_sequence_and_over_cycle(self):
        got = [c._gradient_color("子刊粉紫", i, 8) for i in range(8)]
        self.assertEqual(got, list(c._SUBJOURNAL_COLORS))
        # 超过 8 条：第 9 条与第 1 条不同（压暗一档），不重复
        ninth = c._gradient_color("子刊粉紫", 8, 9)
        self.assertNotEqual(ninth, c._SUBJOURNAL_COLORS[0])
        # 越界防御
        self.assertIn(c._gradient_color("子刊粉紫", 99, 8),
                      c._SUBJOURNAL_COLORS)

    def test_subjournal_colormap(self):
        self.assertEqual(c.PLOT_CMAP_CHOICES[-1], "子刊粉紫")
        self.assertEqual(c._resolve_cmap("magma"), "magma")
        cmap = c._resolve_cmap("子刊粉紫")
        self.assertEqual(cmap.name, "subjournal_pink")
        # 两端亮度递增（低→高）确保热图强弱可分
        low = sum(cmap(0.0)[:3])
        high = sum(cmap(1.0)[:3])
        self.assertGreater(low, high)


if __name__ == "__main__":
    unittest.main()
