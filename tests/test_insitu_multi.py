"""通用多相原位：PhaseSpec 角色、峰窗指标与通用视图（2026-11-17）。"""
import math
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from xrd_toolkit.simulation.insitu_generic import (  # noqa: E402
    GenericBatch, window_stats)
from xrd_toolkit.simulation.phase_set import (  # noqa: E402
    PeakWindow, PhaseSet, ViewConfig, lmfp_phase_set)


def _rows(n=5, *, with_wt=True):
    out = []
    for i in range(1, n + 1):
        f = 0.9 - 0.1 * i
        row = {
            "frame": i, "status": "ok", "rwp": 2.0 + 0.1 * i,
            "rp": 1.6 + 0.05 * i,
            "f_rich": f, "f_poor": 1.0 - f, "f_Al": float("nan"),
            "rich_a": 10.35 - 0.01 * i, "rich_b": 6.02,
            "rich_c": 4.70,
            "poor_a": 9.84 + 0.01 * i, "poor_b": 5.82,
            "poor_c": 4.78,
            "win_0_centroid": 1.36 + 0.005 * i,
            "win_0_area": 100.0 + i, "win_0_height": 20.0 + i,
        }
        if with_wt:
            row.update({"wt_rich": 100.0 * f, "wt_poor": 100.0 * (1.0 - f),
                        "wt_Al": 52.0})
        out.append(row)
    return out


