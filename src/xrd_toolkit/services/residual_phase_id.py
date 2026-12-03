"""混合相峰位认相：扣主相后对剩余峰再筛（2026-12-03）。

物相工作台的 [扣主相再筛] 与 `scripts/screen_residual_phases.py` 共用
这一套纯逻辑（通用，不绑定材料）：

1. 稳健基线 + kσ 寻峰，按当前靶材 Kα1/Kα2 的 2θ 差合并双线肩；
2. 用选中主相的 CIF 晶胞（固定 scale、给定 2θ 零位）扣掉它匹配的
   观测峰；
3. 对剩余峰再筛相，并给每个候选"最强 8 条理论线命中几条"
   （`strong_hits`）——低计数/杂峰多时，它比未加权的 coverage 可信；
4. 对候选做峰位晶胞精修（七晶系），只用于验证，不作为最终晶胞；
5. 生成一段中文结论：主相、第二相候选/置信度、未解释峰、限制。

这里不碰 Qt；GUI/脚本只负责传曲线、相库、主相路径和显示结果。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from xrd_toolkit.services.background import estimate_baseline_sliding
from xrd_toolkit.services.peak_finding import find_peaks_1d, finite_runs
from xrd_toolkit.simulation import load_structure, phase_search as ps
from xrd_toolkit.simulation.cell_refine import refine_cell

LAM1 = 1.5406
LAM2 = 1.54439
DEFAULT_TOL_DEG = 0.12
DEFAULT_SIGMA = 5.0
DEFAULT_MIN_FRACTION = 0.005
DEFAULT_MIN_DISTANCE = 0.08
DEFAULT_MAX_PEAKS = 80
STRONG_TOP_N = 8


def kalpha2_sep_deg(tth: float, lam1: float = LAM1,
                    lam2: float = LAM2) -> float:
    """Kα2 相对 Kα1 在同一反射上的 2θ 差（度）。"""
    theta = np.radians(float(tth) / 2.0)
    return float(2.0 * np.tan(theta) * (float(lam2) - float(lam1))
                 / float(lam1) * 180.0 / np.pi)


def clean_peaks(tth, intensity, *, sigma_n=DEFAULT_SIGMA,
                min_fraction=DEFAULT_MIN_FRACTION,
                min_distance=DEFAULT_MIN_DISTANCE, tmin=0.0,
                max_peaks=DEFAULT_MAX_PEAKS,
                kalpha2_lam=(LAM1, LAM2)):
    """稳健基线 + 寻峰 + 合并 Kα2 肩。

    `kalpha2_lam=(λ1, λ2)`（Å）按当前靶材算 Kα2 间距；传 None/()
    表示不合并。返回 `(peaks, heights, sigma)`：peaks 是 `FoundPeak`
    列表（按 2θ 升序），heights 是对应峰高，sigma 是稳健噪声估计。
    """
    tth = np.asarray(tth, dtype=float)
    intensity = np.asarray(intensity, dtype=float)
    # 处理产物用 NaN 表示裁剪掉、没有数据的区间：按有限段分别寻峰，
    # 与 `phase_search.observed_peaks` 同一口径，不能把 NaN 喂给
    # find_peaks_1d。
    found = []
    residuals = []
    for seg_t, seg_y in finite_runs(tth, intensity):
        bg = estimate_baseline_sliding(seg_t, seg_y, 0.2)
        residuals.append(np.asarray(seg_y) - np.asarray(bg))
        found.extend(find_peaks_1d(
            seg_t, seg_y, baseline=bg,
            min_prominence=None,
            min_peak_fraction=float(min_fraction),
            min_distance_deg=float(min_distance),
            max_peaks=int(max_peaks)))
    if residuals:
        residual = np.concatenate(residuals)
        sigma = float(np.median(np.abs(residual))) * 1.4826
    else:
        sigma = 0.0
    if sigma > 0:
        found = [p for p in found
                 if float(p.prominence) >= float(sigma_n) * sigma]
    found = [p for p in found if float(p.center) >= float(tmin)]
    found.sort(key=lambda p: p.center)
    merged = []
    for peak in found:
        if merged and kalpha2_lam and len(kalpha2_lam) >= 2:
            prev = merged[-1]
            sep = float(peak.center) - float(prev.center)
            predicted = kalpha2_sep_deg(
                prev.center, kalpha2_lam[0], kalpha2_lam[1])
            if (abs(sep - predicted) <= 0.04
                    and peak.height <= 1.3 * prev.height):
                continue          # 后一根是前一根的 Kα2 肩
        merged.append(peak)
    heights = np.asarray([float(p.height) for p in merged], dtype=float)
    return merged, heights, sigma


def match_positions(obs, theoretical, tol):
    """理论峰 → 观测峰的一对一匹配（2θ 最近邻）。

    返回 `(used_indices, pairs)`；pairs 是 `(obs_deg, calc_deg)`。
    """
    obs = np.asarray(obs, dtype=float)
    used = set()
    pairs = []
    for x in np.sort(np.asarray(theoretical, dtype=float)):
        j = int(np.argmin(np.abs(obs - x)))
        if abs(float(obs[j]) - x) <= float(tol) and j not in used:
            used.add(j)
            pairs.append((float(obs[j]), float(x)))
    return sorted(used), pairs


def theoretical_positions(structure, scale, zero, tmin, tmax,
                          wavelength=LAM1):
    """候选相的理论 2θ（只留强度 >= 2% 的峰，按 2θ 升序）。"""
    lam = float(wavelength)
    d0, inten = ps.reflection_data(structure, lam, tmin, tmax)
    strong = np.asarray(inten) >= 0.02
    tt, _ = ps.scaled_positions(np.asarray(d0)[strong],
                                np.asarray(inten)[strong], lam,
                                float(scale), float(zero))
    return np.sort(np.asarray(tt, dtype=float))


def estimate_main_zero(structure, obs, heights, scale, *,
                       search_deg=0.8, min_intensity=0.05,
                       wavelength=LAM1):
    """用选中主相估计 2θ 零位（强线逐峰位移的中位数）。

    筛相时的全局零位来自"第一名"；如果第一名不是用户选的主相，零位会
    偏，扣主相时一根都扣不掉。这里只让主相自己的强线参与：每条理论
    强线找最近的观测峰，取 (obs − calc) 的中位数；少于 3 条强线或中位
    超出 ±search_deg 就退回 0。比"网格里谁匹配得多"稳：容差内多个零位
    都能匹配时，中位数不会被低角密集峰带到错误的一端。
    """
    obs = np.asarray(obs, dtype=float)
    lam = float(wavelength)
    d0, inten = ps.reflection_data(
        structure, lam, float(obs.min()) - 2, float(obs.max()) + 2)
    keep = np.asarray(inten) >= float(min_intensity)
    d0, inten = np.asarray(d0)[keep], np.asarray(inten)[keep]
    if d0.size == 0:
        return 0.0
    tt, _ii = ps.scaled_positions(d0, inten, lam, float(scale), 0.0)
    shifts = []
    used = set()
    for x in np.sort(tt):
        j = int(np.argmin(np.abs(obs - x)))
        shift = float(obs[j]) - x
        if abs(shift) <= float(search_deg) and j not in used:
            used.add(j)
            shifts.append(shift)
    if len(shifts) < 3:
        return 0.0
    zero = float(np.median(shifts))
    if abs(zero) > float(search_deg):
        return 0.0
    return zero


def strong_line_matches(structure, obs, scale, zero, tol, *,
                        top_n=STRONG_TOP_N, wavelength=LAM1):
    """候选相最强 top_n 条理论线 → 命中的观测峰 2θ（升序）与总数。"""
    obs = np.asarray(obs, dtype=float)
    lam = float(wavelength)
    d0, inten = ps.reflection_data(structure, lam,
                                   float(obs.min()) - 2,
                                   float(obs.max()) + 2)
    if np.asarray(d0).size == 0:
        return [], 0
    order = np.argsort(-np.asarray(inten))[:int(top_n)]
    tt, _ = ps.scaled_positions(np.asarray(d0)[order],
                                np.asarray(inten)[order], lam,
                                float(scale), float(zero))
    matched = []
    for x in np.sort(tt):
        j = int(np.argmin(np.abs(obs - x)))
        if abs(float(obs[j]) - x) <= float(tol):
            matched.append(float(obs[j]))
    return sorted(matched), int(top_n)


def strong_line_hits(structure, obs, scale, zero, tol, *,
                     top_n=STRONG_TOP_N, wavelength=LAM1):
    """候选相最强的 top_n 条理论线有几条落在观测峰上。

    未加权的 coverage 会被大量噪声峰带偏；这条指标只问"这个相最强的
    几条线在不在"，更适合低计数/杂峰多的实验室谱。水合盐有织构时
    强线也可能被压低，所以它只用于排序参考，不是硬门槛。
    """
    matched, total = strong_line_matches(
        structure, obs, scale, zero, tol, top_n=top_n,
        wavelength=wavelength)
    return len(matched), total


@dataclass
class ResidualCandidate:
    """残余筛相的一行：候选相 + 强线命中 + 可选晶胞验证。"""

    match: object
    strong_hits: int
    strong_total: int
    cell: object = None          # CellRefineResult | None
    matched: list = field(default_factory=list)   # 全部理论峰匹配到的剩余峰
    strong_matched: list = field(default_factory=list)  # 最强 8 条线的匹配

    @property
    def name(self):
        return Path(self.match.path).stem


@dataclass
class ResidualScreenResult:
    """扣主相再筛的完整结果（GUI/脚本共用）。"""

    main_name: str
    main_scale: float
    zero: float
    peaks: np.ndarray
    heights: np.ndarray
    main_matched: list
    residual: np.ndarray
    candidates: list
    unexplained: np.ndarray
    sigma: float = 0.0
    library: str = ""

    def _best(self):
        if not self.candidates:
            return None
        return max(self.candidates, key=lambda c: (c.strong_hits,
                                                   c.match.score))

    def conclusion(self) -> str:
        """一句话结论（给界面/报告用；不写回 CIF、不做定量）。"""
        best = self._best()
        n_main = len(self.main_matched)
        head = (f"主相：{self.main_name}（匹配 {n_main} 根）；"
                f"剩余 {self.residual.size} 根观测峰")
        if self.residual.size < 3:
            return (head + "。主相以外剩余峰少于 3 根：未检出可信第二相；"
                    "XRD 只对结晶相有效，不含定量。")
        if best is None:
            return (head + "。第二相未定：相库里没有候选能解释剩余峰。"
                    "未解释峰见下；XRD 只对结晶相有效，不含定量。")
        cell_ok = (best.cell is None or len(best.cell.matches) >= 4)
        # 只命中强线但几乎不覆盖剩余峰（coverage 很低）时，可能是简单
        # 立方相在噪声峰上"碰巧"对齐，不能算中等置信。
        if (best.strong_hits >= 5 and best.match.coverage >= 0.20
                and cell_ok):
            text = (head + f"。第二相候选：{best.name}（最强 "
                    f"{best.strong_total} 条理论线命中 {best.strong_hits} 条，"
                    "中等置信）")
        elif best.strong_hits >= 4 or best.match.coverage >= 0.35:
            text = (head + f"。第二相候选：{best.name}（最强 "
                    f"{best.strong_total} 条理论线命中 {best.strong_hits} 条，"
                    "低置信）")
        else:
            text = (head + f"。第二相未定；最相近的是 {best.name}（最强 "
                    f"{best.strong_total} 条理论线只命中 {best.strong_hits} "
                    "条，证据不足）")
        if self.unexplained.size:
            text += f"；未解释峰 {self.unexplained.size} 根"
        text += ("。注意：结果只基于峰位与当前相库；未入库的相无法识别，"
                 "也不能给相含量/工艺结论。")
        return text

    def report(self) -> str:
        """人读报告（中文，相名保留英文）。"""
        lines = [
            "=== 扣主相再筛（峰位认相） ===",
            f"相库：{self.library}",
            f"主相：{self.main_name}（scale {self.main_scale:.4f}，"
            f"零位 {self.zero:+.4f}°）",
            f"观测峰：{self.peaks.size} 根（噪声 σ≈{self.sigma:.2f}）",
            f"主相匹配：{len(self.main_matched)} 根",
        ]
        if self.main_matched:
            lines.append("  " + "；".join(
                f"{o:.3f}°" for o, _c in self.main_matched))
        lines.append(f"剩余观测峰：{self.residual.size} 根")
        lines.append("")
        lines.append("--- 残余候选 ---")
        for i, cand in enumerate(self.candidates, start=1):
            cell_text = ""
            if cand.cell is not None:
                cell = cand.cell
                cell_text = (f" 晶胞 a={cell.cell['a']:.4f}"
                             + (f" b={cell.cell['b']:.4f}"
                                if abs(cell.cell['b'] - cell.cell['a']) > 1e-4
                                else "")
                             + (f" c={cell.cell['c']:.4f}"
                                if abs(cell.cell['c'] - cell.cell['a']) > 1e-4
                                else "")
                             + f" RMS {cell.rms_deg:.4f}°"
                             + f" 匹配 {len(cell.matches)}")
            lines.append(
                f"{i:2d}. {cand.name:42s} score {cand.match.score:.3f} "
                f"cov {cand.match.coverage:.2f} pur {cand.match.purity:.2f} "
                f"强线 {cand.strong_hits}/{cand.strong_total}"
                + cell_text)
        if not self.candidates:
            lines.append("（没有足够剩余峰）")
        lines.append("")
        lines.append("--- 未解释的剩余峰 (2θ，相对最佳候选的最强线) ---")
        lines.append(" ".join(f"{x:.3f}" for x in self.unexplained)
                     or "（无）")
        lines.append("")
        lines.append("--- 结论 ---")
        lines.append(self.conclusion())
        return "\n".join(lines)


def run_residual_screen(tth, intensity, library, main_path, *,
                        wavelength=LAM1, zero=None, tol=DEFAULT_TOL_DEG,
                        sigma_n=DEFAULT_SIGMA,
                        min_fraction=DEFAULT_MIN_FRACTION,
                        min_distance=DEFAULT_MIN_DISTANCE,
                        tmin=0.0, max_peaks=DEFAULT_MAX_PEAKS,
                        main_scale=1.0, top=8, validate_cells=True,
                        kalpha2_lam=(LAM1, LAM2)):
    """扣主相后对剩余峰再筛；返回 `ResidualScreenResult`。

    `main_path` 是主相 CIF；`library` 是相库目录；`zero` 是已知 2θ
    零位（通常来自主相拟合/筛相估计）。`main_scale` 默认 1.0——不要让
    粗扫 scale 为了多匹配噪声峰把主相晶胞带偏。
    """
    tth = np.asarray(tth, dtype=float)
    intensity = np.asarray(intensity, dtype=float)
    peaks, heights, sigma = clean_peaks(
        tth, intensity, sigma_n=sigma_n, min_fraction=min_fraction,
        min_distance=min_distance, tmin=tmin, max_peaks=max_peaks,
        kalpha2_lam=kalpha2_lam)
    obs = np.asarray([float(p.center) for p in peaks], dtype=float)
    if obs.size < 3:
        raise ValueError("有效观测峰少于 3 根，无法扣主相再筛")
    main_structure = load_structure(str(main_path))
    if zero is None:
        zero = estimate_main_zero(
            main_structure, obs, heights, float(main_scale),
            wavelength=float(wavelength))
    zero = float(zero)
    tt = theoretical_positions(
        main_structure, float(main_scale), zero,
        float(obs.min()) - 2, float(obs.max()) + 2,
        wavelength=float(wavelength))
    used, main_pairs = match_positions(obs, tt, float(tol))
    residual = np.delete(obs, used)
    candidates = []
    if residual.size >= 3:
        rows = ps.screen_phases(
            residual, library, float(wavelength),
            float(residual.min()), float(residual.max()), float(zero),
            skip_names=(Path(main_path).name,), tol=float(tol))
        for row in rows[:max(1, int(top))]:
            strong_matched, total = strong_line_matches(
                row.structure, residual, row.scale, float(zero),
                float(tol), wavelength=float(wavelength))
            hits = len(strong_matched)
            cell = None
            if validate_cells:
                try:
                    cell = refine_cell(
                        row.structure, residual, wavelength=float(wavelength),
                        match_tol_deg=float(tol), max_hkl=12,
                        zero0=float(zero))
                except Exception:              # noqa: BLE001
                    cell = None
            ctt = theoretical_positions(
                row.structure, row.scale, float(zero),
                float(residual.min()) - 2, float(residual.max()) + 2,
                wavelength=float(wavelength))
            matched, _pairs = match_positions(residual, ctt, float(tol))
            candidates.append(ResidualCandidate(
                match=row, strong_hits=hits, strong_total=total,
                cell=cell, matched=[float(residual[i]) for i in matched],
                strong_matched=strong_matched))
    # 未解释峰：相对**最佳候选的最强线**，不是相对全部候选的全部理论峰
    # ——后者会把噪声峰也“解释”掉，假装拟合很好。
    best = None
    if candidates:
        best = max(candidates, key=lambda c: (c.strong_hits, c.match.score))
    strong_all = set(best.strong_matched) if best is not None else set()
    unexplained = np.asarray(
        [float(x) for x in residual if float(x) not in strong_all],
        dtype=float)
    return ResidualScreenResult(
        main_name=Path(main_path).stem,
        main_scale=float(main_scale), zero=float(zero),
        peaks=obs, heights=heights, main_matched=main_pairs,
        residual=residual, candidates=candidates,
        unexplained=unexplained, sigma=float(sigma),
        library=str(library))
