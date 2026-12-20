"""3D 结构预览（structure_3d）单元测试。

覆盖：纯场景构建（初值/精修后坐标、占位、键、晶胞棱、元素配色/半径）、
mplot3d 组件（旋转/缩放/重置/显示开关/空场景）。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from xrd_toolkit.simulation import core  # noqa: E402
from xrd_toolkit.simulation.site_model import SiteModel  # noqa: E402
from xrd_toolkit.gui import structure_3d as s3d  # noqa: E402

_APP = QApplication.instance() or QApplication([])
CIF = ROOT / "data" / "phase_library" / "LiFePO4_olivine.cif"


class TestStructure3DScene(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = SiteModel(core.load_structure(CIF))

    def test_element_color_and_radius_are_generic(self):
        self.assertEqual(s3d.element_color("Fe"), s3d.element_color("fe"))
        self.assertTrue(s3d.element_color("Fe").startswith("#"))
        # 任意未见符号也要有稳定的合法颜色，不依赖材料表
        c1 = s3d.element_color("Qz")
        self.assertEqual(c1, s3d.element_color("Qz"))
        self.assertRegex(c1, r"^#[0-9a-f]{6}$")
        self.assertGreater(s3d.element_radius("O"), 0.0)
        self.assertGreater(s3d.element_radius("Zz"), 0.0)

    def test_initial_scene_has_atoms_cell_bonds(self):
        scene = s3d.build_structure_scene(self.model)
        self.assertIsNotNone(scene)
        self.assertEqual(len(scene["atoms"]), len(self.model.structure))
        self.assertEqual(len(scene["cell_edges"]), 12)
        self.assertTrue(scene["bonds"])
        self.assertFalse(scene["has_moved"])
        for atom in scene["atoms"]:
            self.assertEqual(len(atom["initial_frac"]), 3)
            self.assertEqual(atom["final_frac"], atom["initial_frac"])
            self.assertAlmostEqual(atom["initial_occ"],
                                   atom["final_occ"])
        lo, hi = scene["bounds"]
        self.assertTrue(np.all(np.asarray(hi) >= np.asarray(lo)))

    def test_refined_scene_has_moved_atoms_and_occupancy(self):
        orbit = self.model.orbit("Fe4")
        params = {name: 0.002 for name in orbit.params}
        params[orbit.occ_param] = orbit.base_occ * 0.85
        scene = s3d.build_structure_scene(self.model, params)
        moved = [atom for atom in scene["atoms"] if atom["moved"]]
        self.assertTrue(scene["has_moved"])
        self.assertEqual(len(moved), len(orbit.indices))
        fe_atoms = [atom for atom in scene["atoms"]
                    if atom["element"] == "Fe"]
        for atom in fe_atoms:
            if atom["moved"]:
                self.assertAlmostEqual(atom["final_occ"],
                                       orbit.base_occ * 0.85, places=6)
            else:
                self.assertAlmostEqual(atom["final_occ"],
                                       atom["initial_occ"], places=6)
        # 占位只影响 Fe4，其他元素不动
        for atom in scene["atoms"]:
            if atom["element"] != "Fe":
                self.assertFalse(atom["moved"])

    def test_scene_none_for_missing_structure(self):
        self.assertIsNone(s3d.build_structure_scene(object()))

    def test_tiny_displacement_is_not_marked_moved(self):
        orbit = self.model.orbit("Fe4")
        params = {name: 1e-5 for name in orbit.params}
        scene = s3d.build_structure_scene(self.model, params)
        self.assertFalse(scene["has_moved"],
                         "极小位移按数值抖动处理，不画虚影/箭头")

    def test_line_occlusion_splits_hidden_and_visible_runs(self):
        """被原子挡住的线段判定为 hidden，球前方的线段保持可见。"""
        scene = s3d.build_structure_scene(self.model)
        proj = s3d._Projector(scene, 800, 500, 1.0, 20.0, -55.0)
        lattice = np.asarray(scene["lattice"], dtype=float)
        atom = scene["atoms"][0]
        atom_cart = np.asarray(atom["final_frac"], dtype=float) @ lattice
        atom_r = s3d._atom_world_radius(atom)
        sx, sy, depths, scales = proj.project(
            np.asarray([a["final_frac"] for a in scene["atoms"]],
                       dtype=float) @ lattice)
        world_r = np.asarray([s3d._atom_world_radius(a)
                              for a in scene["atoms"]])
        occ = (sx, sy, depths, world_r, float(proj.focal))
        behind_mid = atom_cart + proj.fwd * (atom_r + 1.2)
        halfline = proj.right * (atom_r * 0.5)
        hidden_runs = s3d._line_runs(behind_mid - halfline,
                                     behind_mid + halfline, proj, occ)
        self.assertTrue(any(flag for flag, _pts in hidden_runs),
                        "球后方穿过球影的线应出现隐藏段")
        front_mid = atom_cart - proj.fwd * (atom_r + 1.2)
        front_runs = s3d._line_runs(front_mid - halfline,
                                    front_mid + halfline, proj, occ)
        self.assertTrue(front_runs)
        self.assertFalse(any(flag for flag, _pts in front_runs),
                         "球前方的线不应被隐藏")


class TestStructure3DView(unittest.TestCase):
    def _scene(self):
        model = SiteModel(core.load_structure(CIF))
        orbit = model.orbit("Fe4")
        params = {name: 0.03 for name in orbit.params}
        params[orbit.occ_param] = orbit.base_occ * 0.8
        return s3d.build_structure_scene(model, params)

    def _paint(self, view):
        pix = view.grab()
        _APP.processEvents()
        return pix

    def test_view_controls_and_toggles(self):
        view = s3d.Structure3DView()
        view.resize(900, 420)
        try:
            view.set_scene(self._scene())
            pix = self._paint(view)
            self.assertFalse(pix.isNull())
            self.assertTrue(view.scene["has_moved"])
            self.assertIn("元素：", view.legend_label.text())
            self.assertEqual(view._draw_stats["atoms"],
                             len(view.scene["atoms"]))
            self.assertGreater(view._draw_stats["bonds"], 0)
            self.assertGreater(view._draw_stats["ghosts"], 0)
            self.assertGreater(view._draw_stats["arrows"], 0)
            self.assertGreater(view._draw_stats["hidden"], 0)
            self.assertEqual(view._zoom, 1.0)
            view.zoom_by(0.5)
            self.assertLess(view._zoom, 1.0)
            view.zoom_by(10.0)
            self.assertGreater(view._zoom, 1.0)
            view.rotate_by(25.0, 10.0)
            self.assertAlmostEqual(view._elev, 30.0)
            self.assertAlmostEqual(view._azim, -30.0)
            view.reset_view()
            self.assertEqual(view._zoom, 1.0)
            self.assertAlmostEqual(view._elev, 20.0)
            self.assertAlmostEqual(view._azim, -55.0)
            # 显示开关只重画，不改变场景数据
            self._paint(view)
            with_compare = view._draw_stats["items"]
            view.chk_compare.setChecked(False)
            self._paint(view)
            self.assertLess(view._draw_stats["items"], with_compare)
            self.assertEqual(view._draw_stats["ghosts"], 0)
            self.assertEqual(view._draw_stats["arrows"], 0)
            with_bonds = view._draw_stats["items"]
            view.chk_bonds.setChecked(False)
            self._paint(view)
            self.assertLess(view._draw_stats["items"], with_bonds)
            view.chk_cell.setChecked(False)
            self._paint(view)
            self.assertEqual(view._draw_stats["items"],
                             view._draw_stats["atoms"])
            self.assertEqual(view._draw_stats["atoms"],
                             len(view.scene["atoms"]))
            # 清空
            view.set_scene(None)
            self._paint(view)
            self.assertIsNone(view.scene)
            self.assertEqual(view.legend_label.text(), "")
            self.assertEqual(view._draw_stats["atoms"], 0)
        finally:
            view.close()
            _APP.processEvents()

    def test_perspective_and_shading_pixels(self):
        """球体/渐变小验证：场景有非白像素，缩放/旋转改变画面。"""
        view = s3d.Structure3DView()
        view.resize(640, 360)
        try:
            view.set_scene(self._scene())
            img1 = self._paint(view).toImage()
            view.rotate_by(40.0, 15.0)
            img2 = self._paint(view).toImage()
            self.assertNotEqual(img1, img2)
            nonwhite = 0
            for y in range(0, img1.height(), 5):
                for x in range(0, img1.width(), 5):
                    if QColor(img1.pixel(x, y)).lightness() < 245:
                        nonwhite += 1
            self.assertGreater(nonwhite, 20)
        finally:
            view.close()
            _APP.processEvents()

    def test_save_image_png_svg_scale_transparent_and_toggles(self):
        from PySide6.QtGui import QImage
        view = s3d.Structure3DView()
        view.resize(640, 360)
        view.show()
        _APP.processEvents()
        try:
            view.set_scene(self._scene())
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                png = view.save_image(root / "a.png", scale=1,
                                      show_bonds=False, show_cell=False,
                                      show_compare=False, legend=False)
                self.assertTrue(png.is_file())
                img = QImage(str(png))
                self.assertFalse(img.isNull())
                base_w, base_h = img.width(), img.height()
                self.assertGreater(base_w, 120)
                self.assertGreater(base_h, 80)
                png2 = view.save_image(root / "b.png", scale=2,
                                       transparent=True, legend=True)
                img2 = QImage(str(png2))
                self.assertAlmostEqual(img2.width(), base_w * 2, delta=2)
                self.assertAlmostEqual(img2.height(), base_h * 2, delta=2)
                # 透明背景角点 alpha 为 0
                self.assertEqual(img2.pixelColor(0, 0).alpha(), 0)
                svg = view.save_image(root / "c.svg", scale=1,
                                      show_bonds=True, show_cell=True,
                                      show_compare=True, legend=True)
                text = svg.read_text(encoding="utf-8")
                self.assertIn("<svg", text)
                # 导出不改变当前界面显示开关
                self.assertTrue(view.chk_bonds.isChecked())
                self.assertTrue(view.chk_cell.isChecked())
                self.assertTrue(view.chk_compare.isChecked())
        finally:
            view.close()
            _APP.processEvents()


if __name__ == "__main__":
    unittest.main()
