"""浅色淡粉紫配色（2026-12-27 用户确认）：新色系与连续色图。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from xrd_toolkit.gui.plot import colors as c  # noqa: E402


class TestSubjournalPalette(unittest.TestCase):
    def test_fixed_family_registered_and_default_unchanged(self):
        self.assertIn("浅色淡粉紫", c._GRADIENT_FAMILY_ORDER)
        self.assertEqual(c._family_label("浅色淡粉紫"), "浅色淡粉紫")
        self.assertEqual(c._family_label("蓝"), "蓝色渐变")
        self.assertEqual(c._family_label("经典色"), "经典色")
        self.assertEqual(c._gradient_color("蓝", 0, 1), "#2a78d6")
        self.assertEqual(c._gradient_color("经典色", 0, 1), "#0072B2")
        self.assertEqual(c._gradient_color("浅色淡粉紫", 0, 1), "#8866B8")

    def test_pastel_sequence_and_over_cycle(self):
        got = [c._gradient_color("浅色淡粉紫", i, 8) for i in range(8)]
        self.assertEqual(got, list(c._PASTEL_COLORS))
        # 超过 8 条：第 9 条与第 1 条不同（进入浅/深轮换），不重复
        ninth = c._gradient_color("浅色淡粉紫", 8, 9)
        self.assertNotEqual(ninth, c._PASTEL_COLORS[0])
        # 越界防御
        self.assertIn(c._gradient_color("浅色淡粉紫", 99, 8),
                      c._PASTEL_COLORS)

    def test_over_cycle_does_not_turn_black(self):
        # 81 条曲线：以前每 8 条压暗到 48%，大半接近黑色；现在都应保持
        # 淡粉紫的柔和亮度（最暗通道仍明显高于黑色）
        swatches = [c._gradient_color("浅色淡粉紫", i, 81)
                    for i in range(81)]
        self.assertEqual(len(set(swatches)) > 8, True)
        for hx in swatches:
            rgb = [int(hx[j:j + 2], 16) for j in (1, 3, 5)]
            self.assertGreater(max(rgb), 90, f"{hx} 压得太黑")
            self.assertGreater(sum(rgb) / 3.0, 75, f"{hx} 亮度太低")

    def test_pastel_colormap(self):
        self.assertEqual(c.PLOT_CMAP_CHOICES[-1], "浅色淡粉紫")
        self.assertEqual(c._resolve_cmap("magma"), "magma")
        cmap = c._resolve_cmap("浅色淡粉紫")
        self.assertEqual(cmap.name, "soft_pink_purple")
        # 两端亮度递增（低→高）确保热图强弱可分
        low = sum(cmap(0.0)[:3])
        high = sum(cmap(1.0)[:3])
        self.assertGreater(low, high)


if __name__ == "__main__":
    unittest.main()
