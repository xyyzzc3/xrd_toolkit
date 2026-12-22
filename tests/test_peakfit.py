"""单峰峰形拟合测试（2026-10-23）。"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from xrd_toolkit.simulation import peakfit  # noqa: E402


class TestLineShapes(unittest.TestCase):
    def test_pearson7_limits(self):
        x = np.arange(-0.1, 0.1, 0.0005)
        lo = peakfit.lorentzian(x, 0.0, 0.02)
        g = peakfit.gaussian(x, 0.0, 0.02)
        np.testing.assert_allclose(peakfit.pearson7(x, 0.0, 0.02, 1.0),
                                   lo, rtol=1e-6, atol=1e-8)
        # m 很大 → 接近 Gaussian（中心附近；远处尾部 Pearson 仍略重）
        near = np.abs(x) < 0.04
        np.testing.assert_allclose(peakfit.pearson7(x[near], 0.0, 0.02, 80.0),
                                   g[near], atol=5e-3)

    def test_fwhm_definition(self):
        for m in (1.0, 2.0, 5.0):
            half = peakfit.pearson7(np.array([0.01]), 0.0, 0.02, m)[0]
            self.assertAlmostEqual(float(half), 0.5, places=10)


class TestKalpha2Doublet(unittest.TestCase):
    def test_single_peak_doublet_recovers_kalpha1_center(self):
        x = np.arange(20.0, 21.0, 0.001)
        sep = peakfit.kalpha2_sep_deg(20.5)
        y = (100.0
             + 500.0 * peakfit.gaussian(x, 20.5, 0.08)
             + 250.0 * peakfit.gaussian(x, 20.5 + sep, 0.08))
        fit = peakfit.fit_single_peak(
            x, y, 20.55, shape="gaussian", kalpha2_ratio=0.5)
        self.assertAlmostEqual(fit.center, 20.5, delta=0.01)
        self.assertEqual(fit.kalpha2_ratio, 0.5)

    def test_co_target_doublet_uses_co_separation(self):
        x = np.arange(20.0, 22.0, 0.001)
        lam1, lam2 = 1.78897, 1.79285
        sep = peakfit.kalpha2_sep_deg(20.5, lam1, lam2)
        cu_sep = peakfit.kalpha2_sep_deg(20.5)
        self.assertNotAlmostEqual(sep, cu_sep, places=4)
        y = (100.0 + 500.0 * peakfit.gaussian(x, 20.5, 0.08)
             + 250.0 * peakfit.gaussian(x, 20.5 + sep, 0.08))
        fit = peakfit.fit_single_peak(
            x, y, 20.55, shape="gaussian", kalpha2_ratio=0.5,
            kalpha2_lam=(lam1, lam2))
        self.assertAlmostEqual(fit.center, 20.5, delta=0.01)

    def test_joint_peak_doublet(self):
        x = np.arange(19.0, 22.0, 0.002)
        sep = peakfit.kalpha2_sep_deg(20.5)
        y = (50.0
             + 300.0 * peakfit.gaussian(x, 20.0, 0.06)
             + 150.0 * peakfit.gaussian(x, 20.0 + sep, 0.06)
             + 250.0 * peakfit.gaussian(x, 20.3, 0.06)
             + 125.0 * peakfit.gaussian(x, 20.3 + sep, 0.06))
        fits = peakfit.fit_joint_peaks(
            x, y, [19.95, 20.35], shape="gaussian",
            kalpha2_ratio=0.5)
        self.assertAlmostEqual(fits[0].center, 20.0, delta=0.02)
        self.assertAlmostEqual(fits[1].center, 20.3, delta=0.02)


class TestJointPeaks(unittest.TestCase):
    def test_overlapping_gaussians(self):
        x = np.arange(19.0, 21.0, 0.002)
        y = (50.0
             + 300.0 * np.exp(-np.log(2) * ((x - 20.0) / 0.08) ** 2)
             + 250.0 * np.exp(-np.log(2) * ((x - 20.12) / 0.08) ** 2))
        fits = peakfit.fit_joint_peaks(
            x, y, [19.95, 20.18], shape="gaussian")
        self.assertEqual(len(fits), 2)
        self.assertAlmostEqual(fits[0].center, 20.0, delta=0.01)
        self.assertAlmostEqual(fits[1].center, 20.12, delta=0.01)
        self.assertLess(fits[0].rwp, 1.0)

    def test_single_center_rejected(self):
        with self.assertRaises(ValueError):
            peakfit.fit_joint_peaks(
                np.arange(1.0, 2.0, 0.01), np.ones(100), [1.5])

    def test_weighted_joint_fit_recovers_weak_broad_film_peak(self):
        """强衬底窄峰上叠弱而宽的薄膜峰：sqrt 加权能找回薄膜峰。"""
        x = np.arange(46.0, 48.5, 0.005)
        y = (100.0
             + 1.0e6 * peakfit.gaussian(x, 46.94, 0.04)
             + 3000.0 * peakfit.pseudo_voigt(x, 47.8, 0.7, 0.2))
        fits = peakfit.fit_joint_peaks(
            x, y, [46.94, 47.8], shape="pseudovoigt",
            half_window=0.7, background="quadratic", weights="sqrt")
        self.assertAlmostEqual(fits[0].center, 46.94, delta=0.005)
        self.assertAlmostEqual(fits[1].center, 47.8, delta=0.02)
        self.assertAlmostEqual(fits[1].fwhm, 0.7, delta=0.03)
        self.assertIn("weighted_rwp", fits[1].params)

    def test_invalid_weights_rejected(self):
        x = np.arange(1.0, 2.0, 0.01)
        with self.assertRaises(ValueError):
            peakfit.fit_joint_peaks(x, np.ones_like(x), [1.3, 1.6],
                                    weights="bogus")
        with self.assertRaises(ValueError):
            peakfit.fit_joint_peaks(x, np.ones_like(x), [1.3, 1.6],
                                    weights=[1.0, 2.0])


class TestSinglePeakFit(unittest.TestCase):
    def _synth(self, shape, **kw):
        x = np.arange(1.0, 2.0, 0.001)
        bg = 100.0 + 30.0 * (x - 1.5)
        if shape == "split_pearson7":
            peak = peakfit.split_pearson7(x, 1.5, kw["fwl"], kw["fwr"],
                                          kw["m"])
        else:
            peak = peakfit._shape(x, shape, 1.5, 0.02, 0.02, 0.02,
                                  kw.get("m", 2.0), kw.get("eta", 0.5))
        return x, bg + 500.0 * peak

    def test_gaussian(self):
        x, y = self._synth("gaussian")
        fit = peakfit.fit_single_peak(x, y, 1.5, shape="gaussian")
        self.assertAlmostEqual(fit.center, 1.5, delta=1e-4)
        self.assertAlmostEqual(fit.fwhm, 0.02, delta=1e-4)

    def test_lorentzian(self):
        x, y = self._synth("lorentzian")
        fit = peakfit.fit_single_peak(x, y, 1.5, shape="lorentzian")
        self.assertAlmostEqual(fit.fwhm, 0.02, delta=1e-4)

    def test_pseudovoigt(self):
        x, y = self._synth("pseudovoigt", eta=0.4)
        fit = peakfit.fit_single_peak(x, y, 1.5, shape="pseudovoigt")
        self.assertAlmostEqual(fit.fwhm, 0.02, delta=1e-4)
        self.assertAlmostEqual(fit.eta, 0.4, delta=0.02)

    def test_split_pearson7(self):
        x, y = self._synth("split_pearson7", fwl=0.018, fwr=0.024, m=2.0)
        fit = peakfit.fit_single_peak(x, y, 1.5,
                                      shape="split_pearson7")
        self.assertAlmostEqual(fit.fwhm_left, 0.018, delta=2e-4)
        self.assertAlmostEqual(fit.fwhm_right, 0.024, delta=2e-4)
        self.assertAlmostEqual(fit.m, 2.0, delta=0.05)

    def test_gaussian_area(self):
        # Gaussian 面积 = 峰高 × FWHM × √(π/(4ln2))
        x, y = self._synth("gaussian")
        fit = peakfit.fit_single_peak(x, y, 1.5, shape="gaussian")
        expected = fit.height * fit.fwhm * np.sqrt(np.pi / (4 * np.log(2)))
        self.assertAlmostEqual(fit.area, expected, delta=0.01 * expected)

    def test_broad_peak_beyond_old_fwhm_cap(self):
        """薄膜宽峰 FWHM 可超过旧的 0.6° 上限（现在到 2°）。"""
        x = np.arange(18.0, 23.0, 0.005)
        y = 100.0 + 500.0 * peakfit.pseudo_voigt(x, 20.0, 0.8, 0.3)
        fit = peakfit.fit_single_peak(
            x, y, 20.0, shape="pseudovoigt", half_window=1.5,
            background="linear")
        self.assertAlmostEqual(fit.center, 20.0, delta=0.005)
        self.assertAlmostEqual(fit.fwhm, 0.8, delta=0.01)
        self.assertAlmostEqual(fit.eta, 0.3, delta=0.02)


if __name__ == "__main__":
    unittest.main()
