"""按选中相自动找峰（候选相验证，2026-12-04）。

普通盲筛要求候选解释大部分观测峰；有些样品（例如 MXENE 上的残余
Ti₃AlC₂）主峰属于别的相，盲筛会把目标相压到后面。这里不做全库排名，
只拿选中的 CIF 的强线，在观测曲线上做**全局一致匹配**：

* 不是每根理论线各自找“附近最高峰”；
* 先扫全局 zero/scale，让尽可能多的理论强线在紧容差内同时对上；
* 一对一 Hungarian 分配，宁可留空，不硬配；
* 对不上的理论线保留在 missing 里；
* 给出“至少需要几根峰才能精修”的门槛，避免假装拟合成功。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares, linear_sum_assignment
from scipy.signal import find_peaks

from xrd_toolkit.simulation import phase_search as ps
from xrd_toolkit.simulation.cell_refine import peak_budget


@dataclass
class AutoPeakResult:
    found: list                         # (obs, calc, ring)
    missing: list                       # (calc, intensity, ring)
    peaks: np.ndarray
    min_zero: int
    min_k: int
    scale: float = 1.0
    zero: float = 0.0
    message: str = ""

    @property
    def enough_zero(self):
        return len(self.found) >= int(self.min_zero)

    @property
    def enough_k(self):
        return len(self.found) >= int(self.min_k)


def _calc_positions(d0, lam, scale, zero):
    tth, _ = ps.scaled_positions(
        np.asarray(d0, dtype=float), np.ones_like(d0), float(lam),
        float(scale), float(zero))
    return np.asarray(tth, dtype=float)


def _match(obs, calc, tol):
    """一对一最小残差匹配；超出 tol 的一律不配。"""
    obs = np.asarray(obs, dtype=float)
    calc = np.asarray(calc, dtype=float)
    if not obs.size or not calc.size:
        return np.asarray([], dtype=int), np.asarray([], dtype=int), \
            np.asarray([], dtype=float)
    diff = np.abs(obs[:, None] - calc[None, :])
    cost = np.where(diff <= float(tol), diff, 1e6)
    rows, cols = linear_sum_assignment(cost)
    keep = diff[rows, cols] <= float(tol)
    return rows[keep], cols[keep], diff[rows[keep], cols[keep]]


def auto_peaks_for_candidate(structure, tth, intensity, wavelength_a,
                             *, scale=1.0, zero=0.0,
                             tol=0.15, zero_range=0.8,
                             scale_range=0.005,
                             min_intensity=0.05,
                             min_prom_fraction=0.01,
                             max_reflections=30) -> AutoPeakResult:
    """用选中 CIF 的强线在曲线附近做全局一致找峰。"""
    t = np.asarray(tth, dtype=float)
    y = np.asarray(intensity, dtype=float)
    good = np.isfinite(t) & np.isfinite(y)
    t, y = t[good], y[good]
    if t.size < 20:
        return AutoPeakResult([], [], np.asarray([]), 0, 0,
                              message="曲线有效点太少")
    order = np.argsort(t)
    t, y = t[order], y[order]
    lam = float(wavelength_a)
    d0, inten = ps.reflection_data(
        structure, lam, float(t.min()), float(t.max()))
    if d0.size == 0:
        return AutoPeakResult([], [], np.asarray([]), 0, 0,
                              message="这个 CIF 在曲线范围内没有理论峰")
    strong = inten >= float(min_intensity)
    d0, inten = d0[strong], inten[strong]
    if d0.size > int(max_reflections):
        keep = np.argsort(-inten)[:int(max_reflections)]
        d0, inten = d0[keep], inten[keep]
    if d0.size == 0:
        return AutoPeakResult([], [], np.asarray([]), 0, 0,
                              message="这个 CIF 没有足够强的理论线")

    span = float(np.nanmax(y) - np.nanmin(y))
    prom = max(float(min_prom_fraction) * span, 1e-12)
    obs_idx, _props = find_peaks(y, prominence=prom, distance=2)
    obs = np.asarray(t[obs_idx], dtype=float)
    if obs.size == 0:
        return AutoPeakResult([], [], np.asarray([]),
                              peak_budget(structure,
                                          refine_zero=True,
                                          refine_displacement=False),
                              peak_budget(structure,
                                          refine_zero=True,
                                          refine_displacement=True),
                              message="曲线上没有找到局部峰")

    scale0 = float(scale) if np.isfinite(scale) else 1.0
    zero0 = float(zero) if np.isfinite(zero) else 0.0
    best = None
    # 粗扫：scale 小幅 + zero；只用紧容差一对一匹配，不找“最高峰”。
    for sc in np.linspace(max(0.90, scale0 - float(scale_range)),
                          min(1.10, scale0 + float(scale_range)), 9):
        calc_base = _calc_positions(d0, lam, sc, 0.0)
        for z in np.arange(-float(zero_range), float(zero_range) + 1e-9,
                           0.04):
            calc = calc_base + z
            rows, cols, diff = _match(obs, calc, tol)
            if not rows.size:
                continue
            key = (int(rows.size), -float(np.median(diff)))
            if best is None or key > best[0]:
                best = (key, float(sc), float(z), rows, cols)
    if best is None:
        return AutoPeakResult([], [], np.asarray([]),
                              peak_budget(structure, refine_zero=True,
                                          refine_displacement=False),
                              peak_budget(structure, refine_zero=True,
                                          refine_displacement=True),
                              message="理论强线和观测峰在紧容差内没有一致解")
    _key, sc, z, rows, cols = best

    # 只用匹配上的峰精修 scale/zero；允许少量离群点（soft_l1）。
    for _ in range(3):
        calc = _calc_positions(d0, lam, sc, z)
        rows, cols, diff = _match(obs, calc, tol)
        if rows.size < 4:
            break

        weights = np.sqrt(np.maximum(inten[cols], 0.05))

        def residual(q):
            return ((_calc_positions(d0[cols], lam, q[0], q[1])
                     - obs[rows]) * weights)

        fit = least_squares(
            residual, [sc, z],
            bounds=([max(0.85, scale0 - max(0.01, 2 * scale_range)), -1.0],
                    [min(1.15, scale0 + max(0.01, 2 * scale_range)), 1.0]),
            loss="soft_l1", f_scale=0.05,
            x_scale="jac", xtol=1e-12, ftol=1e-12, gtol=1e-12)
        sc, z = float(fit.x[0]), float(fit.x[1])

    calc = _calc_positions(d0, lam, sc, z)
    rows, cols, _diff = _match(obs, calc, tol)
    used_obs = set(int(r) for r in rows)
    used_ring = set(int(c) for c in cols)
    found = [(float(obs[int(r)]), float(calc[int(c)]), int(c))
             for r, c in zip(rows, cols)]
    missing = [(float(calc[r]), float(inten[r]), int(r))
               for r in range(calc.size) if r not in used_ring]
    found.sort(key=lambda item: item[0])
    return AutoPeakResult(
        found=found, missing=missing,
        peaks=np.asarray([p[0] for p in found], dtype=float),
        min_zero=peak_budget(structure, refine_zero=True,
                             refine_displacement=False),
        min_k=peak_budget(structure, refine_zero=True,
                          refine_displacement=True),
        scale=float(sc), zero=float(z),
    )