class TestPhaseSet(unittest.TestCase):
    def test_lmfp_preset_roles_and_windows(self):
        pset = lmfp_phase_set()
        self.assertEqual([p.role for p in pset.phases],
                         ["sample", "sample", "reference"])
        self.assertEqual([p.display() for p in pset.phases],
                         ["富锂相", "贫锂相", "Al 参考相"])
        self.assertFalse(pset.phases[2].include_in_fraction)
        self.assertEqual(pset.views.crossover_pair, ("rich", "poor"))
        self.assertEqual(pset.views.peak_windows[0].tth_min, 1.18)

    def test_phase_set_json_roundtrip(self):
        import tempfile
        from xrd_toolkit.simulation.phase_set import (
            load_phase_set, save_phase_set)
        pset = lmfp_phase_set()
        with tempfile.TemporaryDirectory() as tmp:
            path = save_phase_set(pset, Path(tmp) / "lmfp.json")
            got = load_phase_set(path)
        self.assertEqual(got.labels(), pset.labels())
        self.assertEqual([p.role for p in got.phases],
                         [p.role for p in pset.phases])
        self.assertEqual(got.views.shade_phase, "rich")
        self.assertTrue(got.views.show_wt,
                        "LMFP 预设的 wt% 口径要随方案文件走")
        self.assertEqual(got.views.formula_units,
                         {"rich": 4.0, "poor": 4.0})
        self.assertFalse(got.views.show_rp)
        self.assertFalse(got.views.show_status)
        self.assertFalse(got.views.show_legend)
        self.assertEqual(got.views.hidden_phases, ())
        self.assertEqual(got.views.structure_panels, ())
        self.assertEqual(got.views.peak_windows[0].name, "(200) doublet")
        self.assertEqual(got.policy.joint_stage, pset.policy.joint_stage)
        # 2026-11-18：仪器来源与表格列随方案走；装到别的机器上
        # 标样帧路径可能不存在，但模式必须还是 lab6。
        self.assertEqual(got.instrument.mode, "lab6")
        self.assertEqual(got.instrument.lab6_tif,
                         pset.instrument.lab6_tif)
        self.assertEqual(got.adapter, "lmfp")
        self.assertEqual(got.views.table_columns,
                         pset.views.table_columns)
        self.assertIn("f_rich", got.views.table_columns)

    def test_presence_threshold_roundtrip_and_legacy_default(self):
        import tempfile
        from xrd_toolkit.simulation.phase_set import (
            load_phase_set, phase_set_from_dict, phase_set_to_dict,
            save_phase_set)
        pset = lmfp_phase_set()
        self.assertAlmostEqual(pset.views.presence_threshold, 0.20)
        pset.views.presence_threshold = 0.25
        with tempfile.TemporaryDirectory() as tmp:
            got = load_phase_set(save_phase_set(pset, Path(tmp) / "s.json"))
        self.assertAlmostEqual(got.views.presence_threshold, 0.25)
        # 旧方案文件没有 presence_threshold → 默认 20%
        data = phase_set_to_dict(lmfp_phase_set())
        data["views"].pop("presence_threshold")
        old = phase_set_from_dict(data)
        self.assertAlmostEqual(old.views.presence_threshold, 0.20)

    def test_scheme_roundtrip_keeps_every_phase_field(self):
        """对话框时代的损失回归：width_free / cell0 / 尺寸 / 边界不能丢。"""
        import tempfile
        from xrd_toolkit.simulation.phase_set import (
            load_phase_set, save_phase_set)
        pset = lmfp_phase_set()
        with tempfile.TemporaryDirectory() as tmp:
            got = load_phase_set(save_phase_set(pset, Path(tmp) / "s.json"))
        rich, poor, al = got.phases
        self.assertFalse(rich.width_free, "rich 的 width_free=False 是金标准口径")
        self.assertAlmostEqual(rich.size_um, 0.093, places=6)
        self.assertAlmostEqual(poor.b_iso, 0.5, places=6)
        self.assertEqual(al.cell0, (4.061, 4.061, 4.061))
        self.assertEqual(al.intensity, "lebail")
        self.assertFalse(al.include_in_fraction)
        self.assertEqual(rich.cell_bounds["a"],
                         pset.phases[0].cell_bounds["a"])
        self.assertEqual([p.color for p in got.phases],
                         [p.color for p in pset.phases])
        self.assertEqual(rich.plot_name, "Li-rich phase")

    def test_v1_scheme_file_gets_defaults(self):
        """v1 旧方案没有 instrument/table_columns，读取补默认值。"""
        import json
        import tempfile
        from xrd_toolkit.simulation.phase_set import (
            load_phase_set, phase_set_to_dict, save_phase_set)
        data = phase_set_to_dict(lmfp_phase_set())
        data["version"] = 1
        data.pop("instrument", None)
        data["views"].pop("table_columns", None)
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "v1.json"
            old.write_text(json.dumps(data, ensure_ascii=False),
                           encoding="utf-8")
            got = load_phase_set(old)
            new = save_phase_set(lmfp_phase_set(), Path(tmp) / "v2.json")
            written = json.loads(new.read_text(encoding="utf-8"))
        self.assertEqual(got.instrument.mode, "baseline")
        self.assertEqual(got.views.table_columns, ())
        self.assertEqual(written["version"], 2)
        self.assertIn("instrument", written)

    def test_generic_batch_uses_phase_set(self):
        pset = lmfp_phase_set()
        batch = GenericBatch([], {}, 1.0, phase_set=pset)
        self.assertEqual(batch._main_phase().label, "rich")
        self.assertEqual(batch.seed["Al"], (4.061, 4.061, 4.061))


class TestWindowStats(unittest.TestCase):
    def test_gaussian_centroid(self):
        t = np.linspace(1.0, 2.0, 1000)
        y = 100.0 + 50.0 * np.exp(-((t - 1.4) / 0.02) ** 2)
        area, centroid, height = window_stats(
            t, y, PeakWindow("p", 1.3, 1.5,
                             side_lo=(1.30, 1.35), side_hi=(1.45, 1.50)))
        self.assertAlmostEqual(centroid, 1.4, delta=1e-3)
        self.assertGreater(area, 0)
        self.assertGreater(height, 40)


class TestMultiViews(unittest.TestCase):
    def _draw(self, fn):
        from matplotlib.figure import Figure
        fig = Figure(figsize=(6, 4))
        fn(fig, _rows(), lmfp_phase_set())
        self.assertGreaterEqual(len(fig.axes), 4)

    def test_trends(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_trends)
        self._draw(draw_multi_trends)

    def test_summary(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_summary)
        self._draw(draw_multi_summary)

    def test_window_tracker(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_window_tracker)
        self._draw(draw_window_tracker)


