"""扣主相再筛（混合相峰位认相）的纯逻辑测试（2026-12-03）。"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from xrd_toolkit.services.residual_phase_id import (  # noqa: E402
    LAM1, clean_peaks, estimate_main_zero, kalpha2_sep_deg,
    run_residual_screen, strong_line_matches)
from xrd_toolkit.simulation import phase_search as ps  # noqa: E402
from xrd_toolkit.simulation import b_iso_from_cif, load_structure  # noqa: E402
from xrd_toolkit.simulation.gsas_profile import (  # noqa: E402
    simulate_pattern_gsas)


class TestCleanPeaks(unittest.TestCase):
    def test_merges_kalpha2_shoulder(self):
        """45.70/45.82 是同一反射的 Kα1/Kα2，应合并成一根。"""
        tth = np.arange(10.0, 60.0, 0.01)
        y = 10.0 + 100.0 * np.exp(
            -np.log(2.0) * ((tth - 45.70) / 0.05) ** 2) + 50.0 * np.exp(
            -np.log(2.0) * ((tth - 45.82) / 0.05) ** 2)
        peaks, heights, sigma = clean_peaks(
            tth, y, sigma_n=5.0, min_fraction=0.001,
            min_distance=0.02, max_peaks=20)
        centers = [p.center for p in peaks]
        self.assertEqual(len(centers), 1, centers)
        self.assertAlmostEqual(centers[0], 45.70, delta=0.03)
        self.assertGreaterEqual(float(sigma), 0.0)

    def test_merges_co_kalpha2_with_target_wavelengths(self):
        from xrd_toolkit import config
        lam1, lam2, _kb = config.anode_wavelengths(
            config.CONFIGS["co_lab_1d"])
        sep = kalpha2_sep_deg(60.0, lam1, lam2)
        tth = np.arange(50.0, 70.0, 0.01)
        y = (10.0
             + 100.0 * np.exp(-np.log(2.0) * ((tth - 60.0) / 0.05) ** 2)
             + 50.0 * np.exp(
                 -np.log(2.0) * ((tth - (60.0 + sep)) / 0.05) ** 2))
        peaks, _heights, _sigma = clean_peaks(
            tth, y, sigma_n=5.0, min_fraction=0.001,
            min_distance=0.02, max_peaks=20,
            kalpha2_lam=(lam1, lam2))
        self.assertEqual(len(peaks), 1, [p.center for p in peaks])

    def test_strong_line_matches_for_halite(self):
        nacl = load_structure(
            str(ROOT / "data" / "phase_library" / "NaCl.cif"))
        obs = np.array([31.89, 45.63, 56.66, 75.48, 84.18, 27.43])
        matched, total = strong_line_matches(
            nacl, obs, 1.0, 0.185, 0.12)
        self.assertEqual(total, 8)
        self.assertGreaterEqual(len(matched), 4, matched)
        self.assertIn(31.89, matched)

    def test_estimate_main_zero_recovers_shift(self):
        """选中主相后应从它自己的强线估回 2θ 零位。"""
        nacl = load_structure(
            str(ROOT / "data" / "phase_library" / "NaCl.cif"))
        d0, inten = ps.reflection_data(nacl, LAM1, 25.0, 90.0)
        order = np.argsort(-np.asarray(inten))[:8]
        obs, _ = ps.scaled_positions(
            np.asarray(d0)[order], np.asarray(inten)[order],
            LAM1, 1.0, 0.185)
        heights = np.asarray(inten)[order]
        zero = estimate_main_zero(nacl, obs, heights, 1.0)
        self.assertAlmostEqual(zero, 0.185, delta=0.02)


class TestResidualScreen(unittest.TestCase):
    def _pattern(self, cif):
        st = load_structure(str(cif))
        b = b_iso_from_cif(str(cif)) or None
        t, y, _p, _h = simulate_pattern_gsas(
            st, wavelength=1.5406, two_theta_range=(5.0, 90.0),
            step_deg=0.01, b_iso=b, normalize=False)
        return np.asarray(t), np.asarray(y)

    def test_finds_nacl_after_removing_lab6(self):
        lab6 = ROOT / "data" / "structures" / "LaB6_NIST660c.cif"
        nacl = ROOT / "data" / "phase_library" / "NaCl.cif"
        t, y1 = self._pattern(lab6)
        _t, y2 = self._pattern(nacl)
        y = y1 + 0.5 * y2
        with tempfile.TemporaryDirectory() as folder:
            lib = Path(folder)
            shutil.copy(lab6, lib / "LaB6.cif")
            shutil.copy(nacl, lib / "NaCl.cif")
            result = run_residual_screen(
                t, y, lib, lib / "LaB6.cif", zero=0.0, tol=0.10,
                sigma_n=5.0, min_fraction=0.001, min_distance=0.05,
                main_scale=1.0, top=5)
        self.assertGreaterEqual(len(result.main_matched), 8)
        names = [c.name for c in result.candidates]
        self.assertIn("NaCl", names)
        best = result.candidates[0]
        self.assertEqual(best.name, "NaCl")
        self.assertGreaterEqual(best.strong_hits, 5)
        self.assertIn("NaCl", result.conclusion())


if __name__ == "__main__":
    unittest.main()
