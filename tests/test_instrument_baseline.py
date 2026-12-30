"""LaB₆ 仪器基线落盘的单元测试（2026-11-05）。"""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from xrd_toolkit.services import instrument_baseline as ib


class TestInstrumentBaseline(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "nested" / "baseline.json"

    def test_save_load_round_trip(self):
        saved = ib.save_baseline({
            "params": {"zero": 0.01, "u": 0.02, "v": -0.003,
                       "w": 0.004, "x": 0.005, "y": 0.006},
            "wavelength": 0.1223,
            "source": "LaB6_NIST660c.cif",
        }, path=self.path)
        self.assertEqual(saved, self.path)
        self.assertTrue(self.path.is_file())
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 2)
        self.assertEqual(raw["active"], "LaB6_NIST660c (λ 0.1223 Å)")
        record = raw["baselines"][raw["active"]]
        self.assertTrue(record["saved_at"])
        self.assertEqual(record["source"], "LaB6_NIST660c.cif")

        loaded = ib.load_baseline(self.path)
        self.assertIsNotNone(loaded)
        self.assertAlmostEqual(loaded["wavelength"], 0.1223)
        self.assertEqual(loaded["source"], "LaB6_NIST660c.cif")
        for name, value in record["params"].items():
            self.assertAlmostEqual(loaded["params"][name], value)

    def test_missing_file_is_none(self):
        self.assertIsNone(ib.load_baseline(self.path))

    def test_corrupt_file_is_none(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("not json", encoding="utf-8")
        with redirect_stderr(io.StringIO()):
            self.assertIsNone(ib.load_baseline(self.path))

    def test_binary_file_is_none(self):
        """非 UTF-8 文件也不能让启动崩（UnicodeDecodeError 也要吞）。"""
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"\xff\xfe\x00\x01")
        with redirect_stderr(io.StringIO()):
            self.assertIsNone(ib.load_baseline(self.path))

    def test_bad_params_are_dropped(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "params": {"zero": 0.0, "u": "bad", "v": float("nan"),
                       "w": 1.5},
            "wavelength": 0.12,
        }), encoding="utf-8")
        loaded = ib.load_baseline(self.path)
        self.assertIsNotNone(loaded)
        self.assertEqual(set(loaded["params"]), {"zero", "w"})
        self.assertAlmostEqual(loaded["params"]["w"], 1.5)

    def test_no_valid_params_returns_none(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"params": {"nope": 1}}),
                             encoding="utf-8")
        self.assertIsNone(ib.load_baseline(self.path))
        with self.assertRaises(ValueError):
            ib.save_baseline({"params": {"nope": 1}}, path=self.path)

    def test_overwrite_is_atomic_and_latest_wins(self):
        ib.save_baseline({"params": {"w": 1.0}, "wavelength": 0.1},
                         path=self.path)
        ib.save_baseline({"params": {"w": 2.0}, "wavelength": 0.2},
                         path=self.path)
        loaded = ib.load_baseline(self.path)
        self.assertAlmostEqual(loaded["params"]["w"], 2.0)
        self.assertAlmostEqual(loaded["wavelength"], 0.2)
        self.assertFalse(self.path.with_suffix(".json.tmp").exists(),
                         "原子写不该留下 .tmp")

    def test_environment_override(self):
        with mock.patch.dict(
                os.environ, {"XRD_INSTRUMENT_BASELINE": str(self.path)}):
            self.assertEqual(ib.baseline_path(), self.path)

    def test_multiple_named_baselines_and_active(self):
        ib.save_named_baseline("LaB6 660c", {
            "params": {"w": 1.0}, "wavelength": 0.1223,
            "source": "LaB6.cif"}, path=self.path)
        ib.save_named_baseline("Cu 1D", {
            "params": {"w": 2.0}, "wavelength": 1.5406,
            "source": "Cu.cif"}, path=self.path)
        self.assertEqual(ib.baseline_names(self.path), ["Cu 1D", "LaB6 660c"])
        self.assertEqual(ib.active_baseline_name(self.path), "Cu 1D")
        self.assertAlmostEqual(
            ib.load_baseline(self.path)["wavelength"], 1.5406)
        ib.set_active_baseline("LaB6 660c", path=self.path)
        self.assertAlmostEqual(
            ib.load_baseline(self.path)["wavelength"], 0.1223)
        self.assertAlmostEqual(
            ib.baseline_record("Cu 1D", self.path)["params"]["w"], 2.0)
        self.assertTrue(ib.remove_named_baseline("LaB6 660c", self.path))
        self.assertEqual(ib.active_baseline_name(self.path), "Cu 1D")
        self.assertFalse(ib.remove_named_baseline("nope", self.path))
        with self.assertRaises(ValueError):
            ib.set_active_baseline("nope", self.path)
        with self.assertRaises(ValueError):
            ib.save_named_baseline("", {"params": {"w": 1}}, path=self.path)

    def test_explicit_no_active_baseline_is_remembered(self):
        """用户选「不使用已保存基线」后 active 写空；重启必须保持不选，
        不能自动退回第一份基线（2026-12-31 用户：精修下拉老默认 LaB6）。"""
        ib.save_named_baseline("LaB6", {
            "params": {"w": 1.0}, "wavelength": 0.1223,
            "source": "LaB6.cif"}, path=self.path)
        self.assertEqual(ib.active_baseline_name(self.path), "LaB6")
        ib.set_active_baseline("", path=self.path)
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["active"], "")
        self.assertEqual(ib.active_baseline_name(self.path), "")
        self.assertIsNone(ib.load_baseline(self.path))
        state = ib.load_baselines(self.path)
        self.assertEqual(state["active"], "")
        self.assertIn("LaB6", state["baselines"])
        # 失效的非空名字仍退回第一份（旧行为不变）
        raw["active"] = "gone"
        self.path.write_text(json.dumps(raw), encoding="utf-8")
        self.assertEqual(ib.active_baseline_name(self.path), "LaB6")

    def test_legacy_single_record_is_migrated_read_only(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({
            "version": 1,
            "source": "LaB6.cif",
            "wavelength": 0.1223,
            "params": {"zero": 0.0, "w": 1.5},
        }), encoding="utf-8")
        legacy_name = "LaB6 (λ 0.1223 Å)"
        state = ib.load_baselines(self.path)
        self.assertEqual(state["active"], legacy_name)
        self.assertIn(legacy_name, state["baselines"])
        self.assertAlmostEqual(ib.load_baseline(self.path)["params"]["w"], 1.5)
        # 读取不写盘：文件仍是旧版，第一次保存才升 v2
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 1)
        ib.set_active_baseline(legacy_name, path=self.path)
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 2)


if __name__ == "__main__":
    unittest.main()
