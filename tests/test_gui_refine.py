"""精修工作台的窗口级测试（2026-10-30）。

覆盖三件事：
  1. [精修] 的进出：收起参数/日志坞、按钮两副面孔、退出恢复；
  2. 三种工作台互斥：精修 ↔ 掩膜 ↔ 校准，点分析入口也退出精修；
  3. 真拟合链路：合成 LaB₆ 曲线 → [开始精修] → 结果表/报告/Rwp。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT), str(ROOT / "tests")]

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from unittest import mock  # noqa: E402

try:
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403
except ModuleNotFoundError:  # 直接运行本文件
    from tests import _gui_integration_support as _support
    from tests._gui_integration_support import *  # noqa: F401,F403

from xrd_toolkit.gui import app as gui_app  # noqa: E402
from xrd_toolkit.gui import refine_workbench as refine_mod  # noqa: E402
from xrd_toolkit.simulation import b_iso_from_cif, load_structure  # noqa: E402
from xrd_toolkit.simulation.gsas_profile import (  # noqa: E402
    simulate_pattern_gsas)

LAB6_CIF = ROOT / "data" / "phase_library" / "LaB6.cif"
AL_CIF = ROOT / "data" / "phase_library" / "Al_fcc.cif"


def setUpModule():
    _support.setUpModule()


def _synth(path, geom, npt):
    """用仓库自带的 LaB₆ CIF 合成一条 1D 曲线（λ 跟随当前几何）。"""
    structure = load_structure(str(LAB6_CIF))
    b_iso = b_iso_from_cif(str(LAB6_CIF)) or None
    lam = float(geom["wavelength_m"]) * 1e10
    # 默认实验室内置方案（Cu Kα）用 5–90°；同步辐射保持 1–8°
    rng = (5.0, 90.0) if lam >= 1.0 else (1.0, 8.0)
    tth, y, _peaks, _hex = simulate_pattern_gsas(
        structure, wavelength=lam,
        two_theta_range=rng, step_deg=0.005, b_iso=b_iso,
        normalize=False)
    return tth, y + 50.0


class TestRefineWorkbench(unittest.TestCase):
    def setUp(self):
        self._old_root = _support.stage_cache.CACHE_ROOT
        # 仪器基线落盘（2026-11-05）：每个测试独占临时文件，别把
        # 开发机的真实基线读进测试，也别把测试写的落进仓库。
        self._baseline_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._baseline_tmp.cleanup)
        self._baseline_path = (
            Path(self._baseline_tmp.name) / "instrument_baseline.json")
        self._baseline_env = mock.patch.dict(
            os.environ,
            {"XRD_INSTRUMENT_BASELINE": str(self._baseline_path)})
        self._baseline_env.start()
        self.addCleanup(self._baseline_env.stop)
        self.w = create_window()
        # 本文件的合成曲线是 1–8°、LaB₆ 同步辐射口径：切到同步辐射
        # 几何（场景默认自动跟随，也避免 Cu 5–90° 全谱精修拖慢用例）。
        from xrd_toolkit.gui.panel_state import set_geometry
        set_geometry(self.w, "lmfp1_lab6", silent=True)
        self.w.show()
        QApplication.processEvents()

    def tearDown(self):
        self.w.hide()
        self.w.close()
        QApplication.processEvents()
        _support.stage_cache.point_root(self._old_root)

    def _enter(self):
        self.w.refine_btn.click()
        QApplication.processEvents()
        self.assertTrue(self.w._refine_active, "没进入精修模式")

    def test_bg_window_suggestion_and_curve_memory(self):
        """背景窗口可到 3°；能按峰宽建议，并按曲线记住。"""
        self._enter()
        editor = self.w.refine_editor
        x = np.arange(5.0, 40.0, 0.01)
        y = np.full_like(x, 10.0)
        for pos in (10.0, 15.0, 20.0):
            y += 100.0 * np.exp(
                -4.0 * np.log(2.0) * ((x - pos) / 0.20) ** 2)
        editor.curve_combo.blockSignals(True)
        editor.curve_combo.addItem("synthetic", "synthetic")
        editor.curve_combo.setCurrentIndex(editor.curve_combo.count() - 1)
        editor.curve_combo.blockSignals(False)
        editor._curve_data = lambda: (x, y)
        self.assertLessEqual(editor.bg_window.maximum(), 3.0)
        suggested = editor._suggest_bg_window()
        self.assertIsNotNone(suggested)
        self.assertGreaterEqual(editor.bg_window.value(), 0.2)
        self.assertLessEqual(editor.bg_window.value(), 3.0)
        editor.bg_window.setValue(1.25)
        editor._remember_bg_window()
        editor.bg_window.blockSignals(True)
        editor.bg_window.setValue(0.2)
        editor.bg_window.blockSignals(False)
        editor._restore_bg_window("synthetic")
        self.assertAlmostEqual(editor.bg_window.value(), 1.25)

    def test_width_only_fit_does_not_get_stuck(self):
        """只放开 W 时，U/V 不能留在联合外推值，否则密集峰会卡宽峰。"""
        from pymatgen.core import Lattice, Structure
        from xrd_toolkit.simulation import core
        from xrd_toolkit.simulation.gsas_profile import simulate_pattern_gsas
        base = core.load_structure(
            ROOT / "data" / "structures" / "LiFePO4_olivine.cif")
        a, b, c = base.lattice.abc
        scaled = Structure(
            Lattice.from_parameters(a * 1.005, b * 1.005, c * 1.005,
                                    *base.lattice.angles),
            [site.species for site in base],
            [site.frac_coords for site in base])
        tth, y, _, _ = simulate_pattern_gsas(
            scaled, wavelength=1.5406, two_theta_range=(20.0, 60.0),
            step_deg=0.05, scale=1000.0, w=18.033, size_um=1e5,
            mustrain=0.0)
        y = y + 50.0
        cif = str(ROOT / "data" / "structures" / "LiFePO4_olivine.cif")
        res, _ = refine_mod._fit_worker(
            cif, tth, y, 1.5406, ["zero", "w", "a", "b", "c"],
            False, 1.5, 60)
        self.assertLess(res.rwp, 3.0)
        self.assertLess(res.params["w"], 40.0)

    def test_auto_flat_background_skips_local_knots(self):
        """「仅基线」模式不传 0.25° 局部节点；默认自动基线仍传。"""
        import numpy as np
        from xrd_toolkit import simulation
        self._enter()
        editor = self.w.refine_editor
        self.assertGreaterEqual(editor.bg_combo.findData("auto_flat"), 0,
                                "背景下拉应有「自动基线（仅基线）」")
        sentinel = object()
        captured = {}

        def fake_fit(*_args, **kwargs):
            captured.clear()
            captured.update(kwargs)
            return sentinel

        x = np.linspace(10.0, 100.0, 500)
        y = 100.0 + 20.0 * np.exp(-0.5 * ((x - 40.0) / 0.1) ** 2)
        with mock.patch.object(simulation, "fit_pattern",
                               side_effect=fake_fit):
            got, _ = refine_mod._fit_worker(
                str(LAB6_CIF), x, y, 1.5406, ["zero", "w"], False,
                1.5, 10, bg_mode="auto_flat")
            self.assertIs(got, sentinel)
            self.assertNotIn("background_knots", captured)
            refine_mod._fit_worker(
                str(LAB6_CIF), x, y, 1.5406, ["zero", "w"], False,
                1.5, 10, bg_mode="auto")
            self.assertIn("background_knots", captured)

    def test_bg_window_floor_for_sharp_wide_range(self):
        """宽 2θ + 极尖峰：建议窗口至少有 1.5°，避免峰位背景鼓起。"""
        import numpy as np
        self._enter()
        editor = self.w.refine_editor
        x = np.arange(10.0, 100.0, 0.01)
        y = np.full_like(x, 50.0)
        for pos in (20.0, 35.0, 50.0, 71.0, 85.0):
            y += 500.0 * np.exp(-0.5 * ((x - pos) / 0.02) ** 2)
        editor._curve_data = lambda: (x, y)
        suggested = editor._suggest_bg_window()
        self.assertIsNotNone(suggested)
        self.assertGreaterEqual(editor.bg_window.value(), 1.5)
        # 状态要说明这是“下限”，别让人以为按峰宽永远只会给 1.5
        self.assertIn("下限", editor.status.text())

    def _open_panel(self):
        path = "data/fake_refine.tif"
        with mock.patch.object(gui_plot_spawn, "_compute_integration",
                               side_effect=_synth):
            add_checked(self.w, [path])
            _open_view(self.w, "1D")
            ok = _wait_until(
                lambda: f"1D|{path}" in self.w.plot_docks
                and getattr(self.w.plot_docks[f"1D|{path}"], "last_tth", None)
                is not None, timeout_ms=20000)
        self.assertTrue(ok, "1D 图没算完")
        return self.w.plot_docks[f"1D|{path}"]

    def test_site_parameters_feed_into_free_list(self):
        """2026-11-11：主相原子坐标/占位可以勾选进精修参数。"""
        self._enter()
        editor = self.w.refine_editor
        cif = ROOT / "data" / "phase_library" / "LiFePO4_olivine.cif"
        idx = editor.cif_combo.findData(str(cif))
        self.assertGreaterEqual(idx, 0, "相库里应有 LiFePO4 的 CIF")
        editor.cif_combo.setCurrentIndex(idx)
        editor._show_site_page()          # 结构参数是非模态弹窗（2026-11-18）
        QApplication.processEvents()
        self.assertEqual(editor.site_table.rowCount(), 6,
                         "Pnma LiFePO4 应列出 6 条等效位点")
        # Li 的 4a 是特殊位置：坐标由对称性固定，不给勾
        li_coord = editor._site_rows["Li0"][1]
        self.assertEqual(li_coord.text(), "—")
        self.assertFalse(
            bool(li_coord.flags() & Qt.ItemIsUserCheckable),
            "特殊位置的坐标不许勾")
        editor._site_rows["Fe4"][1].setCheckState(Qt.Checked)
        editor._site_rows["O12"][2].setCheckState(Qt.Checked)
        free = editor._free_params()
        self.assertIn("coord_Fe4", free, "坐标别名应进 free")
        self.assertIn("occ_O12", free, "占位别名应进 free")
        # Le Bail = 强度自由：结构参数没有意义，不许参与
        editor.chk_lebail.setChecked(True)
        free = editor._free_params()
        self.assertNotIn("coord_Fe4", free)
        self.assertNotIn("occ_O12", free)
        self.assertFalse(editor.site_table.isEnabled())
        # 换 CIF：旧位点与勾选一并清掉，不能把 Fe4 的勾带到别的结构
        editor.chk_lebail.setChecked(False)
        editor.cif_combo.setCurrentIndex(0)
        QApplication.processEvents()
        self.assertNotIn("Fe4", editor._site_rows)

    def test_site_dialog_shows_initial_and_refined_positions(self):
        """结构参数弹窗：每位点显示初值 → 精修后、Δ、esd、占位与 |Δ|。"""
        from types import SimpleNamespace
        self._enter()
        editor = self.w.refine_editor
        cif = ROOT / "data" / "phase_library" / "LiFePO4_olivine.cif"
        editor.set_source(None, str(cif))
        QApplication.processEvents()
        editor._show_site_page()
        QApplication.processEvents()
        self.assertEqual(editor.site_split.count(), 2,
                         "结构参数弹窗：位点表在上、3D 在下")
        self.assertIsNotNone(editor.site_3d.scene)
        self.assertEqual(len(editor.site_3d.scene["atoms"]),
                         len(editor._site_model.structure))
        self.assertFalse(editor.site_3d.scene["has_moved"])
        labels = list(editor._site_rows)
        self.assertIn("Fe4", labels)
        fe_row = labels.index("Fe4")
        # 还没精修：显示初值 + 未精修
        before = editor.site_table.item(fe_row, 3).text()
        self.assertIn("初值", before)
        self.assertIn("未精修", before)
        self.assertIn("尚未精修", editor.site_hint.text())
        self.assertIn("初值", editor.site_table.item(fe_row, 5).text())
        # 注入本 CIF 的拟合结果（与真实 FitResult 字段同形）
        model = editor._site_model
        orbit = model.orbit("Fe4")
        params = {name: 0.002 for name in orbit.params}
        stderrs = {name: 0.0004 for name in orbit.params}
        params[orbit.occ_param] = orbit.base_occ * 0.9
        stderrs[orbit.occ_param] = 0.02
        editor.result = SimpleNamespace(params=params, stderr=stderrs)
        editor._fit_meta = {"cif": str(cif)}
        editor._update_site_values()
        coord_text = editor.site_table.item(fe_row, 3).text()
        self.assertIn("初值", coord_text)
        self.assertIn("精修", coord_text)
        self.assertIn("Δ", coord_text)
        self.assertIn("esd", coord_text)
        self.assertIn("Å", coord_text)
        self.assertIn("±0.00040", coord_text)
        occ_text = editor.site_table.item(fe_row, 5).text()
        self.assertIn("0.9000", occ_text)
        self.assertIn("±0.0200", occ_text)
        # 3D 同步：精修后出现位移原子，占位降低同步到场景
        scene = editor.site_3d.scene
        self.assertTrue(scene["has_moved"])
        self.assertTrue(any(atom["moved"] for atom in scene["atoms"]))
        fe_atoms = [atom for atom in scene["atoms"]
                    if atom["element"] == "Fe"]
        self.assertTrue(any(atom["final_occ"] < atom["initial_occ"]
                            for atom in fe_atoms))
        # 特殊位置只显示初值 + 固定；未精修的其他轨道标未精修
        li_row = labels.index("Li0")
        self.assertIn("固定（特殊位置）",
                      editor.site_table.item(li_row, 3).text())
        other = next(label for label in labels
                     if label not in ("Fe4", "Li0"))
        other_row = labels.index(other)
        self.assertIn("未精修",
                      editor.site_table.item(other_row, 3).text())
        self.assertIn("初值", editor.site_hint.text())
        # 结果属于另一张 CIF：不把旧结果贴到新结构上
        editor._fit_meta = {"cif": str(AL_CIF)}
        editor._update_site_values()
        self.assertIn("另一张 CIF", editor.site_hint.text())
        self.assertIn("未精修", editor.site_table.item(fe_row, 3).text())
        self.assertFalse(editor.site_3d.scene["has_moved"],
                         "过期结果不能画到当前结构 3D 上")
        # 恢复匹配并清结果 → 回到只有初值
        editor._fit_meta = {"cif": str(cif)}
        editor._update_site_values()
        self.assertTrue(editor.site_3d.scene["has_moved"])
        editor.result = None
        editor._update_site_values()
        self.assertIn("尚未精修", editor.site_hint.text())
        self.assertIn("未精修", editor.site_table.item(fe_row, 3).text())
        self.assertFalse(editor.site_3d.scene["has_moved"])
        # 斜方向基只给方向系数 esd，不伪造逐轴 esd
        from xrd_toolkit.gui import refine_workbench as gui_refine
        text = gui_refine._format_site_coord_text({
            "base_xyz": (0.1, 0.2, 0.3), "final_xyz": (0.11, 0.2, 0.3),
            "delta_xyz": (0.01, 0.0, 0.0), "coord_refined": True,
            "coord_esd_xyz": None, "coord_esd_note": "方向 c0 ±0.00020",
            "delta_angstrom": 0.002, "n_free": 1})
        self.assertIn("方向 c0", text)
        self.assertIn("±0.00020", text)

    def test_structure_export_options_and_csv_files(self):
        """3D 结构保存：有选择地导出图/位点表/原子坐标 CSV，且不覆盖同名。"""
        from types import SimpleNamespace
        import csv as _csv
        self._enter()
        editor = self.w.refine_editor
        cif = ROOT / "data" / "phase_library" / "LiFePO4_olivine.cif"
        editor.set_source(None, str(cif))
        QApplication.processEvents()
        editor._show_site_page()
        QApplication.processEvents()
        model = editor._site_model
        orbit = model.orbit("Fe4")
        params = {name: 0.002 for name in orbit.params}
        stderrs = {name: 0.0004 for name in orbit.params}
        params[orbit.occ_param] = orbit.base_occ * 0.9
        stderrs[orbit.occ_param] = 0.02
        editor.result = SimpleNamespace(params=params, stderr=stderrs)
        editor._fit_meta = {"cif": str(cif)}
        editor._update_site_values()
        self.assertEqual(editor.site_3d.save_btn.text(), "保存…")
        dlg = editor._make_structure_export_dialog()
        self.assertIsNotNone(dlg)
        try:
            self.assertTrue(dlg.chk_image.isChecked())
            self.assertFalse(dlg.chk_sites.isChecked())
            self.assertFalse(dlg.chk_atoms.isChecked())
            self.assertEqual(dlg.fmt_combo.currentData(), "png")
            self.assertTrue(dlg.prefix_edit.text().startswith(
                "structure_LiFePO4_"))
            self.assertTrue(dlg.chk_compare.isChecked())
            # 取消图像 → 图像相关选项置灰；全不选不能保存
            dlg.chk_image.setChecked(False)
            QApplication.processEvents()
            self.assertFalse(dlg.fmt_combo.isEnabled())
            self.assertFalse(dlg.chk_bonds.isEnabled())
            dlg._on_accept()
            self.assertIn("至少勾选", dlg._note.text())
            # 选图像 + 两份 CSV
            dlg.chk_image.setChecked(True)
            dlg.chk_sites.setChecked(True)
            dlg.chk_atoms.setChecked(True)
            dlg.fmt_combo.setCurrentIndex(
                dlg.fmt_combo.findData("svg"))
            dlg.scale_combo.setCurrentIndex(dlg.scale_combo.findData(2))
            with tempfile.TemporaryDirectory() as folder:
                dlg.folder_edit.setText(folder)
                dlg.prefix_edit.setText("demo out")
                saved = editor._export_structure_files(dlg.options())
                self.assertEqual(
                    [p.name for p in saved],
                    ["demo out.svg", "demo out_sites.csv",
                     "demo out_atoms.csv"])
                for path in saved:
                    self.assertTrue(path.is_file())
                self.assertIn(
                    "<svg", saved[0].read_text(encoding="utf-8"))
                # 位点表 CSV
                lines = saved[1].read_text(
                    encoding="utf-8-sig").splitlines()
                self.assertTrue(lines[0].startswith(
                    "# XRD Toolkit structure sites"))
                self.assertIn("result_applied: yes", "\n".join(lines))
                body = [ln for ln in lines if not ln.startswith("#")]
                rows = list(_csv.DictReader(body))
                self.assertEqual(len(rows), len(model.orbits))
                fe = next(r for r in rows if r["site"] == "Fe4")
                self.assertEqual(fe["coord_refined"], "yes")
                self.assertEqual(fe["occ_refined"], "yes")
                self.assertTrue(fe["dx"] or fe["dz"])
                self.assertNotEqual(fe["x_refined"], "")
                self.assertAlmostEqual(
                    float(fe["occ_refined_value"]),
                    orbit.base_occ * 0.9, places=5)
                # 全部原子坐标 CSV
                lines2 = saved[2].read_text(
                    encoding="utf-8-sig").splitlines()
                body2 = [ln for ln in lines2 if not ln.startswith("#")]
                atoms = list(_csv.DictReader(body2))
                self.assertEqual(len(atoms), len(model.structure))
                self.assertEqual(atoms[0]["atom_index"], "0")
                self.assertTrue(any(r["moved"] == "yes" for r in atoms))
                self.assertFalse(any(
                    r["moved"] == "yes" and r["element"] != "Fe"
                    for r in atoms))
                # 同名文件不覆盖，自动加 _2
                saved2 = editor._export_structure_files(dlg.options())
                self.assertEqual(
                    [p.name for p in saved2],
                    ["demo out_2.svg", "demo out_sites_2.csv",
                     "demo out_atoms_2.csv"])
                # 只保存一项：只写位点表 CSV
                dlg.chk_image.setChecked(False)
                dlg.chk_atoms.setChecked(False)
                saved3 = editor._export_structure_files(dlg.options())
                self.assertEqual([p.name for p in saved3],
                                 ["demo out_sites_3.csv"])
        finally:
            dlg.close()
            QApplication.processEvents()

    def test_config_panels_are_nonmodal_dialogs(self):
        """结构参数/额外相是配置弹窗，右标签只留结果（2026-11-18 问题 2）。"""
        self._enter()
        editor = self.w.refine_editor
        self.assertEqual(editor.tabs.count(), 3,
                         "右侧：摘要/参数表/报告")
        self.assertEqual(editor.tabs.tabText(0), "摘要")
        self.assertEqual(
            [editor.tabs.tabText(i) for i in range(editor.tabs.count())],
            ["摘要", "参数表", "报告"])
        self.assertFalse(editor.site_dialog.isModal())
        self.assertFalse(editor.extra_dialog.isModal())
        editor._show_extra_page()
        QApplication.processEvents()
        self.assertTrue(editor.extra_dialog.isVisible())
        self.w.refine_dock.hide()
        QApplication.processEvents()
        self.assertFalse(editor.extra_dialog.isVisible(),
                         "退出/隐藏工作台应收起配置弹窗")

    def test_enter_exit_restores_docks(self):
        self.assertFalse(self.w.param_dock.isVisible())
        self.assertTrue(self.w.log_dock.isVisible())
        self.assertFalse(self.w._bottom_strip.isHidden(),
                         "分析页底部横带应可见")

        self._enter()
        self.assertEqual(self.w.refine_btn.text(), "退出精修")
        self.assertEqual(self.w.mode_label.text(), "精修模式")
        self.assertTrue(self.w.refine_dock.isVisible())
        self.assertFalse(self.w.param_dock.isVisible())
        self.assertFalse(self.w.log_dock.isVisible())
        self.assertTrue(self.w._center_workspace_page.isHidden(),
                        "工作台里分析页（含底部横带）应隐藏")

        self.w.refine_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._refine_active)
        self.assertFalse(self.w.refine_dock.isVisible())
        self.assertEqual(self.w.refine_btn.text(), "精修")
        self.assertEqual(self.w.mode_label.text(), "分析模式")
        self.assertFalse(self.w.param_dock.isVisible())
        self.assertTrue(self.w.log_dock.isVisible())
        self.assertFalse(self.w._center_workspace_page.isHidden(),
                         "退出工作台应回到分析页")

    def test_first_entry_renders_before_showing(self):
        """进入精修先同步渲染一帧（2026-11-18：整块白闪现）。"""
        from xrd_toolkit.gui import refine_workbench as rw
        with mock.patch.object(rw.RefineWorkbench, "render_now",
                               autospec=True) as render:
            self.w.refine_btn.click()
            QApplication.processEvents()
        self.assertTrue(render.called, "进入工作台应先同步渲染")
        self.assertTrue(self.w.refine_dock.isVisible())
        self.assertTrue(self.w.refine_dock.updatesEnabled())

    def test_exit_refine_returns_without_redrawing_or_touching_panels(self):
        """退出精修只切回堆叠页，不强制重画/改尺寸底层图（方案 C 同款）。"""
        dock = self._open_panel()
        content = dock.widget()
        canvas = content.canvas
        size = (canvas.width(), canvas.height())
        geo = dock.geometry().getRect()
        fig = tuple(round(float(v), 3)
                    for v in content.figure.get_size_inches())
        self._enter()
        self.assertTrue(self.w.refine_dock.isVisible())
        with mock.patch.object(canvas, "draw") as draw:
            self.w.refine_btn.click()
        self.assertFalse(draw.called, "退出精修不该强制同步重画底层图")
        QApplication.processEvents()
        self.assertEqual(self.w.center_stack.currentIndex(), 0)
        self.assertFalse(self.w.refine_dock.isVisible())
        self.assertEqual((canvas.width(), canvas.height()), size)
        self.assertEqual(dock.geometry().getRect(), geo)
        self.assertEqual(tuple(round(float(v), 3)
                               for v in content.figure.get_size_inches()), fig)
        self.assertFalse(self.w._center_workspace_page.isHidden())

    def test_prepare_refine_source_before_entry(self):
        """[送去精修] 先进编辑器选好曲线、再显示（2026-11-18：闪空白）。"""
        self._open_panel()
        from xrd_toolkit.gui import app as app_mod
        key = next(k for k in self.w.plot_docks if k.startswith("1D|"))
        self.assertIsNone(getattr(self.w, "refine_dock", None))
        editor = app_mod.prepare_refine_source(self.w, key, None)
        self.assertIs(self.w.refine_editor, editor)
        self.assertIsNone(getattr(self.w, "refine_dock", None),
                          "预选阶段不该创建/显示子窗口")
        self.assertEqual(editor.curve_combo.currentData(), key)

    def test_set_source_renders_immediately(self):
        """物相 [送去精修] 交接后应立即同步画一次（2026-11-18：空图一闪）。"""
        self._open_panel()
        self._enter()
        editor = self.w.refine_editor
        key = editor.curve_combo.currentData()
        with mock.patch.object(editor, "render_now") as render:
            editor.set_source(key, None)
        self.assertTrue(render.called, "送去精修后没有立即画图")

    def test_empty_curve_shows_placeholder_not_blank_axes(self):
        """空曲线不画成"有坐标轴、没有线"的空图（2026-11-18 用户反馈）。"""
        self._enter()
        editor = self.w.refine_editor
        with mock.patch.object(editor, "_curve_data",
                               return_value=(np.array([]), np.array([]))):
            editor._draw_observed()
        texts = [t.get_text() for ax in editor.fig.axes for t in ax.texts]
        self.assertIn("Selected curve has no usable data", texts)
        self.assertEqual(len(editor.fig.axes[0].lines), 0)

    def test_exit_restores_plot_layout(self):
        """退出精修后 1D 面板的几何/最大化状态按进入前还原（2026-11-18）。"""
        dock = self._open_panel()
        dock.showNormal()
        dock.setGeometry(20, 30, 480, 320)
        QApplication.processEvents()
        rect = dock.geometry().getRect()
        self.w.refine_btn.click()
        QApplication.processEvents()
        self.w.refine_btn.click()
        QApplication.processEvents()
        self.assertEqual(dock.geometry().getRect(), rect,
                         "普通面板的几何没还原")
        dock.showMaximized()
        QApplication.processEvents()
        self.w.refine_btn.click()
        QApplication.processEvents()
        self.w.refine_btn.click()
        QApplication.processEvents()
        self.assertTrue(dock.isMaximized(), "原本最大化的面板没还原")

    def test_render_now_draws_canvas_synchronously(self):
        self._enter()
        editor = self.w.refine_editor
        with mock.patch.object(editor.canvas, "draw") as draw:
            editor.render_now()
        self.assertTrue(draw.called, "render_now 必须同步 draw 画布")

    def test_curve_shows_before_fitting(self):
        """进入精修工作台就该看到观测曲线，而不是空白（2026-11-02）。"""
        self._open_panel()
        self._enter()
        editor = self.w.refine_editor
        self.assertIsNone(editor.result)
        self.assertGreater(len(editor.fig.axes[0].lines), 0)
        self.assertIn("Observed", editor.fig.axes[0].get_title())
        # 1D 产物/普通面板只是普通提示，不该用警示色（2026-11-18）
        self.assertIn("1D 产物", editor.source_mode_label.text())
        from xrd_toolkit.gui.theme import HINT_CSS
        self.assertEqual(editor.source_mode_label.styleSheet(), HINT_CSS)
        # 隐藏再显示（切走再回来）：showEvent 要补画，不能变空白
        self.w.refine_dock.hide()
        QApplication.processEvents()
        self.w.refine_dock.show()
        QApplication.processEvents()
        self.assertGreater(len(editor.fig.axes[0].lines), 0)
        self.assertIn("Observed", editor.fig.axes[0].get_title())

    def test_mutual_exclusion_with_mask_and_calibration(self):
        self._enter()
        self.w.mask_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._refine_active, "掩膜应把精修退掉")
        self.assertTrue(self.w._mask_active)
        self.assertFalse(self.w.refine_dock.isVisible())
        self.w.mask_btn.click()
        QApplication.processEvents()

        self._enter()
        with mock.patch.object(gui_app, "_calib_has_target",
                               return_value=True):
            self.w.calib_btn.click()
        QApplication.processEvents()
        self.assertFalse(self.w._refine_active, "校准应把精修退掉")
        self.assertTrue(self.w.calib_btn.isChecked())
        self.w.calib_btn.click()
        QApplication.processEvents()

        self._enter()
        self.w.entrance_buttons["1D"].click()
        QApplication.processEvents()
        self.assertFalse(self.w._refine_active, "点分析入口应退出精修")
        self.assertTrue(self.w.entrance_buttons["1D"].isChecked())

    def test_curve_data_reads_file_bar_products(self):
        """文件栏的 1D 产物不打开面板也能精修；处理产物被拒绝。"""
        import types
        from xrd_toolkit.gui import refine_workbench as gui_refine
        self._enter()
        editor = self.w.refine_editor
        curve = (np.linspace(1.0, 8.0, 500), np.ones(500))
        source = types.SimpleNamespace(
            kind=gui_refine.gui_sources.ONED, display="fake_1d.tif",
            path="data/fake_1d.tif", key="deadbeef")
        key = f"product:{gui_refine.gui_sources.source_id(source)}"
        with mock.patch.object(gui_refine.gui_sources, "all_sources",
                               return_value=[source]), \
                mock.patch.object(gui_refine.gui_sources, "load_product",
                                  return_value=curve):
            self.assertTrue(editor.select_source(source),
                            "双击路由应能把 1D 产物设为当前曲线")
            self.assertEqual(editor.curve_combo.currentData(), key)
            data = editor._curve_data()
            self.assertIsNotNone(data)
            self.assertEqual(len(data[0]), 500)
            self.assertIn("2θ", editor.range_label.text())

    def test_processed_product_is_rejected(self):
        """处理产物不能进精修（2026-12-02）。"""
        import types
        from xrd_toolkit.gui import refine_workbench as gui_refine
        self._enter()
        editor = self.w.refine_editor
        bg = types.SimpleNamespace(
            kind=gui_refine.gui_sources.BG, display="fake_bg.tif",
            path="data/fake_bg.tif", key="deadbeef")
        self.assertFalse(editor.select_source(bg))
        self.assertIn("处理产物不能进精修", editor.status.text())

    def test_processed_product_is_hidden_from_the_curve_list(self):
        """处理产物不再进制精修曲线列表（2026-12-02）。"""
        import types
        from xrd_toolkit.gui import refine_workbench as gui_refine
        self._enter()
        editor = self.w.refine_editor
        source = types.SimpleNamespace(
            kind=gui_refine.gui_sources.BG, display="fake_bg.tif",
            path="data/fake_bg.tif", key="deadbeef")
        key = f"product:{gui_refine.gui_sources.source_id(source)}"
        with mock.patch.object(
                gui_refine.gui_sources, "all_sources", return_value=[source]):
            editor.refresh_curves()
        self.assertFalse(editor._processed_curve)
        self.assertEqual(editor.curve_combo.findData(key), -1)

    def test_processed_helper_keeps_legacy_uniform_weights(self):
        """底层的 processed 口径保留（旧调用/防御），但 UI 不再选它。"""
        import types
        from xrd_toolkit.gui import refine_workbench as gui_refine
        tth = np.linspace(1.0, 8.0, 200)
        y = np.ones(200)
        with mock.patch(
                "xrd_toolkit.simulation.fit_pattern",
                return_value=object()) as fp, mock.patch.object(
                    gui_refine, "estimate_baseline_sliding") as bg:
            _result, note = gui_refine._fit_worker(
                str(LAB6_CIF), tth, y, 1.54, [], False, 0.2, 10,
                processed=True)
        self.assertIsNone(fp.call_args.kwargs["background"])
        self.assertEqual(fp.call_args.kwargs["weights"], "uniform")
        bg.assert_not_called()
        self.assertIn("处理产物", note)

    def test_processed_source_is_not_listed_on_an_open_panel(self):
        """处理产物面板不进制精修曲线列表（2026-12-02）。"""
        import types
        from xrd_toolkit.gui import refine_workbench as gui_refine
        self._enter()
        editor = self.w.refine_editor
        key = "1D|product-demo"
        self.w.plot_docks[key] = types.SimpleNamespace(
            panel_source=types.SimpleNamespace(
                kind=gui_refine.gui_sources.BG),
            last_tth=np.linspace(1.0, 8.0, 10),
            windowTitle=lambda: "demo · 处理产物")
        try:
            editor.refresh_curves()
            self.assertEqual(editor.curve_combo.findData(key), -1)
        finally:
            self.w.plot_docks.pop(key, None)

    def test_high_rwp_marks_result_red_and_advises(self):
        """Rwp 偏高：数字标红并给下一步建议（2026-11-18）。"""
        import types
        self._enter()
        editor = self.w.refine_editor
        bad = types.SimpleNamespace(rwp=67.0, rp=71.9, reduced_chi2=5.0)
        editor._update_quality_hint(bad, True)
        self.assertFalse(editor.quality_hint.isHidden())
        self.assertIn("1D 产物", editor.quality_hint.text())
        self.assertIn("#c0392b", editor.rwp_label.styleSheet())
        editor._update_quality_hint(bad, False)
        self.assertIn("其他相", editor.quality_hint.text())
        good = types.SimpleNamespace(rwp=9.7, rp=3.6, reduced_chi2=5.8)
        editor._update_quality_hint(good, False)
        self.assertTrue(editor.quality_hint.isHidden())
        self.assertNotIn("color", editor.rwp_label.styleSheet())

    def test_quality_line_uses_standard_metrics(self):
        """市场标准口径（2026-11-18）：原始计数报 Rwp/Rp/GoF；处理产物
        只有 Rwp/Rp + 相对（等权权重下 χ² 不是统计量，标准软件不报）。"""
        import types
        from xrd_toolkit.gui import refine_workbench as gui_refine
        result = types.SimpleNamespace(
            rwp=9.746, rp=3.57, reduced_chi2=5.763)
        raw = gui_refine._quality_line(result, False)
        self.assertIn("Rwp = 9.746%", raw)
        self.assertIn("Rp = 3.570%", raw)
        self.assertIn("GoF = 5.76", raw)
        proc = gui_refine._quality_line(result, True)
        self.assertIn("Rwp = 9.746%", proc)
        self.assertNotIn("GoF", proc)
        self.assertIn("相对", proc)

    def test_cif_list_has_reference_structures(self):
        self._enter()
        combo = self.w.refine_editor.cif_combo
        self.assertGreater(combo.count(), 5)
        labels = [combo.itemText(i) for i in range(combo.count())]
        self.assertIn("LaB6", labels)

    def test_fit_runs_and_fills_result(self):
        self._open_panel()
        self._enter()
        editor = self.w.refine_editor
        idx = editor.cif_combo.findData(str(LAB6_CIF))
        self.assertGreaterEqual(idx, 0, "LaB₆ 结构不在下拉框里")
        editor.cif_combo.setCurrentIndex(idx)
        self.assertTrue(editor.curve_combo.count() >= 1)

        editor.run_btn.click()
        ok = _wait_until(lambda: editor.result is not None, timeout_ms=30000)
        self.assertTrue(ok, "精修没有在 30 秒内完成")

        self.assertLess(editor.result.rwp, 15.0)
        # 报告用的拟合参数快照：CIF 与自由参数要跟这次拟合一致
        self.assertEqual(editor._fit_meta["cif"], str(LAB6_CIF))
        self.assertIn("a", editor._fit_meta["free"])
        self.assertGreater(editor.param_table.rowCount(), 0)
        self.assertIn("Rwp", editor.report_view.toPlainText())
        self.assertIn("Rwp", editor.rwp_label.text())
        # 2026-11-18：原始计数按标准 Rietveld 口径同时给 GoF（约化 χ²）
        self.assertIn("GoF", editor.rwp_label.text())
        self.assertTrue(editor.save_btn.isEnabled())
        self.assertTrue(editor.copy_btn.isEnabled())
        self.assertTrue(editor.history_btn.isEnabled())
        self.assertEqual(len(editor._history), 1)
        self.assertEqual(editor._history[0]["context"]["cif"],
                         str(LAB6_CIF))
        self.assertEqual(editor._history[0]["context"]["curve_key"],
                         editor._fit_meta["curve_key"])
        self.assertTrue(editor.history_btn.isEnabled())
        dialog = editor._make_history_dialog()
        try:
            self.assertEqual(dialog.history_table.rowCount(), 1)
            self.assertEqual(dialog.combo_a.count(), 1)
            self.assertTrue(dialog.compare["same_record"])
        finally:
            dialog.close()
        self.assertGreaterEqual(len(editor.fig.axes), 2)
        # 2026-11-17：图内文字一律英文（论文标准，复用 draw_fit）
        import re
        texts = []
        for ax in editor.fig.axes:
            texts += [ax.get_title(), ax.get_xlabel(), ax.get_ylabel()]
            texts += [t.get_text() for t in ax.texts]
            legend = ax.get_legend()
            if legend is not None:
                texts += [t.get_text() for t in legend.get_texts()]
        offenders = [t for t in texts if re.search(r"[一-鿿]", t)]
        self.assertEqual(offenders, [], "精修图里不应出现中文")
        # 2026-12-12：摘要页（Rwp/Rp/χ² + 相分数条）
        self.assertEqual(editor.tabs.currentIndex(), 0)
        self.assertIn("Rwp", editor.summary_headline.text())
        self.assertGreaterEqual(len(editor.weight_fig.axes), 1)
        # 差值放大 / 强度坐标 / 局部放大都只改显示
        import numpy as np
        ax = editor.fig.axes[0]
        axr = editor.fig.axes[1]
        # 差值纵轴与主图同一把 counts 尺：跨度、刻度步长都相同，×1 就是真实比例。
        self.assertAlmostEqual(
            axr.get_ylim()[1] - axr.get_ylim()[0],
            ax.get_ylim()[1] - ax.get_ylim()[0], places=6)
        main_ticks = ax.get_yticks()
        diff_ticks = axr.get_yticks()
        self.assertAlmostEqual(float(np.median(np.diff(main_ticks))),
                               float(np.median(np.diff(diff_ticks))),
                               places=6)
        base_amp = float(np.nanmax(np.abs(axr.lines[-1].get_ydata())))
        base_ylim = axr.get_ylim()
        editor.resid_combo.setCurrentIndex(
            editor.resid_combo.findData(2.0))
        QApplication.processEvents()
        axr = editor.fig.axes[1]
        self.assertEqual(axr.get_ylabel(), "Difference")
        self.assertIn("×2", [t.get_text() for t in axr.texts])
        # 2026-12-13 手测：×2 要让曲线真的变高，纵轴不能跟着一起放大。
        scaled_amp = float(np.nanmax(np.abs(axr.lines[-1].get_ydata())))
        self.assertAlmostEqual(scaled_amp, 2.0 * base_amp, places=6)
        self.assertAlmostEqual(axr.get_ylim()[1], base_ylim[1], places=6)
        editor.yscale_combo.setCurrentIndex(
            editor.yscale_combo.findData("sqrt"))
        QApplication.processEvents()
        self.assertEqual(editor.fig.axes[0].get_yscale(), "function")
        editor.zoom_combo.setCurrentIndex(
            editor.zoom_combo.findData("low"))
        QApplication.processEvents()
        self.assertEqual(len(editor.fig.axes[0].child_axes), 1,
                         "低角放大应在主图上加一个 inset")

    def test_history_keeps_last_ten_and_survives_result_clear(self):
        """每次精修一条快照；最多 10 条；清几何结果不丢历史。"""
        from types import SimpleNamespace
        self._enter()
        editor = self.w.refine_editor
        meta = {
            "curve_key": "curve-a",
            "curve_title": "curve-a.txt",
            "cif": str(LAB6_CIF),
            "geometry": "synch",
            "geometry_label": "Synchrotron",
            "wavelength": 0.1223,
            "free": ["zero", "w", "a"],
            "lebail": False,
            "bg_mode": "auto",
            "bg_window": 0.2,
            "extra_paths": [],
            "extra_lebail": True,
            "intensity_poly": 0,
            "fixed": False,
            "processed": False,
        }
        for i in range(12):
            result = SimpleNamespace(
                params={"zero": 0.01 * i, "w": 0.02, "a": 4.15},
                stderr={"zero": 0.002, "w": 0.001, "a": 0.003},
                initial={"a": 4.1, "b": 4.1, "c": 4.1,
                         "alpha": 90.0, "beta": 90.0, "gamma": 90.0},
                rwp=5.0 + 0.1 * i, rp=4.0, chi2=1.0, reduced_chi2=1.1,
                n_obs=100, n_params=3, success=True, message="ok",
                tth=np.linspace(2.0, 8.0, 100), phase_weights=None,
                phase_label="LaB6")
            editor._record_history(result, meta, f"run {i}")
        self.assertEqual(len(editor._history), 10)
        self.assertEqual(editor._history[0]["note"], "run 2")
        self.assertEqual(editor._history[-1]["note"], "run 11")
        self.assertTrue(editor.history_btn.isEnabled())
        editor._clear_fit_result_for_geometry()
        self.assertEqual(len(editor._history), 10)
        dialog = editor._make_history_dialog()
        try:
            self.assertEqual(dialog.history_table.rowCount(), 10)
            self.assertEqual(dialog.combo_a.currentData(), 8)
            self.assertEqual(dialog.combo_b.currentData(), 9)
            self.assertEqual(dialog.compare["input_diffs"], [])
            self.assertAlmostEqual(
                dialog.compare["metrics"][0]["delta"], 0.1)
            self.assertEqual(dialog.history_table.item(0, 0).text(), "#10")
        finally:
            dialog.close()

    def test_path_formats_and_extra_labels_are_generic(self):
        """任意 CIF/路径写法（相对路径、..）与重名前缀都能通用处理。"""
        from xrd_toolkit.gui.refine_workbench import (
            _extra_phase_labels, _path_identity)
        self._enter()
        editor = self.w.refine_editor
        idx = editor.cif_combo.findData(str(LAB6_CIF))
        editor.cif_combo.setCurrentIndex(idx)
        rel_main = os.path.relpath(LAB6_CIF, os.getcwd())
        editor.set_source(None, rel_main)
        self.assertEqual(
            _path_identity(editor.cif_combo.currentData()),
            _path_identity(LAB6_CIF))
        same = [i for i in range(editor.cif_combo.count())
                if _path_identity(editor.cif_combo.itemData(i))
                == _path_identity(LAB6_CIF)]
        self.assertEqual(len(same), 1, "同一份主相 CIF 不应在列表里重复")
        rel_extra = os.path.relpath(AL_CIF, os.getcwd())
        self.assertTrue(editor.add_extra_phase(rel_extra))
        self.assertFalse(editor.add_extra_phase(AL_CIF),
                         "相对路径与绝对路径应识别为同一份")
        self.assertEqual(len(editor._extra_phase_paths), 1)
        self.assertFalse(editor.add_extra_phase("/tmp/does-not-exist.cif"))
        self.assertIn("找不到", editor.status.text())
        labels = _extra_phase_labels([
            "/tmp/NaCl_alpha.cif", "/tmp/NaCl_beta.cif",
            "/tmp/NaCl_alpha.cif", "/tmp/odd:name.cif",
            "/tmp/solo.cif"])
        self.assertEqual(len(labels), len(set(labels)))
        self.assertEqual(labels[0], "NaCl")
        self.assertNotEqual(labels[1], labels[0])
        self.assertNotIn(":", labels[3])
        self.assertEqual(labels[-1], "solo")

    def test_workbench_figure_appearance_is_reapplied(self):
        self._open_panel()
        self._enter()
        editor = self.w.refine_editor
        editor._appearance = {"title": "Custom title",
                              "xlabel": "Q (1/A)", "ylabel": "Counts",
                              "grid": True}
        editor._draw_observed()
        ax = editor.fig.axes[0]
        self.assertEqual(ax.get_title(), "Custom title")
        self.assertEqual(ax.get_xlabel(), "Q (1/A)")
        self.assertEqual(ax.get_ylabel(), "Counts")
        self.assertEqual(ax.get_yscale(), "linear")

    def test_auto_flat_mode_starts_fit(self):
        """「仅基线」模式的任务参数要进 _fit_worker，别传给任务包装器。"""
        self._open_panel()
        self._enter()
        editor = self.w.refine_editor
        idx = editor.cif_combo.findData(str(LAB6_CIF))
        editor.cif_combo.setCurrentIndex(idx)
        flat = editor.bg_combo.findData("auto_flat")
        self.assertGreaterEqual(flat, 0)
        editor.bg_combo.setCurrentIndex(flat)
        self.assertTrue(editor.result_diag_label.isHidden(),
                        "没有结果时精修诊断不该出现")
        editor.run_btn.click()
        ok = _wait_until(lambda: editor.result is not None, timeout_ms=30000)
        self.assertTrue(ok, "仅基线模式精修没有完成")
        self.assertEqual(editor._fit_meta["bg_mode"], "auto_flat")
        self.assertLess(editor.result.rwp, 15.0)
        self.assertFalse(editor.result_diag_label.isHidden(),
                         "精修完成后应出现精修诊断")
        self.assertIn("本次结果", editor.result_diag_label.text())

    def test_geometry_combo_updates_lambda_and_clears_result(self):
        self._open_panel()
        self._enter()
        editor = self.w.refine_editor
        old_key = str(self.w.config_name)
        idx = editor.cif_combo.findData(str(LAB6_CIF))
        editor.cif_combo.setCurrentIndex(idx)
        editor.run_btn.click()
        self.assertTrue(
            _wait_until(lambda: editor.result is not None, timeout_ms=30000),
            "先要有一轮精修结果")
        other = "co_lab_1d" if old_key != "co_lab_1d" else "fe_lab_1d"
        try:
            target = editor.geometry_combo.findData(other)
            self.assertGreaterEqual(target, 0)
            editor.geometry_combo.setCurrentIndex(target)
            QApplication.processEvents()
            from xrd_toolkit import config
            lam = (float(config.CONFIGS[other]["geometry"]["wavelength_m"])
                   * 1e10)
            self.assertIn(f"{lam:.4f}", editor.lambda_label.text())
            self.assertEqual(self.w.config_name, other)
            self.assertIsNone(editor.result, "换 λ 后旧结果应清空")
            self.assertEqual(editor.param_table.rowCount(), 0)
        finally:
            back = editor.geometry_combo.findData(old_key)
            if back >= 0:
                editor.geometry_combo.setCurrentIndex(back)
                QApplication.processEvents()

    def test_progress_bar_shows_stage_and_run_count(self):
        import time
        self._enter()
        editor = self.w.refine_editor
        editor._fit_progress_state = refine_mod._FitProgress()
        editor._fit_progress_state.update(2, 5, ("a", "b"))
        editor._fit_started = time.monotonic()
        editor._task = object()   # 仅让 timer 不提前返回
        try:
            editor._tick_fit_timer()
            self.assertEqual(editor.fit_progress.maximum(), 5)
            self.assertEqual(editor.fit_progress.value(), 2)
            self.assertIn("晶胞 3/5", editor.fit_progress.format())
        finally:
            editor._task = None
            editor._fit_timer.stop()

    def test_right_panel_width_is_stable(self):
        self._enter()
        editor = self.w.refine_editor
        QApplication.processEvents()
        before = editor.side_scroll.width()
        self.assertEqual(before, 330)
        editor.diag_label.setText("很长的诊断文字" * 80)
        QApplication.processEvents()
        self.assertEqual(editor.side_scroll.width(), before,
                         "长诊断文字不该把右栏推宽/推窄")
        self.assertEqual(editor.side_scroll.verticalScrollBarPolicy(),
                         Qt.ScrollBarAlwaysOn)

    def test_geometry_dropdown_opens_down_from_top(self):
        """几何下拉当前项靠后时也固定向下展开，并回到列表顶部。"""
        from PySide6.QtCore import QPoint
        self._enter()
        combo = self.w.refine_editor.geometry_combo
        combo.showPopup()
        QApplication.processEvents()
        popup = combo.view().window()
        bottom = combo.mapToGlobal(QPoint(0, combo.height())).y()
        top = popup.mapToGlobal(QPoint(0, 0)).y()
        self.assertGreaterEqual(top, bottom)
        self.assertEqual(combo.view().verticalScrollBar().value(), 0)
        combo.hidePopup()

    def test_data_check_card_is_read_only(self):
        self._open_panel()
        self._enter()
        editor = self.w.refine_editor
        idx = editor.cif_combo.findData(str(LAB6_CIF))
        editor.cif_combo.setCurrentIndex(idx)
        before = list(editor._free_params())
        editor.diag_btn.click()
        ok = _wait_until(
            lambda: editor.diag_btn.isEnabled()
            and "评估中" not in editor.diag_label.text(), timeout_ms=60000)
        self.assertTrue(ok, "数据评估没在 60 秒内完成")
        text = editor.diag_label.text()
        self.assertIn("峰：", text)
        self.assertIn("FWHM", text)
        self.assertIn("CIF 对照", text)
        advice = editor.advice_label.text()
        self.assertIn("晶胞（按晶系）", advice)
        self.assertIn("仪器峰形 U/V/W/X/Y", advice)
        self.assertIn("温度因子 B", advice)
        self.assertIn("背景窗口", advice)
        self.assertTrue(any(s in advice for s in ("✔", "✘", "◎")), advice)
        self.assertIn("未改", editor.status.text())
        self.assertEqual(list(editor._free_params()), before,
                         "数据评估不许改精修选项")

    def test_data_evaluation_labels_and_structured_advice(self):
        from xrd_toolkit.gui import refine_workbench as gui_refine
        self._enter()
        editor = self.w.refine_editor
        self.assertEqual(editor.diag_btn.text(), "开始评估（只读）")
        headers = [lb.text() for lb in editor.findChildren(QLabel)]
        self.assertIn("数据评估", headers)
        self.assertIn("评估建议", headers)
        self.assertIn("精修诊断", headers)
        # 证据 → 选项建议：明确写保持/改为/关闭 + 理由
        ctx = {"checked": {"cell": False, "instr": True,
                           "micro": True, "b": True,
                           "displacement": False, "lebail": False,
                           "intensity_poly": False},
               "fixed_instrument": False, "bg_window": 0.20,
               "has_cif": True}
        facts = {"cif_present": True, "cif_ok": True,
                 "n_peaks": 12, "tth_span": 70.0, "tth_max": 85.0,
                 "fwhm_med": 0.08, "fwhm_slope": 0.002,
                 "cif_scale_off": 0.0}
        advice = gui_refine._data_check_advice(facts, ctx)
        joined = "\n".join(advice)
        self.assertTrue(advice[0].startswith("结论：CIF 匹配良好"))
        self.assertIn("✔ 晶胞（按晶系）：改为勾选", joined)
        self.assertIn("✔ 仪器峰形 U/V/W/X/Y：保持勾选", joined)
        self.assertIn("✘ 样品微结构 Size/Mustrain：建议关闭（取消勾选）", joined)
        self.assertIn("◎ 温度因子 B：可选（当前已勾，看 esd 决定保留或关闭）",
                      joined)
        self.assertIn("背景窗口：", joined)
        self.assertIn("1.50°", joined)     # 宽角 FWHM 很尖：下限 1.5°
        self.assertIn("下限 1.50°", joined)
        # 窄角度数据不受 1.5° 下限影响
        narrow = dict(facts, tth_span=10.0)
        narrow_advice = "\n".join(
            gui_refine._data_check_advice(narrow, ctx))
        self.assertIn("0.64°", narrow_advice)   # 8 × 0.08
        # 证据不足也给保守默认清单 + 总结论
        default = "\n".join(gui_refine._default_advice(ctx, "数据点太少"))
        self.assertIn("结论：数据不足", default)
        for label in ("晶胞（按晶系）", "样品位移（低角 cosθ）",
                      "仪器峰形 U/V/W/X/Y", "样品微结构 Size/Mustrain",
                      "温度因子 B", "Le Bail（强度自由）",
                      "强度多项式（2θ 2 阶）",
                      "背景窗口"):
            self.assertIn(label, default)
        self.assertIn("✘ 仪器峰形 U/V/W/X/Y：建议关闭（取消勾选）", default)
        # 无 CIF 时晶胞明确不勾
        no_cif = dict(ctx, checked=dict(ctx["checked"], cell=True),
                      has_cif=False)
        no_cif_advice = "\n".join(
            gui_refine._data_check_advice(
                {"cif_present": False, "cif_ok": None,
                 "n_peaks": 12, "tth_span": 70.0, "tth_max": 85.0},
                no_cif))
        self.assertIn("✘ 晶胞（按晶系）：建议关闭（取消勾选）", no_cif_advice)
        self.assertIn("结论：未选 CIF", no_cif_advice)
        # CIF 多数峰对不上时给其他相/杂相提示
        mismatch_advice = "\n".join(gui_refine._data_check_advice(
            {"cif_present": True, "cif_ok": False,
             "cif_reason": "CIF 多数峰对不上，先确认相、晶胞与 λ/几何",
             "cif_frac": 0.3, "cif_n_obs": 10, "n_peaks": 12,
             "tth_span": 70.0, "tth_max": 85.0},
            ctx))
        self.assertIn("结论：暂不建议精修", mismatch_advice)
        self.assertIn("其他相/杂相：建议检查是否选错 CIF", mismatch_advice)
        # 接口返回 (证据, 建议) 二元组
        evidence, advice = gui_refine._data_check_lines(
            np.arange(5.0), np.ones(5), context=ctx)
        self.assertTrue(evidence)
        self.assertTrue(advice)

    def test_data_check_reuses_reflection_table_across_scales(self):
        """CIF 尺度扫描只算一次反射表（2026-12-21：开启评估后非常卡）。"""
        import numpy as np
        from xrd_toolkit.simulation import phase_search as ps
        x = np.arange(5.0, 40.0, 0.01)
        y = np.full_like(x, 10.0)
        for pos in (10.0, 15.0, 20.0, 26.0, 32.0):
            y += 200.0 * np.exp(
                -4.0 * np.log(2.0) * ((x - pos) / 0.12) ** 2)
        with mock.patch.object(ps, "reflection_data",
                               wraps=ps.reflection_data) as spy:
            evidence, advice = refine_mod._data_check_lines(
                x, y, str(LAB6_CIF), 1.5406, {})
        self.assertIn("CIF 对照", "\n".join(evidence))
        self.assertTrue(advice)
        self.assertEqual(
            spy.call_count, 1,
            "81 个晶胞尺度不能每次都重算整套反射表")

    def test_copy_parameter_table(self):
        self._open_panel()
        self._enter()
        editor = self.w.refine_editor
        idx = editor.cif_combo.findData(str(LAB6_CIF))
        editor.cif_combo.setCurrentIndex(idx)
        editor.run_btn.click()
        ok = _wait_until(lambda: editor.result is not None
                         and editor._task is None, timeout_ms=30000)
        self.assertTrue(ok, "精修没有完成")
        n = editor._copy_params(False)
        self.assertGreater(n, 0)
        text = QApplication.clipboard().text()
        self.assertIn("参数", text)
        self.assertIn("zero", text)

    def test_extra_phase_scale_and_bragg_row(self):
        self._open_panel()
        self._enter()
        editor = self.w.refine_editor
        idx = editor.cif_combo.findData(str(LAB6_CIF))
        editor.cif_combo.setCurrentIndex(idx)
        self.assertTrue(editor.add_extra_phase(AL_CIF))
        self.assertFalse(editor.add_extra_phase(AL_CIF), "重复加入应被忽略")
        # 主相不能同时被当成其他相
        self.assertFalse(editor.add_extra_phase(LAB6_CIF),
                         "主相 CIF 不能作为其他相")
        self.assertIn("主相", editor.status.text())
        # 相对路径/.. 等等价路径按同一份 CIF 去重
        alias = AL_CIF.parent / ".." / AL_CIF.parent.name / AL_CIF.name
        self.assertFalse(editor.add_extra_phase(alias),
                         "等价路径应视为重复")
        # 其他相选“精修温度因子 B”（结构因子）：Al_fcc.cif 本身没有 B
        # 初值也不能崩，B 要真正作为自由参数进入初始值表
        editor._extra_options[str(AL_CIF)] = {
            "refine_intensities": False, "free": ["b_iso"],
            "refine_cell": False}
        editor.run_btn.click()
        ok = _wait_until(lambda: editor.result is not None
                         and editor._task is None, timeout_ms=30000)
        self.assertTrue(ok, "带额外相的精修没有完成")
        self.assertIn("Al:scale", editor.result.params)
        self.assertIn("Al:b_iso", editor.result.initial)
        self.assertIn("Al", editor.result.extra_peak_tth or {})

    def test_extra_options_lebail_disables_b_and_saves_clean(self):
        """其他相选项里切到 Le Bail：B 置灰并取消，保存的 free 里不残留 B。"""
        from PySide6.QtWidgets import QCheckBox, QComboBox
        self._enter()
        editor = self.w.refine_editor
        self.assertTrue(editor.add_extra_phase(AL_CIF))
        editor.extra_list.setCurrentRow(0)
        editor._extra_options[str(AL_CIF)] = {
            "refine_intensities": False, "refine_cell": True,
            "free": ["b_iso"]}
        seen = {}

        def fake_exec(dlg):
            combo = dlg.findChild(QComboBox)
            boxes = {box.text(): box
                     for box in dlg.findChildren(QCheckBox)}
            chk_b = boxes["精修温度因子 B"]
            seen["init"] = (combo.currentIndex(), chk_b.isChecked(),
                            chk_b.isEnabled())
            combo.setCurrentIndex(1)
            QApplication.processEvents()
            seen["lebail"] = (chk_b.isChecked(), chk_b.isEnabled())
            combo.setCurrentIndex(0)
            QApplication.processEvents()
            seen["back"] = (chk_b.isChecked(), chk_b.isEnabled())
            combo.setCurrentIndex(1)
            QApplication.processEvents()
            return refine_mod.QDialog.Accepted

        with mock.patch.object(refine_mod.QDialog, "exec", fake_exec):
            editor._edit_extra_options()
        self.assertEqual(seen["init"], (0, True, True))
        self.assertEqual(seen["lebail"], (False, False))
        self.assertEqual(seen["back"], (True, True))
        opts = editor._extra_options[str(AL_CIF)]
        self.assertTrue(opts["refine_intensities"])
        self.assertTrue(opts["refine_cell"])
        self.assertEqual(opts["free"], [])
        self.assertIn("Le Bail", editor.status.text())

    def test_lebail_auto_disables_intensity_poly_and_b_with_extra_phase(self):
        """主相 Le Bail + 配方里的强度多项式/B/额外相不应被‘不能同时用’拦住。"""
        self._open_panel()
        self._enter()
        editor = self.w.refine_editor
        idx = editor.cif_combo.findData(str(LAB6_CIF))
        editor.cif_combo.setCurrentIndex(idx)
        self.assertTrue(editor.add_extra_phase(AL_CIF))
        editor.chk_b.setChecked(True)
        editor.chk_intensity_poly.setChecked(True)
        editor.chk_lebail.setChecked(True)
        QApplication.processEvents()
        self.assertFalse(editor.chk_b.isChecked())
        self.assertFalse(editor.chk_intensity_poly.isChecked())
        self.assertFalse(editor.chk_b.isEnabled())
        self.assertFalse(editor.chk_intensity_poly.isEnabled())
        self.assertIn("Le Bail 模式", editor.chk_intensity_poly.toolTip())
        self.assertFalse(editor._refine_context()["checked"]["intensity_poly"])
        # 取消 Le Bail：恢复原来的 B / 强度多项式勾选
        editor.chk_lebail.setChecked(False)
        QApplication.processEvents()
        self.assertTrue(editor.chk_b.isChecked())
        self.assertTrue(editor.chk_intensity_poly.isChecked())
        self.assertTrue(editor.chk_b.isEnabled())
        self.assertTrue(editor.chk_intensity_poly.isEnabled())
        # 再勾 Le Bail 直接精修：不应出现“Le Bail 模式不能同时用…”报错
        editor.chk_lebail.setChecked(True)
        QApplication.processEvents()
        # 旧设置里若残留 extra Le Bail + free B，精修时自动忽略 B
        editor._extra_options[str(AL_CIF)] = {
            "refine_intensities": True, "free": ["b_iso", "size_um"],
            "refine_cell": False}
        editor.run_btn.click()
        ok = _wait_until(lambda: editor._task is None, timeout_ms=30000)
        self.assertTrue(ok, "Le Bail + 额外相精修超时")
        self.assertIn("精修完成", editor.status.text())
        self.assertNotIn("不能同时用", editor.status.text())
        self.assertIsNotNone(editor.result)
        self.assertFalse(editor._fit_meta["intensity_poly"])
        self.assertNotIn("Al:b_iso", editor.result.initial)
        self.assertIn("Al:size_um", editor.result.initial)

    def test_fix_instrument_unchecks_on_wavelength_mismatch(self):
        """换到不匹配的几何时自动取消「固定仪器」，换回来再恢复。"""
        from xrd_toolkit.gui import refine_workbench as gui_refine
        self._enter()
        editor = self.w.refine_editor
        editor._instrument = {
            "params": {"zero": 0.0, "u": 0.0, "v": 0.0,
                       "w": 1.0, "x": 0.0, "y": 0.0},
            "wavelength": 0.1223,
        }
        editor.chk_fix_instrument.setEnabled(True)
        editor.chk_fix_instrument.setChecked(True)
        with mock.patch.object(
                gui_refine, "_collect_geometry",
                return_value={"wavelength_m": 1.5406e-10}):
            editor.hide()
            editor.show()
            QApplication.processEvents()
        self.assertFalse(editor.chk_fix_instrument.isChecked())
        with mock.patch.object(
                gui_refine, "_collect_geometry",
                return_value={"wavelength_m": 0.1223e-10}):
            editor.hide()
            editor.show()
            QApplication.processEvents()
        self.assertTrue(editor.chk_fix_instrument.isChecked())

    def test_lambda_label_refreshes_on_show(self):
        """工作台隐藏期间换几何，重新显示时 λ 跟着刷新（2026-12-03）。"""
        from xrd_toolkit.gui import refine_workbench as gui_refine
        self._enter()
        editor = self.w.refine_editor
        with mock.patch.object(
                gui_refine, "_collect_geometry",
                return_value={"wavelength_m": 1.5406e-10}):
            editor.hide()
            editor.show()
            QApplication.processEvents()
        self.assertIn("1.5406", editor.lambda_label.text())

    def test_production_recipe_sets_generic_options(self):
        """精修配方改为本页 JSON 文件：晶胞/微结构/B + 强度多项式。"""
        import json
        from PySide6.QtWidgets import QFileDialog
        self._enter()
        editor = self.w.refine_editor
        recipe = {
            "free": {"cell": True, "micro": True, "b": True},
            "intensity_poly": 2, "fixed_instrument": False,
            "bg_mode": "auto", "b_iso": 0.5, "extra_cifs": [],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "recipe.json"
            path.write_text(json.dumps({"refine_recipe": recipe}),
                            encoding="utf-8")
            with mock.patch.object(
                    QFileDialog, "getOpenFileName",
                    return_value=(str(path), "精修配方 (*.json)")):
                editor._load_recipe_dialog()
        self.assertTrue(editor.chk_cell.isChecked())
        self.assertTrue(editor.chk_micro.isChecked())
        self.assertTrue(editor.chk_b.isChecked())
        self.assertTrue(editor.chk_intensity_poly.isChecked())
        self.assertFalse(editor.chk_lebail.isChecked())
        self.assertEqual(editor._extra_phase_paths, [])
        self.assertEqual(editor._recipe_b_iso, 0.5)

    def test_recipe_can_uncheck_fixed_instrument(self):
        """配方写 fixed_instrument=false 时要取消已勾上的固定仪器。"""
        self._enter()
        editor = self.w.refine_editor
        editor.chk_fix_instrument.setEnabled(True)
        editor.chk_fix_instrument.setChecked(True)
        self.assertTrue(editor._apply_recipe_dict({
            "free": {"cell": False},
            "intensity_poly": 0, "fixed_instrument": False,
            "bg_mode": "auto", "extra_cifs": [],
        }))
        self.assertFalse(editor.chk_fix_instrument.isChecked())

    def test_instrument_baseline_store_and_fix(self):
        self._open_panel()
        self._enter()
        editor = self.w.refine_editor
        idx = editor.cif_combo.findData(str(LAB6_CIF))
        editor.cif_combo.setCurrentIndex(idx)
        editor.run_btn.click()
        ok = _wait_until(lambda: editor.result is not None
                         and editor._task is None, timeout_ms=30000)
        self.assertTrue(ok, "第一轮精修没有完成")
        self.assertTrue(editor.save_instrument_btn.isEnabled())

        with mock.patch.object(refine_mod.QInputDialog, "getText",
                               return_value=("LaB6 test", True)):
            editor.save_instrument_btn.click()
        QApplication.processEvents()
        self.assertIsNotNone(editor._instrument)
        self.assertEqual(editor._instrument_name, "LaB6 test")
        self.assertEqual(self.w.instrument_baseline_name, "LaB6 test")
        self.assertTrue(editor.chk_fix_instrument.isEnabled())
        self.assertTrue(editor.chk_fix_instrument.isChecked())
        baseline = dict(editor._instrument["params"])
        self.assertFalse(editor.chk_instr.isEnabled(),
                         "固定仪器后不再单独精修仪器峰形")

        # 2026-11-05：基线要落盘（临时文件；W-H/下次启动会读回）
        from xrd_toolkit.services.instrument_baseline import (
            baseline_path, load_baseline)
        self.assertEqual(Path(baseline_path()), self._baseline_path)
        self.assertTrue(self._baseline_path.is_file())
        saved = load_baseline()
        self.assertIsNotNone(saved)
        self.assertEqual(saved["params"], baseline)
        self.assertEqual(saved["source"], LAB6_CIF.name)

        editor.run_btn.click()
        ok = _wait_until(lambda: editor.run_btn.isEnabled()
                         and editor._task is None, timeout_ms=30000)
        self.assertTrue(ok, "第二轮精修没有完成")
        for name, value in baseline.items():
            self.assertAlmostEqual(editor.result.initial[name], value,
                                   places=6, msg=name)

    def test_saved_baseline_loads_in_new_window(self):
        """落盘的基线在下次 create_window 时自动读回（2026-11-05）。"""
        from xrd_toolkit.services.instrument_baseline import save_baseline
        save_baseline({
            "params": {"zero": 0.0, "u": 0.0, "v": 0.0,
                       "w": 1.8, "x": 0.0, "y": 0.0},
            "wavelength": 0.1223,
            "source": "LaB6.cif",
        }, path=self._baseline_path)

        self.w.close()
        QApplication.processEvents()
        self.w = create_window()
        self.w.show()
        QApplication.processEvents()
        self.assertIsNotNone(self.w.instrument_baseline)
        self.assertAlmostEqual(
            self.w.instrument_baseline["params"]["w"], 1.8)
        self._enter()
        editor = self.w.refine_editor
        self.assertIsNotNone(editor._instrument)
        self.assertIn("仪器基线：", editor.instrument_label.text())
        self.assertTrue(editor.chk_fix_instrument.isEnabled())

    def test_refine_baseline_dropdown_remembers_last_choice(self):
        """仪器下拉记住上次选择：选过「不使用已保存基线」后重启不再选回 LaB₆。"""
        from xrd_toolkit.services.instrument_baseline import (
            active_baseline_name, load_baseline, save_named_baseline)
        save_named_baseline("LaB6", {
            "params": {"zero": 0.0, "u": 0.0, "v": 0.0,
                       "w": 1.0, "x": 0.0, "y": 0.0},
            "wavelength": 0.1223, "source": "LaB6.cif",
        }, path=self._baseline_path)
        save_named_baseline("Cu", {
            "params": {"zero": 0.0, "u": 0.0, "v": 0.0,
                       "w": 2.0, "x": 0.0, "y": 0.0},
            "wavelength": 0.1223, "source": "Cu.cif",
        }, path=self._baseline_path)
        self.w.close()
        QApplication.processEvents()
        self.w = create_window()
        self.w.show()
        QApplication.processEvents()
        self._enter()
        editor = self.w.refine_editor
        self.assertEqual(editor.baseline_combo.currentData(), "Cu")
        idx = editor.baseline_combo.findData("")
        self.assertGreaterEqual(idx, 0)
        editor.baseline_combo.setCurrentIndex(idx)
        QApplication.processEvents()
        self.assertEqual(active_baseline_name(self._baseline_path), "")
        self.assertIsNone(load_baseline(self._baseline_path))
        # 重启后应记住“不使用”，不能退回第一份 LaB6
        self.w.close()
        QApplication.processEvents()
        self.w = create_window()
        self.w.show()
        QApplication.processEvents()
        self._enter()
        editor2 = self.w.refine_editor
        self.assertEqual(editor2.baseline_combo.currentData(), "",
                         "上次选『不使用已保存基线』重启后应保持，不再默认 LaB6")
        self.assertIsNone(editor2._instrument)
        self.assertFalse(editor2.chk_fix_instrument.isChecked())

    def test_extra_phase_options_dialog_shows_full_wrapped_text(self):
        """其他相 [选项…] 弹窗的换行说明要按宽度撑高，不能被裁掉。"""
        from PySide6.QtWidgets import QDialog
        from xrd_toolkit.gui.panel_widgets import _WrappedLabel
        self._enter()
        editor = self.w.refine_editor
        al = ROOT / "data" / "phase_library" / "Al_fcc.cif"
        self.assertTrue(editor.add_extra_phase(al))
        editor.extra_list.setCurrentRow(0)
        seen = {}

        def fake_exec(dlg):
            dlg.show()
            QApplication.processEvents()
            seen["dlg"] = dlg
            labels = dlg.findChildren(_WrappedLabel)
            seen["labels"] = [
                (lb.text(), lb.width(), lb.height(),
                 lb.heightForWidth(lb.width())) for lb in labels]
            dlg.hide()
            return QDialog.Rejected

        with mock.patch.object(QDialog, "exec", fake_exec):
            editor._edit_extra_options()
        self.assertIn("dlg", seen)
        self.assertGreaterEqual(seen["dlg"].width(), 380)
        self.assertEqual(len(seen["labels"]), 2)
        for text, width, height, need in seen["labels"]:
            self.assertTrue(text.strip())
            self.assertGreaterEqual(
                height, need, f"说明文字被裁（需要 {need}px，实际 {height}px）")

    def test_instrument_off_still_refines_constant_width(self):
        """关整套仪器峰形时仍修常数 W，避免窄峰固定初值导致 Rwp 虚高。"""
        self._enter()
        editor = self.w.refine_editor
        editor.chk_instr.setChecked(False)
        free = editor._free_params()
        self.assertIn("w", free)
        self.assertNotIn("u", free)
        editor.chk_instr.setChecked(True)
        free = editor._free_params()
        for name in ("u", "v", "w", "x", "y"):
            self.assertIn(name, free)

    def test_cell_free_by_system(self):
        """界面按晶系只放开允许的晶胞参数（2026-12-07）。"""
        from xrd_toolkit.simulation import core
        from xrd_toolkit.gui.refine_workbench import _cell_free
        hexa = core.load_structure(
            str(ROOT / "data" / "structures" / "Al2O3_1000032.cif"))
        free, note = _cell_free(hexa, ["zero", "a", "b", "c"])
        self.assertIn("a", free)
        self.assertIn("c", free)
        self.assertNotIn("b", free)
        self.assertIn("hexagonal", note)
        mono = core.load_structure(
            str(ROOT / "data" / "structures" / "Li2CO3_impurity.cif"))
        free, _note = _cell_free(
            mono, ["zero", "a", "b", "c", "alpha", "beta", "gamma"])
        self.assertEqual([n for n in free if n != "zero"],
                         ["a", "b", "c", "beta"])

    def test_extra_options_dialog_roundtrip(self):
        """额外相选项：结构因子/晶胞/Size/B 能存回 _extra_options。"""
        self._enter()
        editor = self.w.refine_editor
        self.assertTrue(editor.add_extra_phase(AL_CIF))
        editor.extra_list.setCurrentRow(0)
        editor._extra_options[str(AL_CIF)] = {
            "refine_intensities": False,
            "refine_cell": True,
            "free": ["size_um", "b_iso"],
        }
        with mock.patch.object(refine_mod.QDialog, "exec",
                               return_value=refine_mod.QDialog.Accepted):
            editor._edit_extra_options()
        opts = editor._extra_options[str(AL_CIF)]
        self.assertFalse(opts["refine_intensities"])
        self.assertTrue(opts["refine_cell"])
        self.assertEqual(opts["free"], ["size_um", "b_iso"])

    def test_switch_named_baseline_updates_current(self):
        """多份命名基线：下拉切换立即改窗口/W-H 用的那一份。"""
        from xrd_toolkit.services.instrument_baseline import (
            load_baseline, save_named_baseline)
        save_named_baseline("A", {
            "params": {"zero": 0.0, "u": 0.0, "v": 0.0,
                       "w": 1.0, "x": 0.0, "y": 0.0},
            "wavelength": 0.1223, "source": "a.cif",
        }, path=self._baseline_path)
        save_named_baseline("B", {
            "params": {"zero": 0.0, "u": 0.0, "v": 0.0,
                       "w": 2.0, "x": 0.0, "y": 0.0},
            "wavelength": 0.1223, "source": "b.cif",
        }, path=self._baseline_path)
        self.w.close()
        QApplication.processEvents()
        self.w = create_window()
        self.w.show()
        QApplication.processEvents()
        self.assertEqual(self.w.instrument_baseline_name, "B")
        self._enter()
        editor = self.w.refine_editor
        idx = editor.baseline_combo.findData("A")
        self.assertGreaterEqual(idx, 0)
        editor.baseline_combo.setCurrentIndex(idx)
        QApplication.processEvents()
        self.assertEqual(editor._instrument_name, "A")
        self.assertAlmostEqual(editor._instrument["params"]["w"], 1.0)
        self.assertEqual(self.w.instrument_baseline_name, "A")
        self.assertAlmostEqual(load_baseline()["params"]["w"], 1.0)

    def test_cell_angle_warning_for_narrow_low_symmetry(self):
        """单斜/三斜窄 2θ：提示角度可能不可辨识；高对称不提示。"""
        import numpy as np
        from xrd_toolkit.simulation import core
        self._enter()
        editor = self.w.refine_editor
        mono = ROOT / "data" / "structures" / "Li2CO3_impurity.cif"
        cubic = ROOT / "data" / "structures" / "LaB6_1000055.cif"
        tth = np.linspace(10.0, 25.0, 301)
        y = (100.0
             + 500.0 * np.exp(-0.5 * ((tth - 12.0) / 0.05) ** 2)
             + 400.0 * np.exp(-0.5 * ((tth - 18.0) / 0.05) ** 2))
        warning = editor._cell_angle_warning(str(mono), tth, y, 1.5406)
        self.assertIn("角度可能不可辨识", warning)
        self.assertEqual(
            editor._cell_angle_warning(str(cubic), tth, y, 1.5406), "")
        self.assertIn("其他相", editor.extra_btn.text())
        self.assertNotIn("额外相", editor.extra_btn.text())

    def test_window_baseline_reaches_workbench(self):
        """窗口属性里的基线（启动读回/别的窗口）在进工作台时显示出来。"""
        self.w.instrument_baseline = {
            "params": {"zero": 0.0, "u": 0.1, "v": 0.0,
                       "w": 1.9, "x": 0.0, "y": 0.0},
            "wavelength": 0.1223,
            "source": "LaB6.cif",
        }
        self._enter()
        editor = self.w.refine_editor
        self.assertIsNotNone(editor._instrument)
        self.assertIn("1.9", editor.instrument_label.text())
        self.assertTrue(editor.chk_fix_instrument.isEnabled())


if __name__ == "__main__":
    unittest.main()
