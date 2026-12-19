"""精修历次记录与对比（方案 A）的单元测试。

覆盖：轻量快照内容、最近 10 条裁剪、跨曲线/CIF/几何/选项警告、
共同/新增/移除参数与 esd、派生量（晶胞/体积/wt%）单列对比、
对比对话框的默认选择与切换。
"""
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from PySide6.QtWidgets import QApplication  # noqa: E402

from xrd_toolkit.gui.refine_history import (  # noqa: E402
    HISTORY_LIMIT, HistoryDialog, _cell_volume_abc, append_history,
    compare_entries, make_history_entry, normalize_history)

_APP = QApplication.instance() or QApplication([])


def _result(**overrides):
    """最小 FitResult 替身：只带快照/对比需要的属性。"""
    base = dict(
        params={"zero": 0.01, "w": 0.02, "a": 4.15, "scale": 1.0,
                "size_mix": 0.5, "strain_mix": 0.7,
                "intensity_a1": 0.03, "Al:a": 4.05,
                "coord_La1:x": 0.001},
        stderr={"zero": 0.002, "w": 0.001, "a": 0.003,
                "coord_La1:x": 0.0005, "Al:a": 0.004},
        initial={"zero": 0.0, "w": 0.01, "a": 4.1, "b": 4.1, "c": 4.1,
                 "alpha": 90.0, "beta": 90.0, "gamma": 90.0,
                 "Al:a": 4.0},
        rwp=5.20, rp=4.10, chi2=10.0, reduced_chi2=1.20,
        n_obs=100, n_params=5, success=True, message="ok",
        tth=np.linspace(2.0, 8.0, 100),
        phase_label="LaB6",
        phase_weight_note="crystalline only",
        phase_weights=[
            SimpleNamespace(label="LaB6", weight_percent=80.0,
                            warning=""),
            SimpleNamespace(label="Al", weight_percent=20.0, warning=""),
        ],
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _meta(**overrides):
    base = {
        "curve_key": "curve-1",
        "curve_title": "curve.txt",
        "cif": "/tmp/LaB6.cif",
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
        "baseline": "",
        "processed": False,
    }
    base.update(overrides)
    return base


def _entry(result=None, meta=None, note="", timestamp=1766200000.0,
           entry_id="e1"):
    return make_history_entry(
        result or _result(), meta or _meta(), note,
        timestamp=timestamp, entry_id=entry_id)


class TestHistorySnapshot(unittest.TestCase):
    def test_snapshot_is_lightweight_and_collects_context_params_derived(self):
        entry = _entry(note="首次")
        # 可 JSON 序列化，且不把曲线数组塞进记录
        text = json.dumps(entry, ensure_ascii=False)
        self.assertIn("LaB6.cif", text)
        self.assertNotIn("y_obs", text)
        self.assertNotIn("residual", text)
        ctx = entry["context"]
        self.assertEqual(ctx["curve_key"], "curve-1")
        self.assertEqual(ctx["cif_name"], "LaB6.cif")
        self.assertEqual(ctx["geometry"], "synch")
        self.assertEqual(ctx["wavelength"], 0.1223)
        self.assertEqual(ctx["free"], ["zero", "w", "a"])
        self.assertEqual(ctx["bg_mode"], "auto")
        self.assertAlmostEqual(ctx["bg_window"], 0.2)
        self.assertEqual(entry["note"], "首次")
        self.assertEqual(entry["data_range"],
                         {"min": 2.0, "max": 8.0, "n": 100})
        metrics = entry["metrics"]
        self.assertAlmostEqual(metrics["rwp"], 5.2)
        self.assertAlmostEqual(metrics["reduced_chi2"], 1.2)
        self.assertEqual(metrics["n_obs"], 100)
        self.assertTrue(metrics["success"])
        # 参数表口径：隐藏 scale/size_mix/strain_mix/intensity_a*，
        # 晶胞 a/b/c 与额外相 label:a 归入派生量不重复出现。
        params = entry["params"]
        for hidden in ("scale", "size_mix", "strain_mix",
                       "intensity_a1", "a", "Al:a"):
            self.assertNotIn(hidden, params)
        self.assertIn("zero", params)
        self.assertAlmostEqual(params["zero"]["value"], 0.01)
        self.assertAlmostEqual(params["zero"]["esd"], 0.002)
        self.assertIn("coord_La1:x", params)
        # 派生量单独保存：只列真正放开的晶胞（立方只列 a），不混初值；
        # 额外相晶胞精修列 a；wt% 相分数单列。
        derived = entry["derived"]
        self.assertAlmostEqual(derived["cell"]["a"]["value"], 4.15)
        self.assertAlmostEqual(derived["cell"]["a"]["esd"], 0.003)
        self.assertTrue(derived["cell"]["a"]["refined"])
        self.assertNotIn("b", derived["cell"])
        self.assertAlmostEqual(derived["cell"]["Al:a"]["value"], 4.05)
        self.assertAlmostEqual(derived["cell"]["Al:a"]["esd"], 0.004)
        self.assertIsNone(derived["volume"])
        weights = {row["label"]: row["value"]
                   for row in derived["phase_weights"]}
        self.assertAlmostEqual(weights["LaB6"], 80.0)
        self.assertAlmostEqual(weights["Al"], 20.0)

    def test_cell_not_refined_uses_initial_and_full_triclinic_gets_volume(self):
        fixed = _entry(
            result=_result(params={"zero": 0.01, "scale": 1.0}),
            entry_id="fixed")
        self.assertAlmostEqual(fixed["derived"]["cell"]["a"]["value"], 4.1)
        self.assertIsNone(fixed["derived"]["cell"]["a"]["esd"])
        self.assertFalse(fixed["derived"]["cell"]["a"]["refined"])
        self.assertIn("alpha", fixed["derived"]["cell"])
        triclinic = {
            "a": 5.0, "b": 6.0, "c": 7.0,
            "alpha": 80.0, "beta": 85.0, "gamma": 75.0,
        }
        full = _entry(
            result=_result(params={**triclinic, "zero": 0.01},
                           stderr={k: 0.001 for k in triclinic}),
            entry_id="tri")
        self.assertAlmostEqual(
            full["derived"]["volume"]["value"],
            _cell_volume_abc((5.0, 6.0, 7.0), (80.0, 85.0, 75.0)),
            places=8)
        self.assertEqual(set(full["derived"]["cell"]), set(triclinic))

    def test_single_phase_has_no_weights_and_nonfinite_becomes_none(self):
        result = _result(
            phase_weights=None, rwp=float("nan"),
            params={"zero": 0.01, "a": float("inf")},
            stderr={"zero": float("nan")},
            initial={"a": 4.0, "b": 4.0, "c": 4.0,
                     "alpha": 90.0, "beta": 90.0, "gamma": 90.0})
        entry = _entry(result=result)
        self.assertIsNone(entry["metrics"]["rwp"])
        self.assertIsNone(entry["params"]["zero"]["esd"])
        self.assertNotIn("a", entry["params"])
        self.assertEqual(entry["derived"]["phase_weights"], [])
        self.assertAlmostEqual(entry["derived"]["cell"]["a"]["value"], 4.0)
        json.dumps(entry, ensure_ascii=False)

    def test_history_limit_and_normalize(self):
        history = []
        for i in range(12):
            append_history(history, {"id": f"e{i}"}, HISTORY_LIMIT)
        self.assertEqual(len(history), 10)
        self.assertEqual(history[0]["id"], "e2")
        self.assertEqual(history[-1]["id"], "e11")
        normalized = normalize_history(
            [{"id": "a"}, "bad", None, {"id": "b"}] + [
                {"id": f"x{i}"} for i in range(12)])
        self.assertEqual(len(normalized), 10)
        self.assertEqual(normalized[-1]["id"], "x11")
        self.assertEqual(normalize_history(None), [])


class TestHistoryCompare(unittest.TestCase):
    def test_same_input_compares_metrics_params_and_derived(self):
        a = _entry(
            result=_result(
                rwp=5.20, rp=4.10, reduced_chi2=1.20,
                params={"zero": 0.01, "w": 0.02, "a": 4.15,
                        "coord_La1:x": 0.001},
                stderr={"zero": 0.002, "w": 0.001, "a": 0.003,
                        "coord_La1:x": 0.0005},
                phase_weights=[
                    SimpleNamespace(label="LaB6", weight_percent=80.0,
                                    warning=""),
                    SimpleNamespace(label="Al", weight_percent=20.0,
                                    warning=""),
                ]),
            entry_id="a")
        b = _entry(
            result=_result(
                rwp=4.70, rp=3.80, reduced_chi2=1.05,
                params={"zero": 0.012, "size_um": 2.5, "a": 4.16,
                        "coord_La1:x": 0.0012},
                stderr={"zero": 0.003, "size_um": 0.4, "a": 0.002,
                        "coord_La1:x": 0.0004},
                initial={"zero": 0.0, "a": 4.1, "b": 4.1, "c": 4.1,
                         "alpha": 90.0, "beta": 90.0, "gamma": 90.0},
                phase_weights=[
                    SimpleNamespace(label="LaB6", weight_percent=81.5,
                                    warning=""),
                    SimpleNamespace(label="Al", weight_percent=17.5,
                                    warning=""),
                    SimpleNamespace(label="Fe", weight_percent=1.0,
                                    warning=""),
                ],
                phase_label="LaB6"),
            entry_id="b")
        cmp = compare_entries(a, b)
        self.assertFalse(cmp["same_record"])
        self.assertEqual(cmp["warnings"], [])
        self.assertEqual(cmp["input_diffs"], [])
        # 指标 Δ = B − A
        metrics = {row["key"]: row for row in cmp["metrics"]}
        self.assertAlmostEqual(metrics["rwp"]["delta"], -0.5)
        self.assertAlmostEqual(metrics["rp"]["delta"], -0.3)
        self.assertAlmostEqual(metrics["reduced_chi2"]["delta"], -0.15)
        self.assertTrue(metrics["rwp"]["lower_better"])
        # 参数：共同在前，新增（仅 B）/ 移除（仅 A）都列出且带 esd
        params = {row["name"]: row for row in cmp["params"]}
        self.assertEqual(params["zero"]["status"], "common")
        self.assertAlmostEqual(params["zero"]["a"], 0.01)
        self.assertAlmostEqual(params["zero"]["b"], 0.012)
        self.assertAlmostEqual(params["zero"]["b_esd"], 0.003)
        self.assertAlmostEqual(params["zero"]["delta"], 0.002)
        self.assertEqual(params["w"]["status"], "removed")
        self.assertAlmostEqual(params["w"]["a_esd"], 0.001)
        self.assertIsNone(params["w"]["b"])
        self.assertEqual(params["size_um"]["status"], "added")
        self.assertAlmostEqual(params["size_um"]["b_esd"], 0.4)
        # 状态排序：共同 → 新增 → 移除
        statuses = [row["status"] for row in cmp["params"]]
        self.assertEqual(statuses[0], "common")
        self.assertLess(statuses.index("added"), statuses.index("removed"))
        # 派生量：晶胞 + 体积 + 相分数单列，不混进参数表
        self.assertNotIn("a", params)
        derived = {(row["category"], row["name"]): row
                   for row in cmp["derived"]}
        cell_a = derived[("晶胞", "a")]
        self.assertEqual(cell_a["unit"], "Å")
        self.assertAlmostEqual(cell_a["delta"], 0.01)
        self.assertEqual(cell_a["status"], "common")
        # 只放开一个晶胞参数时不硬算体积
        self.assertNotIn(("晶胞", "V"), derived)
        wt = derived[("相分数", "LaB6")]
        self.assertEqual(wt["unit"], "wt%")
        self.assertAlmostEqual(wt["delta"], 1.5)
        self.assertEqual(wt["fmt"], "wt")
        fe = derived[("相分数", "Fe")]
        self.assertEqual(fe["status"], "added")
        self.assertAlmostEqual(fe["b"], 1.0)
        # 单相 vs 多相提示
        single = _entry(result=_result(phase_weights=None), entry_id="s")
        note_cmp = compare_entries(single, single)
        self.assertTrue(note_cmp["same_record"])
        self.assertTrue(any("同一条记录" in w
                            for w in note_cmp["warnings"]))
        self.assertTrue(note_cmp["derived_notes"])

    def test_cross_input_and_option_changes_are_warned(self):
        a = _entry(entry_id="a")
        meta_b = _meta(
            curve_key="curve-2", curve_title="other.txt",
            cif="/tmp/Al.cif",
            geometry="lab", geometry_label="Cu lab",
            wavelength=1.5406,
            free=["zero", "w", "u", "v"],
            lebail=True, fixed=True, baseline="LaB6 baseline",
            intensity_poly=2, bg_mode="auto", bg_window=1.5,
            extra_paths=["/tmp/Al.cif"], extra_lebail=False,
            processed=True)
        b = _entry(
            result=_result(tth=np.linspace(5.0, 90.0, 200), n_obs=200),
            meta=meta_b, entry_id="b")
        cmp = compare_entries(a, b)
        joined_in = "；".join(cmp["input_diffs"])
        for phrase in ("曲线不同", "CIF 不同", "几何/波长不同",
                       "数据来源不同", "数据范围/点数不同",
                       "其他相不同"):
            self.assertIn(phrase, joined_in)
        joined_opt = "；".join(cmp["option_diffs"])
        for phrase in ("自由参数不同", "精修模式不同",
                       "固定仪器不同", "强度多项式不同",
                       "背景设置不同", "其他相默认 Le Bail 不同"):
            self.assertIn(phrase, joined_opt)
        warnings = "\n".join(cmp["warnings"])
        self.assertIn("输入/几何不同", warnings)
        self.assertIn("不能直接横向比较", warnings)
        self.assertIn("精修选项/背景设置不同", warnings)
        self.assertIn("不代表精度进步", warnings)
        # 同一条记录重复选择明确提示
        same = compare_entries(a, a)
        self.assertTrue(same["same_record"])
        self.assertTrue(any("同一条记录" in w for w in same["warnings"]))
        # 两次都是处理产物：额外提醒等权权重仅相对参考
        pa = _entry(meta=_meta(processed=True), entry_id="p1")
        pb = _entry(meta=_meta(processed=True), entry_id="p2")
        proc = compare_entries(pa, pb)
        self.assertTrue(any("处理产物" in w for w in proc["warnings"]))

    def test_background_window_and_fixed_baseline_diffs(self):
        a = _entry(meta=_meta(bg_window=0.2, fixed=True,
                              baseline="A"), entry_id="a")
        b = _entry(meta=_meta(bg_window=0.25, fixed=True,
                              baseline="B"), entry_id="b")
        cmp = compare_entries(a, b)
        joined = "；".join(cmp["option_diffs"])
        self.assertIn("背景设置不同", joined)
        self.assertIn("0.20°", joined)
        self.assertIn("0.25°", joined)
        self.assertIn("固定仪器基线不同", joined)
        # 相同设置不误报
        same = compare_entries(a, _entry(meta=_meta(
            bg_window=0.2, fixed=True, baseline="A"), entry_id="c"))
        self.assertEqual(same["option_diffs"], [])


class TestHistoryDialog(unittest.TestCase):
    def test_dialog_defaults_switching_and_empty_state(self):
        e1 = _entry(result=_result(rwp=6.0), entry_id="e1",
                    timestamp=1766200000.0)
        e2 = _entry(result=_result(rwp=5.0), entry_id="e2",
                    timestamp=1766200100.0)
        e3 = _entry(
            result=_result(rwp=4.0), meta=_meta(
                curve_key="curve-2", curve_title="other.txt"),
            entry_id="e3", timestamp=1766200200.0)
        dialog = HistoryDialog([e1, e2, e3])
        try:
            self.assertEqual(dialog.history_table.rowCount(), 3)
            self.assertEqual(dialog.combo_a.count(), 3)
            self.assertEqual(dialog.combo_b.count(), 3)
            # 默认 A = 倒数第二条，B = 最后一条
            self.assertEqual(dialog.combo_a.currentData(), 1)
            self.assertEqual(dialog.combo_b.currentData(), 2)
            cmp = dialog.compare
            self.assertIsNotNone(cmp)
            self.assertTrue(any("曲线不同" in line
                                for line in cmp["input_diffs"]))
            self.assertIn("输入/几何不同", dialog.warning_label.text())
            self.assertEqual(dialog.metrics_table.rowCount(), 6)
            self.assertGreater(dialog.params_table.rowCount(), 0)
            self.assertGreater(dialog.derived_table.rowCount(), 0)
            # 最新在前：第一行是 #3
            self.assertEqual(dialog.history_table.item(0, 0).text(), "#3")
            # 切换到 e1/e2（同一输入）：警告消失，指标随选择更新
            dialog.combo_b.setCurrentIndex(dialog.combo_b.findData(0))
            self.assertEqual(dialog.combo_b.currentData(), 0)
            cmp2 = dialog.compare
            self.assertEqual(cmp2["input_diffs"], [])
            self.assertAlmostEqual(cmp2["metrics"][0]["delta"], 6.0 - 5.0)
            # 双击第一行（#3）把 B 设为最新 e3
            dialog._on_history_double_clicked(0, 0)
            self.assertEqual(dialog.combo_b.currentData(), 2)
        finally:
            dialog.close()
        empty = HistoryDialog([])
        try:
            self.assertEqual(empty.history_table.rowCount(), 0)
            self.assertIsNone(empty.compare)
            self.assertIn("还没有", empty.warning_label.text())
            self.assertFalse(empty.combo_a.isEnabled())
        finally:
            empty.close()


if __name__ == "__main__":
    unittest.main()
