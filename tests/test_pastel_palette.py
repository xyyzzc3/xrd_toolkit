"""多套固定浅色色板（2026-12-30 用户："子刊配色是很多种配色方案，不是
混合成一种"）：浅色淡粉紫 / 柔雾六色 / 冰蓝薄荷 / 浅蓝柔粉 / 晴空淡紫
各自独立可选；名称保持通用描述、不出现期刊或软件名。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from xrd_toolkit.gui.plot import colors as c  # noqa: E402


class TestFixedLightPalettes(unittest.TestCase):
    def test_multiple_fixed_palettes_registered(self):
        names = ("浅色淡粉紫", "柔雾六色", "冰蓝薄荷", "浅蓝柔粉", "晴空淡紫")
        for name in names:
            self.assertIn(name, c._GRADIENT_FAMILY_ORDER)
            self.assertEqual(c._family_label(name), name)
            self.assertIn(name, c.PLOT_CMAP_CHOICES)
            self.assertGreaterEqual(len(c._FIXED_PALETTES[name]), 5)
        # 每套色板互相独立（不同色值集合）
        sets = [set(c._FIXED_PALETTES[n]) for n in names]
        for i in range(len(sets)):
            for j in range(i + 1, len(sets)):
                self.assertNotEqual(sets[i], sets[j], f"{names[i]} / {names[j]}")
        # 原有渐变/经典色不变
        self.assertEqual(c._family_label("蓝"), "蓝色渐变")
        self.assertEqual(c._family_label("经典色"), "经典色")
        self.assertEqual(c._gradient_color("蓝", 0, 1), "#2a78d6")
        self.assertEqual(c._gradient_color("经典色", 0, 1), "#0072B2")

    def test_each_palette_sequence_and_over_cycle(self):
        for name in c._FIXED_PALETTE_ORDER:
            colors = c._FIXED_PALETTES[name]
            self.assertEqual(c._gradient_color(name, 0, 1), colors[0])
            got = [c._gradient_color(name, i, len(colors))
                   for i in range(len(colors))]
            self.assertEqual(got, list(colors), name)
            # 超过色数：下一条不同色（进入柔和轮换），不重复原色
            ninth = c._gradient_color(name, len(colors), len(colors) + 1)
            self.assertNotEqual(ninth, colors[0], name)
            # 越界防御仍落在色板内
            self.assertIn(
                c._gradient_color(name, 999, len(colors)), colors)
            # 81 条：不能在轮换中被压成黑色
            for hx in [c._gradient_color(name, i, 81)
                       for i in range(81)]:
                rgb = [int(hx[j:j + 2], 16) for j in (1, 3, 5)]
                self.assertGreater(max(rgb), 85, f"{name}: {hx} 压得太黑")

    def test_fixed_palette_colormaps(self):
        self.assertEqual(c.PLOT_CMAP_CHOICES[:5],
                         ("magma", "viridis", "plasma", "inferno", "gray"))
        for name in c._FIXED_PALETTE_ORDER:
            cmap = c._resolve_cmap(name)
            self.assertNotEqual(cmap, name, "固定色板应生成连续色图")
            # 两端亮度：低值（开头）比高值（结尾）浅，确保热图强弱可分
            low = sum(cmap(0.0)[:3])
            high = sum(cmap(1.0)[:3])
            self.assertGreater(low, high, name)
        self.assertEqual(c._resolve_cmap("magma"), "magma")
        self.assertEqual(c._resolve_cmap("浅色淡粉紫").name,
                         "soft_pink_purple")


if __name__ == "__main__":
    unittest.main()