class TestFractionMode(unittest.TestCase):
    """f / wt% 口径、存在条带与参考相小面板（2026-12-12）。"""

    @staticmethod
    def _fig(fn, rows, pset):
        from matplotlib.figure import Figure
        fig = Figure(figsize=(7, 5))
        fn(fig, rows, pset)
        return fig

    def test_trends_wt_mode_axis_and_legend(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_trends)
        pset = lmfp_phase_set()
        pset.views.show_legend = True
        fig = self._fig(draw_multi_trends, _rows(), pset)
        ax = fig.axes[0]
        self.assertEqual(ax.get_ylim(), (0.0, 100.0))
        self.assertIn("weight fraction", ax.get_ylabel())
        self.assertIn("wt%", ax.get_title())
        # 2026-12-12：全图一个共享图例，不再塞在每个面板里
        self.assertIsNone(ax.get_legend())
        texts = [t.get_text() for t in fig.legends[0].get_texts()]
        self.assertTrue(any("Li-rich" in text for text in texts), texts)

    def test_missing_wt_falls_back_to_f(self):
        """旧数据/测试行没有 wt：即使方案 show_wt=True 也整幅退回 f。"""
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_trends)
        pset = lmfp_phase_set()
        self.assertTrue(pset.views.show_wt)
        pset.views.show_legend = True
        fig = self._fig(draw_multi_trends, _rows(with_wt=False), pset)
        ax = fig.axes[0]
        self.assertEqual(ax.get_ylim(), (0.0, 1.0))
        self.assertEqual(ax.get_ylabel(), "relative fraction")
        texts = [t.get_text() for t in fig.legends[0].get_texts()]
        self.assertTrue(any("Li-rich" in text for text in texts), texts)

    def test_summary_wt_mode_has_no_esd_band(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_summary)
        rows = _rows()
        for row in rows:
            row["f_rich_esd"] = 0.01
            row["f_poor_esd"] = 0.01
        fig = self._fig(draw_multi_summary, rows, lmfp_phase_set())
        ax = fig.axes[0]
        self.assertEqual(ax.get_ylim(), (-2.0, 102.0))
        self.assertFalse(ax.collections,
                         "wt 没有 esd，不应再画 f 的误差带")

    def test_phase_presence_runs_and_strip(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_summary, phase_presence_runs)
        rows = _rows()
        for row in rows:
            row["wt_poor"] = 2.0
        rows[1]["wt_poor"] = 25.0
        rows[2]["wt_poor"] = 28.0
        self.assertEqual(phase_presence_runs(rows, "poor", use_wt=True),
                         [(2, 3)])
        fig = self._fig(draw_multi_summary, rows, lmfp_phase_set())
        strip = next(ax for ax in fig.axes
                     if ax.get_label() == "phase-presence")
        # rich 全程 1 块 + poor 第 2–3 帧 1 块；broken_barh 进 collections
        self.assertEqual(len(strip.collections), 2)

    def test_compact_canvas_margins_and_row_gap_adapt_to_small_size(self):
        """小画布加大左留白和行间距，避免条带相名被裁/上下标题叠字。"""
        from matplotlib.figure import Figure
        from xrd_toolkit.simulation.insitu_multi_plots import (
            _left_margin, _row_hspace)
        fig = Figure(figsize=(6.2, 3.6))
        self.assertGreater(_left_margin(fig), 0.10)
        self.assertGreaterEqual(_row_hspace(fig, compact=True), 0.85)
        self.assertAlmostEqual(_row_hspace(fig, compact=False), 0.42)

    def test_presence_threshold_is_configurable(self):
        """存在阈值可调，条带标题/脚注跟着变（2026-12-21）。"""
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_summary, phase_presence_runs)
        rows = _rows()
        self.assertEqual(
            phase_presence_runs(rows, "poor", use_wt=True,
                                threshold=0.55), [(5, 5)])
        pset = lmfp_phase_set()
        pset.views.presence_threshold = 0.55
        fig = self._fig(draw_multi_summary, rows, pset)
        strip = next(ax for ax in fig.axes
                     if ax.get_label() == "phase-presence")
        self.assertIn("≥ 55%", strip.get_title(loc="left"))
        # rich 帧 1–3 达到 55%（80/70/60），poor 只有第 5 帧（60%）
        self.assertEqual(len(strip.collections), 2)
        self.assertTrue(any("≥55%" in text.get_text()
                            for text in fig.texts))

    def test_summary_reference_panel(self):
        """参考相 wt 单独一条小面板，不混进样品分数轴。"""
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_summary)
        fig = self._fig(draw_multi_summary, _rows(), lmfp_phase_set())
        ref = next(ax for ax in fig.axes
                   if ax.get_label() == "reference-wt")
        self.assertEqual(len(ref.lines), 1)
        self.assertIn("reference", ref.get_title())
        self.assertIn("excluded", ref.get_title())

    def test_reference_panel_absent_without_wt(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_summary)
        rows = _rows()
        for row in rows:
            row.pop("wt_Al")
        fig = self._fig(draw_multi_summary, rows, lmfp_phase_set())
        self.assertFalse(any(ax.get_label() == "reference-wt"
                             for ax in fig.axes))

    def test_summary_plots_rp_and_qc_row(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_summary)
        rows = _rows()
        rows[1]["qc_flag"] = "hot_pixel"
        pset = lmfp_phase_set()
        pset.views.show_rp = True       # 默认简洁：Rp 要显式打开
        pset.views.show_status = True
        fig = self._fig(draw_multi_summary, rows, pset)
        labels = [line.get_label() for line in fig.axes[3].lines]
        self.assertIn("Rp", labels)
        self.assertIn("Rwp", labels)
        strip = next(ax for ax in fig.axes
                     if ax.get_label() == "phase-presence")
        self.assertEqual(strip.get_yticklabels()[0].get_text(), "qc")
        # qc 1 块 + rich 全程 1 块 + poor 全程 1 块
        self.assertEqual(len(strip.collections), 3)
        self.assertTrue(any("QC" in text.get_text() for text in fig.texts))


