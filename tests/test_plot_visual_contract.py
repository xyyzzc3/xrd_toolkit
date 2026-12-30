"""顶刊风绘图基线门禁（2026-12-30）：样式参数 + 不裁切/白底冒烟。

不是逐像素 golden（跨平台字体/抗锯齿会抖），而是钉住“肉眼可见的样式
契约”：字体/字号/轴线/刻度/图例/线宽、所有文字落在画布内、导出白底。
改默认样式后如果这里红了，说明不是局部调整而是整体观感被改到了。
"""
import io
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import numpy as np  # noqa: E402
import matplotlib as mpl  # noqa: E402
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.image import imread  # noqa: E402

from xrd_toolkit.simulation import plot_style  # noqa: E402


class TestPublicationStyleContract(unittest.TestCase):
    def test_rcparams_publication_baseline(self):
        plot_style.apply_plot_style()
        fams = list(mpl.rcParams["font.family"])
        self.assertEqual(fams[0], "Arial")
        self.assertIn("DejaVu Sans", fams)
        self.assertIn("PingFang SC" if sys.platform == "darwin"
                      else "Microsoft YaHei", fams)
        self.assertAlmostEqual(mpl.rcParams["axes.labelsize"], 9.5)
        self.assertAlmostEqual(mpl.rcParams["axes.titlesize"], 10.5)
        self.assertAlmostEqual(mpl.rcParams["xtick.labelsize"], 8.5)
        self.assertAlmostEqual(mpl.rcParams["ytick.labelsize"], 8.5)
        self.assertAlmostEqual(mpl.rcParams["legend.fontsize"], 8.5)
        self.assertAlmostEqual(mpl.rcParams["lines.linewidth"], 1.25)
        self.assertFalse(bool(mpl.rcParams["axes.spines.top"]))
        self.assertFalse(bool(mpl.rcParams["axes.spines.right"]))
        self.assertFalse(bool(mpl.rcParams["legend.frameon"]))
        self.assertFalse(bool(mpl.rcParams["axes.grid"]))
        self.assertEqual(mpl.rcParams["xtick.direction"], "out")
        self.assertEqual(mpl.rcParams["ytick.direction"], "out")
        self.assertEqual(int(mpl.rcParams["pdf.fonttype"]), 42)
        self.assertEqual(int(mpl.rcParams["ps.fonttype"]), 42)

    def test_default_figure_clean_axes_frameless_legend_and_no_clipping(self):
        plot_style.apply_plot_style()
        fig = Figure(figsize=(5.0, 3.2))
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)
        x = np.linspace(0.0, 10.0, 100)
        ax.plot(x, np.sin(x), label="Sample")
        ax.set_title("Sample · pattern measurement")
        ax.set_xlabel("2θ (°)")
        ax.set_ylabel("Intensity (a.u.)")
        ax.legend(loc="upper right")
        fig.tight_layout()
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        # 默认非框图例 + 只留左/下轴线 + 无网格
        legend = ax.get_legend()
        self.assertIsNotNone(legend)
        self.assertFalse(legend.get_frame_on())
        self.assertFalse(ax.spines["top"].get_visible())
        self.assertFalse(ax.spines["right"].get_visible())
        self.assertTrue(ax.spines["left"].get_visible())
        self.assertTrue(ax.spines["bottom"].get_visible())
        self.assertFalse(any(g.get_visible() for g in ax.get_xgridlines()))
        self.assertAlmostEqual(ax.lines[0].get_linewidth(), 1.25)
        # 文字不被画布边缘裁掉（标题/轴标签/刻度/图例都算）
        texts = [ax.title, ax.xaxis.label, ax.yaxis.label]
        xlo, xhi = ax.get_xlim()
        ylo, yhi = ax.get_ylim()
        texts += [lab for tick, lab in zip(ax.get_xticks(),
                                           ax.get_xticklabels())
                  if xlo <= tick <= xhi]
        texts += [lab for tick, lab in zip(ax.get_yticks(),
                                           ax.get_yticklabels())
                  if ylo <= tick <= yhi]
        texts += list(legend.get_texts())
        w, h = float(fig.bbox.width), float(fig.bbox.height)
        for text in texts:
            if not str(text.get_text() or "").strip():
                continue
            bb = text.get_window_extent(renderer)
            self.assertGreaterEqual(bb.x0, -1.0, text.get_text())
            self.assertGreaterEqual(bb.y0, -1.0, text.get_text())
            self.assertLessEqual(bb.x1, w + 1.0, text.get_text())
            self.assertLessEqual(bb.y1, h + 1.0, text.get_text())
        # 导出白底 + 有深色墨迹（不是一张空图）
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=100)
        buf.seek(0)
        img = np.asarray(imread(buf))[..., :3]
        self.assertGreater(float(img[0, 0].min()), 0.95)
        self.assertLess(float(img.min()), 0.45)


if __name__ == "__main__":
    unittest.main()
