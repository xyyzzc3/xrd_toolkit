"""普通 1D 仪器文本格式读取（2026-12-03）。"""
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from xrd_toolkit.services.curve_loader import load_curve_file  # noqa: E402


class TestInstrumentCurves(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_uxd_two_columns_after_header(self):
        p = self.root / "scan.uxd"
        lines = ["_FILEVERSION = 1", "_START = 10", "_STEPSIZE = 0.1"]
        for i in range(30):
            lines.append(f"{10 + 0.1 * i:.4f}\t{100 + i}\t")
        p.write_text("\n".join(lines), encoding="utf-8")
        tth, y = load_curve_file(p)
        self.assertAlmostEqual(float(tth[0]), 10.0)
        self.assertEqual(y.size, 30)

    def test_ras_reads_between_markers(self):
        p = self.root / "scan.ras"
        lines = ["*RAS_DATA_START", "*RAS_HEADER_START",
                 "*START 10", "*RAS_HEADER_END", "*RAS_INT_START"]
        for i in range(30):
            lines.append(f"{10 + 0.1 * i:.3f} {200 + i} 3.0")
        lines += ["*RAS_INT_END", "*RAS_DATA_END"]
        p.write_text("\n".join(lines), encoding="utf-8")
        tth, y = load_curve_file(p)
        self.assertEqual(tth.size, 30)
        self.assertAlmostEqual(float(tth[-1]), 12.9)

    def test_asc_builds_axis_from_header(self):
        p = self.root / "scan.asc"
        lines = ["*START = 10", "*STOP = 12.9", "*STEP = 0.1",
                 "*COUNT = 30"]
        vals = [str(300 + i) for i in range(30)]
        for i in range(0, 30, 4):
            lines.append(", ".join(vals[i:i + 4]))
        lines += ["*END", "*EOF"]
        p.write_text("\r\n".join(lines), encoding="utf-8")
        tth, y = load_curve_file(p)
        self.assertEqual(tth.size, 30)
        self.assertAlmostEqual(float(tth[1]), 10.1)
        self.assertAlmostEqual(float(y[0]), 300.0)

    def test_generic_two_column_still_works(self):
        p = self.root / "curve.txt"
        np.savetxt(p, np.column_stack([
            np.linspace(10, 20, 40), np.linspace(100, 200, 40)]))
        tth, y = load_curve_file(p)
        self.assertEqual(tth.size, 40)


if __name__ == "__main__":
    unittest.main()