class TestStructureView(unittest.TestCase):
    """结构演化：V、V/Z 与 Z 覆盖（2026-12-12）。"""

    @staticmethod
    def _fig(rows, pset):
        from matplotlib.figure import Figure
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_structure)
        fig = Figure(figsize=(8, 4))
        draw_multi_structure(fig, rows, pset)
        return fig

    def test_lmfp_structure_panels_and_z_override(self):
        pset = lmfp_phase_set()
        fig = self._fig(_rows(), pset)
        axes = {ax.get_label(): ax for ax in fig.axes
                if ax.get_label()}
        self.assertEqual(set(axes), {"structure-a", "structure-c",
                                     "structure-vol", "structure-vz"})
        vz = axes["structure-vz"]
        self.assertIn("V/Z", vz.get_ylabel())
        texts = [t.get_text() for t in vz.get_legend().get_texts()]
        self.assertTrue(all("Z=4" in text for text in texts), texts)
        # 第一帧 rich：10.34 × 6.02 × 4.70 / 4
        expected = (10.35 - 0.01) * 6.02 * 4.70 / 4.0
        rich_line = next(line for line in vz.lines
                         if "Z=4" in line.get_label())
        self.assertAlmostEqual(float(rich_line.get_ydata()[0]),
                               expected, places=3)

    def test_structure_uses_cif_z_without_override(self):
        pset = lmfp_phase_set()
        pset.views.formula_units = {}
        fig = self._fig(_rows(), pset)
        vz = next(ax for ax in fig.axes
                  if ax.get_label() == "structure-vz")
        texts = [t.get_text() for t in vz.get_legend().get_texts()]
        self.assertTrue(all("Z=1" in text for text in texts), texts)

    def test_phase_volume_series_propagates_esd(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            phase_volume_series)
        pset = lmfp_phase_set()
        rows = _rows()
        for row in rows:
            row["rich_a_esd"] = 0.01
            row["rich_b_esd"] = 0.01
            row["rich_c_esd"] = 0.01
        info = phase_volume_series(rows, pset, pset.phases[0])
        vol = (10.35 - 0.01) * 6.02 * 4.70
        self.assertAlmostEqual(float(info["vol"][0]), vol, places=4)
        expected = vol * math.sqrt((0.01 / 10.34) ** 2
                                   + (0.01 / 6.02) ** 2
                                   + (0.01 / 4.70) ** 2)
        self.assertAlmostEqual(float(info["vol_esd"][0]), expected,
                               places=6)
        self.assertEqual(info["z"], 4.0)

    def test_structure_vz_error_bars_even_for_single_frame(self):
        """V/Z 面板画误差棒：单帧/小误差时不能退化成普通折线（2026-12-21）。"""
        from matplotlib.container import ErrorbarContainer
        from matplotlib.figure import Figure
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_structure)
        pset = lmfp_phase_set()
        rows = _rows(n=1)
        for row in rows:
            for phase in ("rich", "poor"):
                for axis in "abc":
                    row[f"{phase}_{axis}_esd"] = 0.01
        fig = Figure(figsize=(8, 4))
        draw_multi_structure(fig, rows, pset)
        vz = next(ax for ax in fig.axes
                  if ax.get_label() == "structure-vz")
        errbars = [item for item in vz.containers
                   if isinstance(item, ErrorbarContainer)]
        self.assertEqual(len(errbars), 2)
        self.assertTrue(any(len(item.lines[2]) for item in errbars))


