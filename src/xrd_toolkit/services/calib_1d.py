"""普通 1D XRD 的 2θ 轴校准（2026-12-03）。

不涉及 2D 探测器几何：用标样（LaB₆/Si/CeO₂ 等）或样品里的
已知相 CIF 的理论峰位，拟合；靶材/λ 由当前几何条目决定。

    2θ_obs = 2θ_calc + zero + k·cosθ

其中 zero 是仪器零位，k·cosθ 是样品位移/偏心一阶项。峰按 Kα1；
Kα2 肩在寻峰时合并，不参与拟合。结果可用来把样品曲线的 2θ 校正成
`2θ_true = 2θ_obs − zero − k·cosθ`。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import least_squares

from xrd_toolkit.services.calibrants import calibrant_2theta
from xrd_toolkit.services.residual_phase_id import clean_peaks

DEFAULT_TOL_DEG = 0.15
DEFAULT_SIGMA = 5.0
DEFAULT_MIN_FRACTION = 0.005
DEFAULT_MIN_DISTANCE = 0.05
DEFAULT_MAX_PEAKS = 80


@dataclass
class AxisCalibration:
    """1D 2θ 轴校准结果。"""

    standard: str
    wavelength_a: float
    zero_deg: float
    displacement_deg: float       # k：cosθ=1 时的 2θ 偏移（度）
    matches: list = field(default_factory=list)  # (obs, calc, ring)
    unmatched: list = field(default_factory=list)
    rms_deg: float = float("nan")
    peak_count: int = 0
    kalpha2: str = "k1"
    kbeta_filtered: bool = True
    method: str = "standard"      # standard / cif / manual
    success: bool = True
    message: str = ""

    def corrected(self, tth):
        """把观测 2θ 校正成 2θ_true。"""
        t = np.asarray(tth, dtype=float)
        return (t - self.zero_deg
                - self.displacement_deg
                * np.cos(np.radians(t) / 2.0))

    def report(self) -> str:
        lines = [
            "=== 1D 2θ axis calibration ===",
            f"method: {self.method}",
            f"standard: {self.standard}",
            f"wavelength: {self.wavelength_a:.6f} A",
            f"Kalpha2: {'Kalpha1 only' if self.kalpha2 == 'k1' else 'Kalpha1+Kalpha2 (target-aware)'}",
            f"Kbeta: {'filtered' if self.kbeta_filtered else 'not filtered'}",
            f"zero: {self.zero_deg:+.5f} deg",
            f"displacement k: {self.displacement_deg:+.5f} deg (cos theta term)",
            f"matched: {len(self.matches)} / observed {self.peak_count}; "
            f"unmatched: {len(self.unmatched)}",
            f"RMS: {self.rms_deg:.5f} deg",
            "--- matches (obs <= calc) ---",
        ]
        for obs, calc, ring in self.matches:
            lines.append(
                f"  {obs:9.4f} <= {calc:9.4f}  ring {ring}")
        if self.unmatched:
            lines.append("unmatched observed: "
                         + " ".join(f"{x:.4f}" for x in self.unmatched))
        if self.message:
            lines.append(self.message)
        return "\n".join(lines)


def _match(obs, theo, zero, disp, tol):
    """理论峰 → 观测峰最近邻；返回 (matched pairs, used obs indices)."""
    obs = np.asarray(obs, dtype=float)
    theo = np.asarray(theo, dtype=float)
    theta = np.radians(theo) / 2.0
    pred = theo + float(zero) + float(disp) * np.cos(theta)
    used = set()
    pairs = []
    for ring, x in enumerate(pred):
        j = int(np.argmin(np.abs(obs - x)))
        if abs(float(obs[j]) - x) <= float(tol) and j not in used:
            used.add(j)
            pairs.append((float(obs[j]), float(x), ring))
    return pairs, used


def _fit_positions(theo, observed_deg, wavelength_a, *, label,
                   method="standard", only_zero=False,
                   tol=DEFAULT_TOL_DEG, zero_range=1.0,
                   disp_range=0.5) -> AxisCalibration:
    """核心：理论峰位 + 观测峰位 → zero(+k) 拟合。"""
    obs = np.asarray(sorted(float(v) for v in observed_deg), dtype=float)
    obs = obs[np.isfinite(obs)]
    if obs.size < 4:
        raise ValueError("观测峰少于 4 根，无法拟合 2θ 轴")
    lam = float(wavelength_a)
    theo = np.asarray(sorted(float(v) for v in theo), dtype=float)
    theo = theo[np.isfinite(theo)]
    theo = theo[(theo >= obs.min() - 2.0) & (theo <= obs.max() + 2.0)]
    if theo.size < 4:
        raise ValueError(
            "这个波长/标样在观测范围内没有足够的理论峰——"
            "先确认 λ 和标样/内标是否选对（普通 Cu 靶 λ≈1.5406 Å）")
    # 粗扫只扫 zero；位移项 k 很小，随后用最小二乘精修。比 zero×k
    # 二维网格快一个量级，避免界面被 8 秒的纯计算卡住。
    best = None
    for zero in np.arange(-float(zero_range),
                          float(zero_range) + 1e-9, 0.05):
        pairs, used = _match(obs, theo, zero, 0.0, 0.25)
        if not pairs:
            continue
        resid = sorted(abs(o - c) for o, c, _r in pairs)
        key = (len(pairs), -float(np.median(resid)))
        if best is None or key > best[0]:
            best = (key, float(zero))
    if best is None:
        raise ValueError("观测峰与理论峰匹配不上")
    zero, disp = best[1], 0.0

    if only_zero:
        for _ in range(3):
            pairs, _used = _match(obs, theo, zero, 0.0, float(tol))
            if len(pairs) < 4:
                break
            shifts = np.asarray(
                [o - float(theo[r]) for o, _c, r in pairs], dtype=float)
            zero = float(np.median(shifts))
        disp = 0.0
    else:
        # 迭代：匹配 → least_squares 精修 zero/k → 重新匹配。
        for _ in range(3):
            pairs, _used = _match(obs, theo, zero, disp, float(tol))
            if len(pairs) < 4:
                break
            obs_m = np.asarray([p[0] for p in pairs], dtype=float)
            ring_m = np.asarray([p[2] for p in pairs], dtype=int)
            calc_m = theo[ring_m]

            def residual(q):
                z, d = float(q[0]), float(q[1])
                theta = np.radians(calc_m) / 2.0
                return calc_m + z + d * np.cos(theta) - obs_m

            fit = least_squares(
                residual, [zero, disp],
                bounds=([-float(zero_range) * 2, -float(disp_range) * 2],
                        [float(zero_range) * 2, float(disp_range) * 2]),
                x_scale="jac", xtol=1e-12, ftol=1e-12, gtol=1e-12)
            zero, disp = float(fit.x[0]), float(fit.x[1])

    pairs, used = _match(obs, theo, zero, disp, float(tol))
    unmatched = [float(obs[i]) for i in range(obs.size)
                 if i not in used]
    if pairs:
        rms = float(np.sqrt(np.mean(
            [(o - c) ** 2 for o, c, _r in pairs])))
    else:
        rms = float("nan")
    return AxisCalibration(
        standard=str(label), wavelength_a=lam,
        zero_deg=float(zero), displacement_deg=float(disp),
        matches=pairs, unmatched=unmatched, rms_deg=rms,
        peak_count=int(obs.size), method=str(method),
        success=bool(pairs),
        message=("" if pairs else "没有足够的匹配峰"))


def calibrate_positions(theoretical_deg, observed_deg, wavelength_a, *,
                        label="known phase", method="cif",
                        only_zero=False, tol=DEFAULT_TOL_DEG,
                        zero_range=1.0, disp_range=0.5):
    """用一组已知理论峰位（CIF/内标）拟合 zero(+k)。"""
    return _fit_positions(
        theoretical_deg, observed_deg, wavelength_a, label=label,
        method=method, only_zero=only_zero, tol=tol,
        zero_range=zero_range, disp_range=disp_range)


def calibrate_axis(standard, observed_deg, wavelength_a, *,
                   tol=DEFAULT_TOL_DEG, zero_range=1.0,
                   disp_range=0.5, only_zero=False) -> AxisCalibration:
    """用标样观测峰位拟合 zero + k·cosθ。

    standard 是 pyFAI 标样名（LaB6/Si_SRM640d/CeO2…）；observed_deg 是
    标样的观测峰位（2θ，度）。只用 Kα1；调用方应先合并 Kα2 肩。
    """
    lam = float(wavelength_a)
    theo = np.asarray(
        calibrant_2theta(standard, lam * 1e-10), dtype=float)
    return _fit_positions(
        theo, observed_deg, lam, label=str(standard), method="standard",
        only_zero=only_zero, tol=tol, zero_range=zero_range,
        disp_range=disp_range)


def calibrate_curve(standard, tth, intensity, wavelength_a, *,
                    sigma_n=DEFAULT_SIGMA,
                    min_fraction=DEFAULT_MIN_FRACTION,
                    min_distance=DEFAULT_MIN_DISTANCE,
                    tmin=0.0, max_peaks=DEFAULT_MAX_PEAKS,
                    tol=DEFAULT_TOL_DEG, only_zero=False,
                    kalpha2_lam=(1.5406, 1.54439)) -> AxisCalibration:
    """从标样 1D 曲线寻峰并拟合 2θ 轴。"""
    peaks, _heights, _sigma = clean_peaks(
        tth, intensity, sigma_n=sigma_n, min_fraction=min_fraction,
        min_distance=min_distance, tmin=tmin, max_peaks=max_peaks,
        kalpha2_lam=kalpha2_lam)
    obs = np.asarray([float(p.center) for p in peaks], dtype=float)
    return calibrate_axis(standard, obs, wavelength_a, tol=tol,
                          only_zero=only_zero)


def calibrate_cif_curve(cif_path, tth, intensity, wavelength_a, *,
                        sigma_n=DEFAULT_SIGMA,
                        min_fraction=DEFAULT_MIN_FRACTION,
                        min_distance=DEFAULT_MIN_DISTANCE,
                        tmin=0.0, max_peaks=DEFAULT_MAX_PEAKS,
                        tol=DEFAULT_TOL_DEG, only_zero=False,
                        min_intensity=0.02,
                        max_reflections=60,
                        kalpha2_lam=(1.5406, 1.54439)) -> AxisCalibration:
    """用样品里的已知相 CIF 当内标：CIF 理论峰位 vs 曲线观测峰位。

    CIF 的晶胞按文件固定（不缩放）；只拟合 zero(+k)。如果这个相在样品
    里有固溶/应变，晶胞会偏，结果只能当近似。
    """
    from xrd_toolkit.simulation import load_structure
    from xrd_toolkit.simulation import phase_search as ps

    peaks, _heights, _sigma = clean_peaks(
        tth, intensity, sigma_n=sigma_n, min_fraction=min_fraction,
        min_distance=min_distance, tmin=tmin, max_peaks=max_peaks,
        kalpha2_lam=kalpha2_lam)
    obs = np.asarray([float(p.center) for p in peaks], dtype=float)
    if obs.size < 4:
        raise ValueError("曲线观测峰少于 4 根，无法用 CIF 内标拟合")
    lam = float(wavelength_a)
    structure = load_structure(str(cif_path))
    d0, inten = ps.reflection_data(
        structure, lam, float(obs.min()) - 2.0, float(obs.max()) + 2.0)
    strong = inten >= float(min_intensity)
    d0, inten = d0[strong], inten[strong]
    if d0.size > int(max_reflections):
        keep = np.argsort(inten)[-int(max_reflections):]
        d0, inten = d0[keep], inten[keep]
    if d0.size < 4:
        raise ValueError("这个 CIF 在观测范围内没有足够的强反射")
    theo, _inten = ps.scaled_positions(d0, inten, lam, 1.0, 0.0)
    return _fit_positions(
        theo, obs, lam, label=str(cif_path), method="cif",
        only_zero=only_zero, tol=tol)


def manual_calibration(zero_deg, displacement_deg, wavelength_a, *,
                       kalpha2="k1", kbeta_filtered=True) -> AxisCalibration:
    """无标样时直接采用手动 zero/k（例如历史标样只借 zero）。"""
    return AxisCalibration(
        standard="manual", wavelength_a=float(wavelength_a),
        zero_deg=float(zero_deg), displacement_deg=float(displacement_deg),
        matches=[], unmatched=[], rms_deg=float("nan"), peak_count=0,
        kalpha2=str(kalpha2), kbeta_filtered=bool(kbeta_filtered),
        method="manual", success=True,
        message="manual zero/displacement; no peak fit")
