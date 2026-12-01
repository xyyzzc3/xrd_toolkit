"""绘图白边收窄（2026-11-16 用户："校准和掩膜的图可以再大一点"）。"""
import sys
import unittest
from pathlib import Path

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from xrd_toolkit.gui.figure_layout import compact_margins  # noqa: E402


class TestCompactMargins(unittest.TestCase):
    def _fig(self, w=8.0, h=6.0, dpi=100):
        fig = Figure(figsize=(w, h), dpi=dpi)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)
        fig.canvas.draw()
        return fig, ax

    def test_margins_are_smaller_than_matplotlib_defaults(self):
        fig, ax = self._fig()
        compact_margins(fig)
        fig.canvas.draw()
        x, y, w, h = ax.get_position().bounds
        # matplotlib 默认 left 0.125 / right 0.9 / bottom 0.11 / top 0.88
        self.assertLess(x, 0.125)
        self.assertGreater(x + w, 0.9)
        self.assertLess(y, 0.11)
        self.assertGreater(y + h, 0.88)

    def test_bigger_canvas_gets_smaller_fractional_margin(self):
        small, _ = self._fig(4.0, 3.0)
        large, _ = self._fig(16.0, 12.0)
        compact_margins(small)
        compact_margins(large)
        self.assertLess(large.subplotpars.left, small.subplotpars.left)

    def test_small_canvas_never_crops_to_zero(self):
        fig, ax = self._fig(1.0, 1.0)
        compact_margins(fig)
        self.assertGreaterEqual(fig.subplotpars.left, 0.05)
        self.assertGreaterEqual(fig.subplotpars.bottom, 0.04)
        self.assertLessEqual(fig.subplotpars.right, 0.99)

    def test_margins_scale_with_figure_dpi(self):
        """Retina：dpi 翻倍时边距在设备像素上翻倍，比例不变。

        2026-12-01 掩膜 1D 的 counts/2θ 在 Retina 上被裁——像素参数
        被当成了设备像素，物理尺寸只有设计值的一半。
        """
        fig100, _ = self._fig()
        fig200, _ = self._fig(dpi=200)
        compact_margins(fig100, left_px=60, bottom_px=44)
        compact_margins(fig200, left_px=60, bottom_px=44)
        self.assertAlmostEqual(fig100.subplotpars.left,
                               fig200.subplotpars.left, places=6)
        self.assertAlmostEqual(fig100.subplotpars.bottom,
                               fig200.subplotpars.bottom, places=6)
        # 8×6 in：100 dpi = 800×600，200 dpi = 1600×1200
        self.assertAlmostEqual(fig200.subplotpars.left * 1600.0,
                               2 * (fig100.subplotpars.left * 800.0),
                               places=6)
        self.assertAlmostEqual(fig200.subplotpars.bottom * 1200.0,
                               2 * (fig100.subplotpars.bottom * 600.0),
                               places=6)


if __name__ == "__main__":
    unittest.main()