class TestDisplayOptions(unittest.TestCase):
    """默认简洁 + 显示开关（2026-12-12）。"""

    @staticmethod
    def _fig(fn, rows, pset, size=(8, 5)):
        from matplotlib.figure import Figure
        fig = Figure(figsize=size)
        fn(fig, rows, pset)
        return fig

    def test_clean_defaults_hide_rp_and_status(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_trends)
        fig = self._fig(draw_multi_trends, _rows(), lmfp_phase_set())
        labels = [line.get_label() for line in fig.axes[3].lines]
        self.assertNotIn("Rp", labels)
        # ok 帧不再重复画状态点；默认也不画异常标记
        self.assertEqual(len([x for x in labels if x in
                              ("ok", "ok_soft", "cell_jump")]), 0)
        self.assertEqual(len(fig.legends), 0)
        self.assertIsNone(fig.axes[0].get_legend())

    def test_show_legend_flag(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_trends)
        pset = lmfp_phase_set()
        pset.views.show_legend = True
        fig = self._fig(draw_multi_trends, _rows(), pset)
        self.assertEqual(len(fig.legends), 1)

    def test_show_rp_adds_curve(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_summary)
        pset = lmfp_phase_set()
        pset.views.show_rp = True
        fig = self._fig(draw_multi_summary, _rows(), pset)
        labels = [line.get_label() for line in fig.axes[3].lines]
        self.assertIn("Rp", labels)

    def test_hidden_phase_not_drawn(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_structure, draw_multi_trends)
        pset = lmfp_phase_set()
        pset.views.hidden_phases = ("poor",)
        pset.views.show_legend = True
        trends = self._fig(draw_multi_trends, _rows(), pset)
        texts = [t.get_text() for t in trends.legends[0].get_texts()]
        self.assertEqual(texts, ["Li-rich phase"])
        structure = self._fig(draw_multi_structure, _rows(), pset)
        vz = next(ax for ax in structure.axes
                  if ax.get_label() == "structure-vz")
        labeled = [line for line in vz.lines
                   if line.get_label()
                   and not line.get_label().startswith("_")]
        self.assertEqual(len(labeled), 1)

    def test_presence_off_removes_strip(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_trends)
        pset = lmfp_phase_set()
        pset.views.show_presence = False
        fig = self._fig(draw_multi_trends, _rows(), pset)
        self.assertEqual(len(fig.axes), 4)
        self.assertFalse(any(ax.get_label() == "phase-presence"
                             for ax in fig.axes))

    def test_structure_panels_subset(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_structure)
        pset = lmfp_phase_set()
        pset.views.structure_panels = ("vol", "vz")
        fig = self._fig(draw_multi_structure, _rows(), pset)
        labels = [ax.get_label() for ax in fig.axes if ax.get_label()]
        self.assertEqual(labels, ["structure-vol", "structure-vz"])


if __name__ == "__main__":
    unittest.main()
