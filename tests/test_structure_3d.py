"""3D 结构预览（structure_3d）单元测试。

覆盖：纯场景构建（初值/精修后坐标、占位、键、晶胞棱、元素配色/半径）、
mplot3d 组件（旋转/缩放/重置/显示开关/空场景）。
"""
import os
import sys
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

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


class TestStructure3DView(unittest.TestCase):
    def _scene(self):
        model = SiteModel(core.load_structure(CIF))
        orbit = model.orbit("Fe4")
        params = {name: 0.01 for name in orbit.params}
        params[orbit.occ_param] = orbit.base_occ * 0.8
        return s3d.build_structure_scene(model, params)

    def test_view_controls_and_toggles(self):
        view = s3d.Structure3DView()
        view.resize(900, 420)
        try:
            view.set_scene(self._scene())
            _APP.processEvents()
            self.assertTrue(view.scene["has_moved"])
            self.assertIn("元素：", view.legend_label.text())
            # 初始：单胞 + 键 + 原子 + 虚影 + 位移箭头
            self.assertGreaterEqual(len(view.ax.collections), 2)
            self.assertEqual(len(view.ax.texts), 3)  # a/b/c 轴标签
            self.assertEqual(view._zoom, 1.0)
            view.zoom_by(0.5)
            self.assertLess(view._zoom, 1.0)
            xlim_zoomed = view.ax.get_xlim()
            view.zoom_by(10.0)
            self.assertGreater(view._zoom, 1.0)
            self.assertNotAlmostEqual(view.ax.get_xlim()[1],
                                      xlim_zoomed[1])
            view.rotate_by(25.0, 10.0)
            self.assertAlmostEqual(view._elev, 30.0)
            self.assertAlmostEqual(view._azim, -30.0)
            view.reset_view()
            self.assertEqual(view._zoom, 1.0)
            self.assertAlmostEqual(view._elev, 20.0)
            self.assertAlmostEqual(view._azim, -55.0)
            # 显示开关只重画，不改变场景数据
            with_compare = len(view.ax.collections)
            view.chk_compare.setChecked(False)
            _APP.processEvents()
            self.assertLess(len(view.ax.collections), with_compare)
            with_bonds = len(view.ax.collections)
            view.chk_bonds.setChecked(False)
            _APP.processEvents()
            self.assertLess(len(view.ax.collections), with_bonds)
            view.chk_cell.setChecked(False)
            _APP.processEvents()
            self.assertEqual(len(view.ax.lines), 0)
            self.assertTrue(view.scene["has_moved"])
            # 清空
            view.set_scene(None)
            _APP.processEvents()
            self.assertIsNone(view.scene)
            self.assertEqual(view.legend_label.text(), "")
            self.assertEqual(len(view.ax.collections), 0)
        finally:
            view.close()
            _APP.processEvents()


if __name__ == "__main__":
    unittest.main()
