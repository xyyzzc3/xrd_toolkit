"""1D 2θ 轴校准的合成反解（2026-12-03）。"""
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from xrd_toolkit.services.calib_1d import (  # noqa: E402
    calibrate_axis)
from xrd_toolkit.services.calibrants import calibrant_2theta  # noqa: E402


class TestCalibrateAxis(unittest.TestCase):
    def _observed(self, zero=0.12, disp=0.03):
        theo = calibrant_2theta("LaB6", 1.5406e-10)
        theo = theo[(theo >= 10) & (theo <= 80)]
        theta = np.radians(theo) / 2.0
        return theo + zero + disp * np.cos(theta)

    def test_recovers_zero_and_displacement(self):
        obs = self._observed()
        res = calibrate_axis("LaB6", obs, 1.5406)
        self.assertTrue(res.success)
        self.assertAlmostEqual(res.zero_deg, 0.12, delta=0.01)
        self.assertAlmostEqual(res.displacement_deg, 0.03, delta=0.01)
        self.assertGreaterEqual(len(res.matches), 8)
        self.assertLess(res.rms_deg, 0.01)

    def test_correction_returns_true_positions(self):
        obs = self._observed()
        res = calibrate_axis("LaB6", obs, 1.5406)
        corrected = res.corrected(obs)
        self.assertLess(float(np.max(np.abs(corrected - self._observed(
            zero=0.0, disp=0.0)))), 0.03)

    def test_too_few_peaks_raises(self):
        with self.assertRaises(ValueError):
            calibrate_axis("LaB6", [10.0, 20.0, 30.0], 1.5406)


if __name__ == "__main__":
    unittest.main()
