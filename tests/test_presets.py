"""项目预设（B1）：内置/用户层、读写、活动预设与缺字段回退。

这些测试只碰 `presets.py` 的纯函数和临时文件，不建窗口；GUI 侧的
下拉/保存/应用在 test_gui_presets.py。
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from xrd_toolkit import presets  # noqa: E402
from xrd_toolkit.config import DEFAULT_CONFIG  # noqa: E402
from xrd_toolkit.services import recipes  # noqa: E402


def _tmp_path():
    folder = tempfile.mkdtemp()
    return Path(folder) / "presets_user.json"


class TestPresetService(unittest.TestCase):
    def test_builtin_default_resolves(self):
        preset = presets.get_preset(presets.DEFAULT_PRESET_NAME)
        self.assertEqual(preset["geometry"], "lmfp1_lab6")
        self.assertEqual(preset["second_phase_cif"], "")
        # 内置方案只放样品元素；衬底/第二相不再写死在默认里。
        self.assertEqual(preset["sample_elements"], "Li Mn Fe P O")
        self.assertIn(presets.DEFAULT_PRESET_NAME,
                      presets.preset_names())
        self.assertTrue(presets.is_builtin(presets.DEFAULT_PRESET_NAME))

    def test_save_read_and_active_roundtrip(self):
        path = _tmp_path()
        values = {
            "geometry": "lmfp1_lab6", "second_phase_cif": "",
            "insitu_dir": "~/frames", "insitu_mask_name": "",
            "phase_library": "/tmp/library",
            "sample_elements": "Li Mn Fe P O",
        }
        self.assertTrue(presets.save_user_preset("我的项目", values,
                                                 path=path))
        self.assertIn("我的项目", presets.preset_names(path))
        preset = presets.get_preset("我的项目", path)
        self.assertEqual(preset["insitu_dir"], "~/frames")
        self.assertEqual(preset["phase_library"], "/tmp/library")
        self.assertEqual(preset["sample_elements"], "Li Mn Fe P O")
        # 再存同名 = 覆盖
        self.assertFalse(presets.save_user_preset("我的项目", values,
                                                  path=path))
        presets.set_active_preset("我的项目", path)
        self.assertEqual(presets.active_preset_name(path), "我的项目")

    def test_missing_fields_stay_empty(self):
        """缺字段 = 未设置：不再补 LMFP 的几何/目录/掩膜。"""
        path = _tmp_path()
        presets.save_user_preset("稀疏预设",
                                 {"geometry": "lmfp1_lab6"}, path=path)
        preset = presets.get_preset("稀疏预设", path)
        self.assertEqual(preset["geometry"], "lmfp1_lab6")
        self.assertEqual(preset["second_phase_cif"], "")
        self.assertEqual(preset["insitu_dir"], "")
        self.assertEqual(preset["insitu_mask_name"], "")
        self.assertEqual(preset["phase_library"], "")
        # 旧预设/没写这一项 = 不筛，不能被补成 LMFP 的元素表
        self.assertEqual(preset["sample_elements"], "")
        self.assertIsNone(preset["processing"])
        self.assertEqual(preset["mask_recipe"], "")

    def test_no_preset_selected_returns_blank(self):
        """没有选择方案时所有字段为空，几何也不落到 LMFP 条目。"""
        preset = presets.get_preset(None)
        self.assertEqual(preset["name"], "")
        for key in ("geometry", "second_phase_cif", "insitu_dir",
                    "insitu_mask_name", "phase_library", "sample_elements"):
            self.assertEqual(preset[key], "", key)
        self.assertEqual(preset["warnings"], [])

    def test_empty_geometry_is_not_a_warning(self):
        preset = presets.resolve_preset({"name": "空几何"})
        self.assertEqual(preset["geometry"], "")
        self.assertEqual(preset["warnings"], [])

    def test_bad_geometry_falls_back_with_warning(self):
        preset = presets.resolve_preset(
            {"name": "坏几何", "geometry": "does-not-exist"})
        self.assertEqual(preset["geometry"], DEFAULT_CONFIG)
        self.assertTrue(preset["warnings"])

    def test_builtin_cannot_be_overwritten_or_removed(self):
        path = _tmp_path()
        with self.assertRaises(ValueError):
            presets.save_user_preset(presets.DEFAULT_PRESET_NAME,
                                     {"geometry": "lmfp1_lab6"}, path=path)
        with self.assertRaises(ValueError):
            presets.remove_user_preset(presets.DEFAULT_PRESET_NAME, path=path)

    def test_remove_active_clears_selection(self):
        path = _tmp_path()
        presets.save_user_preset("临时", {"geometry": "lmfp1_lab6"},
                                 path=path)
        presets.set_active_preset("临时", path)
        self.assertTrue(presets.remove_user_preset("临时", path=path))
        # 删掉当前用户方案后 active 清空 → 回到默认实验室内置方案
        self.assertEqual(presets.active_preset_name(path),
                         presets.LAB_PRESET_NAME)

    def test_corrupt_file_ignored_with_warning(self):
        path = _tmp_path()
        path.write_text("{not json", encoding="utf-8")
        with redirect_stderr(io.StringIO()) as buf:
            names = presets.preset_names(path)
            active = presets.active_preset_name(path)
        self.assertEqual(names, [presets.LAB_PRESET_NAME,
                                 presets.DEFAULT_PRESET_NAME])
        self.assertEqual(active, presets.LAB_PRESET_NAME)
        self.assertIn("读取失败", buf.getvalue())

    def test_legacy_plain_dict_file(self):
        path = _tmp_path()
        path.write_text(json.dumps({
            "旧预设": {"geometry": "lmfp1_lab6", "insitu_dir": "~/old"}
        }, ensure_ascii=False), encoding="utf-8")
        self.assertIn("旧预设", presets.preset_names(path))
        self.assertEqual(presets.get_preset("旧预设", path)["insitu_dir"],
                         "~/old")
        self.assertEqual(presets.active_preset_name(path),
                         presets.LAB_PRESET_NAME)

    def test_phase_library_falls_back_to_builtin(self):
        from xrd_toolkit import paths
        self.assertEqual(
            presets.preset_phase_library({"phase_library": ""}),
            paths.phase_library_dir())
        got = presets.preset_phase_library(
            {"phase_library": "/definitely/not/a/dir"})
        self.assertEqual(got, paths.phase_library_dir())

    def test_processing_and_mask_roundtrip(self):
        """可选两项随预设存取；配方归一化但不带 created 时间戳。"""
        path = _tmp_path()
        processing = {
            "mode": "anchor", "window_deg": 2.0, "anchor_method": "pchip",
            "clip": True, "anchors": [[3.0, 100.0], [4.5, 90.0]],
            "smooth_deg": 0.15, "smooth_method": "boxcar",
            "smooth_order": 3, "cut_ranges": [[2.0, 3.0]],
        }
        values = {
            "geometry": "lmfp1_lab6", "second_phase_cif": "",
            "insitu_dir": "", "insitu_mask_name": "", "phase_library": "",
            "processing": processing,
            "mask_recipe": "~/masks/lmfp.mask.npz",
        }
        presets.save_user_preset("带配方", values, path=path)
        preset = presets.get_preset("带配方", path)
        self.assertEqual(preset["processing"]["mode"], "anchor")
        self.assertEqual(preset["processing"]["anchors"],
                         [[3.0, 100.0], [4.5, 90.0]])
        self.assertEqual(preset["processing"]["smooth_deg"], 0.15)
        self.assertNotIn("created", preset["processing"])
        self.assertEqual(preset["mask_recipe"], "~/masks/lmfp.mask.npz")

        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 2)
        self.assertEqual(raw["presets"]["带配方"]["processing"]["mode"],
                         "anchor")
        self.assertEqual(raw["presets"]["带配方"]["mask_recipe"],
                         "~/masks/lmfp.mask.npz")

    def test_refine_recipe_accepts_flat_background(self):
        cleaned = presets._clean_refine_recipe({"bg_mode": "auto_flat"})
        self.assertEqual(cleaned["bg_mode"], "auto_flat")
        self.assertIsNone(presets._clean_refine_recipe({"bg_mode": "bogus"}))

    def test_processing_only_when_meaningful(self):
        """全关 / 空扫相减不算配方；只开平滑/裁剪仍然算。"""
        path = _tmp_path()
        base = {"geometry": "lmfp1_lab6"}
        presets.save_user_preset(
            "全关", {**base, "processing": {"mode": "off"}}, path=path)
        presets.save_user_preset(
            "空扫", {**base, "processing": {"mode": "blank"}}, path=path)
        presets.save_user_preset(
            "空扫加平滑", {**base, "processing": {"mode": "blank",
                                                "smooth_deg": 0.2}}, path=path)
        presets.save_user_preset(
            "只平滑", {**base, "processing": {"mode": "off",
                                             "smooth_deg": 0.2}}, path=path)
        self.assertIsNone(presets.get_preset("全关", path)["processing"])
        self.assertIsNone(presets.get_preset("空扫", path)["processing"])
        self.assertIsNone(
            presets.get_preset("空扫加平滑", path)["processing"])
        self.assertEqual(
            presets.get_preset("只平滑", path)["processing"]["smooth_deg"],
            0.2)

    def test_migrate_legacy_recipes_once(self):
        """旧 recipes.json 的命名设置迁成用户预设；空扫/全关跳过，只迁一次。"""
        path = _tmp_path()
        old_store = recipes.STORE
        recipes.STORE = path.parent / "recipes.json"
        self.addCleanup(setattr, recipes, "STORE", old_store)
        recipes.save("旧方案", {"mode": "auto", "window_deg": 2.0,
                                "anchors": [[3.0, 1.0]]})
        recipes.save("空扫", {"mode": "blank"})
        self.assertEqual(presets.migrate_legacy_recipes(path), 1)
        preset = presets.get_preset("旧方案", path)
        self.assertEqual(preset["processing"]["mode"], "auto")
        self.assertEqual(preset["geometry"], presets.DEFAULTS["geometry"])
        self.assertNotIn("空扫", presets.preset_names(path))
        # 第二次不再重复导入
        self.assertEqual(presets.migrate_legacy_recipes(path), 0)
        self.assertEqual(presets.get_preset("旧方案", path)["processing"],
                         preset["processing"])

    def test_migration_does_not_overwrite_existing_preset(self):
        path = _tmp_path()
        old_store = recipes.STORE
        recipes.STORE = path.parent / "recipes.json"
        self.addCleanup(setattr, recipes, "STORE", old_store)
        recipes.save("同名", {"mode": "auto"})
        presets.save_user_preset(
            "同名", {"geometry": "lmfp1_lab6", "insitu_dir": "~/keep"},
            path=path)
        self.assertEqual(presets.migrate_legacy_recipes(path), 0)
        self.assertEqual(presets.get_preset("同名", path)["insitu_dir"],
                         "~/keep")

    def test_old_file_without_optional_fields(self):
        """version 1 文件读进来：两个可选字段保持未设置，不补 LMFP 默认。"""
        path = _tmp_path()
        path.write_text(json.dumps({
            "version": 1, "active": "旧预设",
            "presets": {"旧预设": {"geometry": "lmfp1_lab6"}},
        }, ensure_ascii=False), encoding="utf-8")
        preset = presets.get_preset("旧预设", path)
        self.assertIsNone(preset["processing"])
        self.assertEqual(preset["mask_recipe"], "")

    def test_two_state_elements_roundtrip(self):
        """一定有 / 可能有分开存；旧单表读成"一定有"，并集字段同步。"""
        path = _tmp_path()
        presets.save_user_preset("两态", {
            "geometry": "lmfp1_lab6",
            "sample_elements_required": "Li Fe P O",
            "sample_elements_possible": "Al Mn",
        }, path=path)
        preset = presets.get_preset("两态", path)
        self.assertEqual(preset["sample_elements_required"], "Li Fe P O")
        self.assertEqual(preset["sample_elements_possible"], "Al Mn")
        self.assertEqual(preset["sample_elements"], "Li Fe P O Al Mn")

        presets.save_user_preset("旧单表", {
            "geometry": "lmfp1_lab6", "sample_elements": "Li Mn Fe",
        }, path=path)
        old = presets.get_preset("旧单表", path)
        self.assertEqual(old["sample_elements_required"], "Li Mn Fe")
        self.assertEqual(old["sample_elements_possible"], "")
        self.assertEqual(old["sample_elements"], "Li Mn Fe")

    def test_builtin_elements_split(self):
        preset = presets.get_preset(presets.DEFAULT_PRESET_NAME)
        self.assertEqual(preset["sample_elements_required"], "Li Mn Fe P O")
        self.assertEqual(preset["sample_elements_possible"], "")

    def test_mask_ref_resolution(self):
        """掩膜引用：名字去 outputs/masks 找，路径原样；反写时同名只存名字。"""
        from pathlib import Path
        from xrd_toolkit import paths
        root = paths.default_outputs_dir() / "masks"
        named = presets.resolve_mask_ref("m.mask.npz")
        self.assertEqual(named, root / "m.mask.npz")
        absolute = root / "m.mask.npz"
        self.assertEqual(presets.resolve_mask_ref(str(absolute)), absolute)
        self.assertEqual(presets.mask_ref(absolute), "m.mask.npz")
        outside = Path("/tmp/other/elsewhere.mask.npz")
        self.assertEqual(presets.mask_ref(outside), str(outside))


if __name__ == "__main__":
    unittest.main()


class TestScenesAndLabBuiltin(unittest.TestCase):
    """2026-12-16：两个内置方案（默认实验室 1D + LMFP 同步辐射）+ scene 字段。"""

    def test_lab_builtin_is_default_and_readonly(self):
        self.assertEqual(presets.LAB_PRESET_NAME, "实验室 1D · Cu Kα")
        preset = presets.get_preset(presets.LAB_PRESET_NAME)
        self.assertEqual(preset["scene"], presets.SCENE_LAB_1D)
        self.assertEqual(preset["geometry"], "cu_lab_1d")
        self.assertEqual(preset["sample_elements"], "")
        self.assertIsNone(preset["processing"])
        self.assertTrue(presets.is_builtin(presets.LAB_PRESET_NAME))
        self.assertEqual(presets.DEFAULT_ACTIVE_PRESET,
                         presets.LAB_PRESET_NAME)

    def test_sync_builtin_scene(self):
        preset = presets.get_preset(presets.DEFAULT_PRESET_NAME)
        self.assertEqual(preset["scene"], presets.SCENE_SYNCHROTRON_2D)
        self.assertEqual(preset["geometry"], "lmfp1_lab6")

    def test_default_active_is_lab_when_no_record(self):
        path = _tmp_path()
        self.assertEqual(presets.active_preset_name(path),
                         presets.LAB_PRESET_NAME)

    def test_scene_inferred_from_geometry_for_old_presets(self):
        self.assertEqual(presets.scene_of({"geometry": "cu_lab_1d"}),
                         presets.SCENE_LAB_1D)
        self.assertEqual(presets.scene_of({"geometry": "co_lab_1d"}),
                         presets.SCENE_LAB_1D)
        self.assertEqual(presets.scene_of({"geometry": "lmfp1_lab6"}),
                         presets.SCENE_SYNCHROTRON_2D)
        self.assertEqual(presets.scene_of({"geometry": ""}),
                         presets.SCENE_LAB_1D)

    def test_scene_roundtrip_in_user_preset(self):
        path = _tmp_path()
        presets.save_user_preset("同步测试", {
            "scene": presets.SCENE_SYNCHROTRON_2D,
            "geometry": "lmfp1_lab6",
        }, path=path)
        self.assertEqual(
            presets.get_preset("同步测试", path)["scene"],
            presets.SCENE_SYNCHROTRON_2D)
        presets.save_user_preset("实验室测试", {
            "geometry": "cu_lab_1d",
        }, path=path)
        self.assertEqual(
            presets.get_preset("实验室测试", path)["scene"],
            presets.SCENE_LAB_1D)

    def test_bad_geometry_falls_back_to_scene_default(self):
        preset = presets.resolve_preset({
            "name": "坏同步几何",
            "scene": presets.SCENE_SYNCHROTRON_2D,
            "geometry": "does-not-exist"})
        self.assertEqual(preset["geometry"], "lmfp1_lab6")
        lab = presets.resolve_preset({
            "name": "坏实验室几何",
            "scene": presets.SCENE_LAB_1D,
            "geometry": "does-not-exist"})
        self.assertEqual(lab["geometry"], "cu_lab_1d")
