"""按选中相自动找峰（候选相验证，2026-12-04）。"""
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from xrd_toolkit.services.phase_verify import (  # noqa: E402
    auto_peaks_for_candidate)
from xrd_toolkit.simulation import load_structure  # noqa: E402
from xrd_toolkit.simulation import phase_search as ps  # noqa: E402


class TestAutoCandidatePeaks(unittest.TestCase):
    def setUp(self):
        self.cif = ROOT / "data" / "mxene_2d" / "Ti3AlC2_template.cif"
        self.structure = load_structure(str(self.cif))

    def _synthetic(self, *, skip_near=None, extra=None):
        d0, inten = ps.reflection_data(self.structure, 1.5406, 5, 90)
        keep = inten >= 0.05
        d0, inten = d0[keep], inten[keep]
        tth, _ = ps.scaled_positions(d0, inten, 1.5406, 1.0, 0.0)
        x = np.arange(5.0, 90.0, 0.01)
        y = np.full_like(x, 50.0)
        for t in tth:
            if skip_near is not None and abs(t - skip_near) < 0.5:
                continue
            y += 2000.0 * np.exp(
                -np.log(2.0) * ((x - t) / 0.06) ** 2)
        if extra is not None:
            for pos, amp in extra:
                y += amp * np.exp(
                    -np.log(2.0) * ((x - pos) / 0.06) ** 2)
        return x, y

    def test_finds_enough_lines_for_refinement(self):
        x, y = self._synthetic()
        result = auto_peaks_for_candidate(
            self.structure, x, y, 1.5406, scale=1.0, zero=0.0)
        self.assertGreaterEqual(len(result.found), result.min_k)
        self.assertTrue(result.enough_k)
        self.assertLessEqual(len(result.missing), 3)

    def test_does_not_steal_a_stronger_nearby_peak(self):
        """60° 附近没有正确峰时，不能把更强但偏 0.6° 的峰硬配过去。"""
        x, y = self._synthetic(skip_near=60.1, extra=[(60.7, 5000.0)])
        result = auto_peaks_for_candidate(
            self.structure, x, y, 1.5406)
        self.assertFalse(any(
            abs(calc - 60.1) < 0.4 and abs(obs - 60.7) < 0.3
            for obs, calc, _ring in result.found))

    def test_spurious_low_angle_peak_does_not_shift_high_angle(self):
        """低角加一个很强的杂峰，不能把 scale 拉偏、让 60° 线跑掉。"""
        x, y = self._synthetic(extra=[(7.0, 8000.0)])
        result = auto_peaks_for_candidate(
            self.structure, x, y, 1.5406, scale=1.0)
        self.assertLess(abs(result.scale - 1.0), 0.01)
        self.assertTrue(any(abs(calc - 60.1) < 0.4
                            for _obs, calc, _ring in result.found))

    def test_flat_curve_has_no_enough_peaks(self):
        x = np.arange(5.0, 90.0, 0.01)
        y = np.full_like(x, 100.0)
        result = auto_peaks_for_candidate(
            self.structure, x, y, 1.5406)
        self.assertLess(len(result.found), result.min_zero)
        self.assertFalse(result.enough_zero)


if __name__ == "__main__":
    unittest.main()
