"""1D 2θ 轴校准的合成反解（2026-12-03）。"""
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from xrd_toolkit.services.calib_1d import (  # noqa: E402
    calibrate_axis, calibrate_cif_curve, manual_calibration)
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

    def test_only_zero_sets_displacement_zero(self):
        obs = self._observed(disp=0.0)
        res = calibrate_axis("LaB6", obs, 1.5406, only_zero=True)
        self.assertAlmostEqual(res.zero_deg, 0.12, delta=0.02)
        self.assertEqual(res.displacement_deg, 0.0)

    def test_manual_calibration(self):
        res = manual_calibration(0.13, 0.0, 1.5406)
        self.assertEqual(res.method, "manual")
        self.assertAlmostEqual(float(res.corrected([20.0])[0]), 19.87,
                               places=6)


class TestTargetGeometries(unittest.TestCase):
    def test_common_anodes_are_1d_entries(self):
        from xrd_toolkit import config
        expected = {
            "cr_lab_1d": ("Cr", 2.28970),
            "fe_lab_1d": ("Fe", 1.93604),
            "co_lab_1d": ("Co", 1.78897),
            "ni_lab_1d": ("Ni", 1.65791),
            "cu_lab_1d": ("Cu", 1.54059),
            "mo_lab_1d": ("Mo", 0.70930),
            "ag_lab_1d": ("Ag", 0.55941),
        }
        for key, (anode, k1) in expected.items():
            entry = config.CONFIGS[key]
            self.assertTrue(config.is_1d_only(entry))
            self.assertEqual(entry.get("anode"), anode)
            got1, got2, _kb = config.anode_wavelengths(entry)
            self.assertAlmostEqual(got1, k1, places=5)
            self.assertGreater(got2, got1)

    def test_synchrotron_has_no_kalpha2(self):
        from xrd_toolkit import config
        entry = config.CONFIGS["lmfp1_lab6"]
        _k1, k2, _kb = config.anode_wavelengths(entry)
        self.assertIsNone(k2)


class TestCifInternalStandard(unittest.TestCase):
    def test_nacl_cif_recovers_zero(self):
        from xrd_toolkit import paths
        from xrd_toolkit.simulation import load_structure
        from xrd_toolkit.simulation import phase_search as ps

        cif = paths.phase_library_dir() / "NaCl.cif"
        structure = load_structure(str(cif))
        d0, inten = ps.reflection_data(
            structure, 1.5406, 20.0, 80.0)
        keep = inten >= 0.05
        d0, inten = d0[keep], inten[keep]
        theo, _ = ps.scaled_positions(d0, inten, 1.5406, 1.0, 0.0)
        x = np.arange(20.0, 80.0, 0.02)
        y = np.full_like(x, 100.0)
        for t in theo:
            obs = t + 0.11
            y += 800.0 * np.exp(-np.log(2) * ((x - obs) / 0.05) ** 2)
        res = calibrate_cif_curve(cif, x, y, 1.5406, only_zero=True)
        self.assertTrue(res.success)
        self.assertAlmostEqual(res.zero_deg, 0.11, delta=0.03)
        self.assertEqual(res.method, "cif")


if __name__ == "__main__":
    unittest.main()
