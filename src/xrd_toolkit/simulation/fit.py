"""全谱最小二乘拟合（2026-10-22，向 GSAS-II 口径看齐的"精修本体"）。

第七周只做到"一组参数 → 一条谱"；本模块把方向反过来：给一条实验谱，
解出让模拟谱最像实验的那组参数。目标函数与 GSAS-II 一样是加权最小
二乘（Rwp），峰形用 `gsas_profile` 的面积守恒伪 Voigt，所以峰宽变化
时峰面积守恒——这正是能同时拟合"峰顶"和"峰间底部"的前提。

模型（逐点）：

    y_calc(x) = scale · Σ_k I_k · PV_area(x; 2θ_k, Γ_k, η_k)
                + B(x)

    I_k       = m_k·|F_k|²·LP(θ_k)（来自 core 的峰表，面积口径）
    Γ_k, η_k  由 U/V/W/X/Y/Z + Size/Mustrain 按 GSAS-II 公式给出
    B(x)      背景：Chebyshev 多项式、外部固定数组，或固定数组 +
              0.25° 分段线性修正（可用 background_smooth 加曲率罚项，
              防止背景去补偿峰模型误差）
    scale     比例因子

**scale 与背景系数是线性参数**：每步非线性参数给定时，用加权线性
最小二乘一次解出（变量投影），所以优化器只管峰形参数，收敛更稳。

用法（最小）：

    from xrd_toolkit.simulation.fit import fit_pattern
    res = fit_pattern(structure, tth, counts, wavelength=0.1223,
                      free=("zero", "u", "v", "w", "x", "y"),
                      background=6, weights="poisson")
    print(res.report())

拟合结果里的 `params` 是 GSAS 口径（U/V/W centideg²、X/Y/Z centideg、
Size µm、Mustrain = 4ε·10⁶），报告直接可与 GSAS-II 的参数表对照。
"""
import bisect
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from scipy.optimize import least_squares, lsq_linear

from xrd_toolkit.simulation import core
from xrd_toolkit.simulation.cell_refine import (
    cell_from_params, crystal_system, d_spacing, param_names)
from xrd_toolkit.simulation.gsas_profile import (
    polarization,
    pv_area_normalized,
    reflection_sig_gam,
    sig_gam_to_fwhm_eta,
)
from xrd_toolkit.simulation.quantitative import (
    WT_NOTE, PhaseQuantity, phase_weight_percent)
from xrd_toolkit.simulation.site_model import SiteModel


class FitCancelled(RuntimeError):
    """用户主动停止精修（后台残差函数里抛出，向上终止 least_squares）。"""


def _check_cancel(cancel_event):
    """如果调用方设置了取消事件，就在下一个残差/线性求解点退出。"""
    if cancel_event is not None and cancel_event.is_set():
        raise FitCancelled("精修已取消")

# 可优化的参数与默认边界（GSAS-II 口径）
DEFAULT_BOUNDS = {
    "zero": (-1.0, 1.0),
    # 样品位移：Δ2θ = 系数·cosθ（度）。与 zero（常数平移）不同，低角
    # 更敏感；平板/毛细管样品都可能有，属于通用几何修正。
    "sample_displacement": (-1.0, 1.0),
    "u": (-1.0e5, 1.0e5),
    "v": (-1.0e5, 1.0e5),
    "w": (0.0, 1.0e6),
    # X/Y 是 Lorentzian 宽，负值没有物理意义；负 Y 会变成"抑制尾巴"的
    # 非物理旋钮（实测会把峰间底部拉成 -20 counts）。需要时用 bounds 覆盖。
    # a/b/c 的默认边界会在 fit_pattern 里按 CIF 的初始晶胞覆盖（±1 Å）
    "a": (0.1, 1.0e3),
    "b": (0.1, 1.0e3),
    "c": (0.1, 1.0e3),
    # 任意晶系的晶胞角；具体能放开哪几个由晶系约束决定（见
    # cell_refine.param_names）。默认范围留得宽，初始值 ±15° 的紧边界
    # 在 fit_pattern 里覆盖。
    "alpha": (10.0, 170.0),
    "beta": (10.0, 170.0),
    "gamma": (10.0, 170.0),
    "x": (0.0, 1.0e4),
    "y": (0.0, 1.0e4),
    "z": (-1.0e4, 1.0e4),
    "size_um": (1.0e-4, 1.0e6),
    "mustrain": (0.0, 1.0e7),
    "b_iso": (0.0, 50.0),
    "polariz": (0.0, 1.0),
}

# 默认分阶段（先标度/背景/零点/常数宽，再 Caglioti，再样品微结构，
# 再仪器 Lorentzian，最后温度因子/偏振）。**Size 放在 X/Y 之前**：
# 两者都长尾巴，先让尺寸项吃样品/基线留下的尾巴，避免 X/Y 用负值
# 去"抑制"尾巴（非物理，还会把峰间底部拉低）。
DEFAULT_STAGES = (
    ("zero", "sample_displacement", "w"),
    # 晶胞长度与角度放在同一阶段：单斜/三斜里角度和长度耦合，
    # 先修长度再修角度会把优化器锁在错的谷底（2026-12-07 实测）。
    ("a", "b", "c", "alpha", "beta", "gamma"),
    ("u", "v", "w"),
    ("size_um", "mustrain"),
    ("x", "y"),
    ("b_iso",),
    ("polariz",),
    # 收口：Caglioti 与 X/Y 有强耦合，分开各精修一次后再联合抛光一遍
    # （2026-10-23 实测 LaB6：不抛光时 X/Y 阶段被前一步 U/V/W 的落点
    # 锁在次优谷底，Rwp 4.65；联合后回到 4.55 且峰高比 1.005）。
    ("u", "v", "w", "x", "y"),
    # 晶胞、零点与常数宽也强耦合（立方晶胞尤其）：最后再联合收口一次。
    ("zero", "w", "a", "b", "c", "alpha", "beta", "gamma"),
)

_ALLOWED = set(DEFAULT_BOUNDS)
CELL_PARAM_NAMES = ("a", "b", "c", "alpha", "beta", "gamma")


def cell_free_names(system, cell0):
    """某晶系在全谱精修里**实际可用**的 free 参数名。

    cell_refine.param_names 给单斜返回占位名 "angle"（峰位级求解器用），
    这里换成初始晶胞里那个非 90° 角的真实名字（alpha/beta/gamma）。
    """
    if system == "monoclinic":
        angles = tuple(float(v) for v in cell0[3:6])
        index = int(np.argmax([abs(v - 90.0) for v in angles]))
        return ("a", "b", "c", ("alpha", "beta", "gamma")[index])
    return tuple(param_names(system))


@dataclass
class FitResult:
    """一次全谱拟合的结果（数字 + 曲线 + 报告）。"""
    params: dict
    stderr: dict
    rwp: float
    rp: float
    chi2: float
    reduced_chi2: float
    n_obs: int
    n_params: int
    success: bool
    message: str
    tth: np.ndarray
    y_obs: np.ndarray
    y_calc: np.ndarray
    residual: np.ndarray
    background: np.ndarray
    scale: float
    background_coeffs: np.ndarray = field(default_factory=lambda: np.array([]))
    initial: dict = field(default_factory=dict)
    stages: tuple = ()
    peak_intensities: Optional[np.ndarray] = None
    peak_table_intensities: Optional[np.ndarray] = None
    # 主相峰表的归一化因子（原始强度最大值）；相分数用
    # Σ(I_fit) × norm / 100 还原绝对强度
    peak_table_norm: Optional[float] = None
    # 额外相峰表的 norm / 强度和：相分数用 scale × sum × norm/100
    extra_phase_norm: Optional[dict] = None
    extra_phase_table_sum: Optional[dict] = None
    peak_tth: Optional[np.ndarray] = None
    # 主相逐峰 hkl（与 peak_tth 对齐；合并峰表或无 hkl 时为 None）
    peak_hkl: Optional[np.ndarray] = None
    # 第二相（如 Al 基片）的峰位：{label: 2θ 数组}，给布拉格刻度用
    extra_peak_tth: Optional[dict] = None
    extra_peak_hkl: Optional[dict] = None
    # 第二相逐反射强度（Le Bail 模式）：{label: {tth, i_fit, i_table}}
    extra_lebail: Optional[dict] = None
    # 主相标签（化学式，如 LaB6），给布拉格刻度行命名
    phase_label: Optional[str] = None
    # 结构精修后的位点坐标：{标签: (wyckoff, x, y, z)}（分数坐标）
    site_coords: dict = field(default_factory=dict)
    # 线性参数（scale/强度修正/背景）的协方差：给相分数 esd 用。
    # 只含线性块；非线性参数（晶胞/峰形）的协方差不在内。
    linear_names: Optional[list] = None
    linear_cov: Optional[np.ndarray] = None
    # 定量相分数（wt%）：只对拟合模型里的晶态相；见 quantitative.py
    phase_weights: Optional[list] = None
    phase_weight_note: str = ""

    def report(self) -> str:
        """人读的参数表 + 拟合优度（英文，便于直接贴报告）。"""
        lines = [
            f"Rwp = {self.rwp:.3f}%   Rp = {self.rp:.3f}%   "
            f"chi2 = {self.chi2:.4g}   reduced chi2 = {self.reduced_chi2:.4g}",
            f"n_obs = {self.n_obs}   n_params = {self.n_params}   "
            f"success = {self.success}   ({self.message})",
            f"{'parameter':>10} {'initial':>12} {'fitted':>12} {'esd≈':>10}",
        ]
        for name in self.params:
            if name in ("scale", "size_mix", "strain_mix") or \
                    name.startswith("intensity_a"):
                continue
            init = self.initial.get(name, float("nan"))
            esd = self.stderr.get(name, float("nan"))
            lines.append(f"{name:>10} {init:12.6g} {self.params[name]:12.6g} "
                         f"{esd:10.3g}")
        lines.append(f"{'scale':>10} {'':>12} {self.scale:12.6g}")
        if (self.peak_intensities is not None
                and self.peak_table_intensities is not None):
            good = self.peak_table_intensities > 0.0
            if np.any(good):
                ratio = (self.peak_intensities[good]
                         / self.peak_table_intensities[good])
                lines.append(
                    f"Le Bail: {len(ratio)} per-peak intensities; "
                    f"fit/table ratio median {np.median(ratio):.3f} "
                    f"range {ratio.min():.2f}–{ratio.max():.2f}")
                # 逐峰明细（2026-10-26）：报告"能出的数据都写上"，
                # 免得强度修正只能从图上看趋势。
                if self.peak_tth is not None and \
                        len(self.peak_tth) == len(self.peak_intensities):
                    lines.append(f"{'2theta':>10} {'I_fit':>12} "
                                 f"{'I_table':>12} {'fit/table':>10}")
                    for pos, i_fit, i_tab in zip(
                            self.peak_tth, self.peak_intensities,
                            self.peak_table_intensities):
                        i_fit = float(i_fit)
                        i_tab = float(i_tab)
                        r = i_fit / i_tab if i_tab else float("nan")
                        lines.append(f"{float(pos):10.4f} {i_fit:12.6g} "
                                     f"{i_tab:12.6g} {r:10.3f}")
        a_names = [n for n in self.params if n.startswith("intensity_a")]
        if a_names:
            terms = " ".join(
                f"{'+' if self.params[n] >= 0 else '−'}"
                f"{abs(self.params[n]):.4f}·z^{i}"
                for i, n in enumerate(a_names, start=1))
            lines.append(f"intensity correction: 1 {terms}")
        labels = sorted({n.split(":", 1)[0] for n in self.params if ":" in n})
        for label in labels:
            p = self.params
            mode = (" (Le Bail per-reflection, scale=strongest)"
                    if label in (self.extra_lebail or {}) else "")
            lines.append(
                f"extra phase {label}: "
                f"scale={p.get(f'{label}:scale', float('nan')):.4g}"
                f"{mode} "
                f"cell=({p.get(f'{label}:a', float('nan')):.4f}, "
                f"{p.get(f'{label}:b', float('nan')):.4f}, "
                f"{p.get(f'{label}:c', float('nan')):.4f}) "
                f"size={p.get(f'{label}:size_um', float('nan')):.4g} µm "
                f"B={p.get(f'{label}:b_iso', float('nan')):.3g}")
        # 第二相的布拉格峰位也落成数字（图上的刻度行只给眼睛看）
        for label, pos in (self.extra_peak_tth or {}).items():
            arr = np.asarray(pos, dtype=float)
            if arr.size:
                lines.append(f"extra phase {label} Bragg 2theta: "
                             + " ".join(f"{v:.4f}" for v in arr))
        # 第二相逐反射强度（Le Bail 模式）：织构模型不可靠时，峰强交给数据
        for label, data in (self.extra_lebail or {}).items():
            i_fit = np.asarray(data["i_fit"], dtype=float)
            i_tab = np.asarray(data["i_table"], dtype=float)
            cut = 1e-9 * float(np.max(i_tab)) if i_tab.size else 0.0
            good = i_tab > max(cut, 1e-9)
            if not np.any(good):
                continue
            ratio = i_fit[good] / i_tab[good]
            lines.append(
                f"extra phase {label} (Le Bail): {int(np.count_nonzero(good))} "
                f"per-reflection intensities; fit/table ratio median "
                f"{np.median(ratio):.3f} range {ratio.min():.3f}–"
                f"{ratio.max():.3f}")
            lines.append(f"{'2theta':>10} {'I_fit':>12} "
                         f"{'I_table':>12} {'fit/table':>10}")
            for pos, f_val, t_val in zip(data["tth"], i_fit, i_tab):
                if not (t_val > max(cut, 1e-9)):
                    continue
                r = f_val / t_val if t_val else float("nan")
                lines.append(f"{float(pos):10.4f} {float(f_val):12.6g} "
                             f"{float(t_val):12.6g} {r:10.3f}")
        # 主相峰位：Le Bail 时上面的逐峰表已含位置，这里只补结构拟合
        if self.peak_tth is not None and len(self.peak_tth) \
                and self.peak_intensities is None:
            lines.append("Bragg 2theta: "
                         + " ".join(f"{float(v):.4f}"
                                    for v in self.peak_tth))
        if len(self.background_coeffs):
            lines.append(f"background: correction coefficients "
                         f"{np.array2string(self.background_coeffs, precision=4)}")
        if self.site_coords:
            lines.append("site coordinates (fractional):")
            for label, vals in self.site_coords.items():
                wy, x, y, z = vals
                lines.append(f"  {label:>6} {wy:>4}  "
                             f"x={x:.5f} y={y:.5f} z={z:.5f}")
        if self.phase_weights:
            lines.append("")
            lines.append("=== quantitative phase fractions "
                         "(crystalline phases only) ===")
            lines.append(f"{'phase':>12} {'wt%':>9} {'S':>12} "
                         f"{'Z':>6} {'M':>11} {'V':>11}")
            for row in self.phase_weights:
                wt = ("—" if not np.isfinite(row.weight_percent)
                      else f"{row.weight_percent:.3f}")
                lines.append(
                    f"{row.label:>12} {wt:>9} {row.scale:12.5g} "
                    f"{row.z:6.2f} {row.molar_mass:11.3f} "
                    f"{row.volume:11.3f}")
                if row.warning:
                    lines.append(f"  warning: {row.warning}")
            if self.phase_weight_note:
                lines.append(self.phase_weight_note)
        if self.stages:
            lines.append("stages: " + " -> ".join("+".join(s) for s in self.stages))
        return "\n".join(lines)


# 峰表缓存（2026-11-17 原位提速）：同一结构 + 同一波长/范围/温度因子，
# 每帧重建峰表要 ~0.7 s（pymatgen 反射表 + 对称操作），原位批量里结构
# 不变，缓存后只付一次。只缓存"简单情形"（标量 b_iso、无 md、无动态
# 强度/逐位点模型）——那些路径会改表属性，不能共享。键带结构对象并
# 存一份引用，id 不会被复用；上限 16 张（约几十 MB）。
# 面积归一伪 Voigt 的常数（内联到 peak_curve/peak_columns 用；
# 2026-11-17 原位提速：几十万次小数组调用，函数/数组转换的开销比
# 数学本身还大）
_PV_K = 4.0 * math.log(2.0)
_PV_AREA_G = math.sqrt(math.pi / (4.0 * math.log(2.0)))
_PV_HALF_PI = math.pi / 2.0
# 峰形计算窗口（FWHM 倍数，GSAS-II 口径 50/75）。
_PEAK_WINDOW_LO = 50.0
_PEAK_WINDOW_HI = 75.0

_TABLE_CACHE = OrderedDict()
_TABLE_CACHE_LOCK = threading.Lock()
_TABLE_CACHE_MAX = 16


def _cached_peak_table(structure, wavelength, two_theta_range, nmax,
                       b_iso, polariz, *, keep_unmerged=False, md=None):
    """`_PeakTable(...)` 的缓存包装；不安全的情形直接新建。"""
    if md is not None or b_iso is None or isinstance(b_iso, dict):
        return _PeakTable(
            structure, wavelength, two_theta_range, nmax, b_iso, polariz,
            keep_unmerged=keep_unmerged, md=md)
    key = (id(structure), float(wavelength),
           tuple(float(x) for x in two_theta_range), int(nmax),
           float(b_iso), float(polariz), bool(keep_unmerged))
    with _TABLE_CACHE_LOCK:
        hit = _TABLE_CACHE.get(key)
        if hit is not None and hit[0] is structure:
            _TABLE_CACHE.move_to_end(key)
            return hit[1]
    table = _PeakTable(
        structure, wavelength, two_theta_range, nmax, b_iso, polariz,
        keep_unmerged=keep_unmerged, md=md)
    with _TABLE_CACHE_LOCK:
        _TABLE_CACHE[key] = (structure, table)
        while len(_TABLE_CACHE) > _TABLE_CACHE_MAX:
            _TABLE_CACHE.popitem(last=False)
    return table


class _PeakTable:
    """固定结构给出的反射表：位置、相对强度、s²（温度因子用）。

    强度在表内归一化到最强峰 = 100，绝对标度交给 scale。
    """

    def __init__(self, structure, wavelength, two_theta_range, nmax,
                 b_iso, polariz, keep_unmerged=False, md=None,
                 dynamic=False, md_refine=False, site_model=None):
        self.structure = structure      # 定量相分数要 Z/M/V
        self.a0, self.b0, self.c0 = (float(x) for x in structure.lattice.abc)
        self.alpha0, self.beta0, self.gamma0 = (
            float(x) for x in structure.lattice.angles)
        self.cell0 = (self.a0, self.b0, self.c0,
                      self.alpha0, self.beta0, self.gamma0)
        self.cell_system = crystal_system(structure.lattice)
        self.cubic = (max(self.a0, self.b0, self.c0)
                      - min(self.a0, self.b0, self.c0) < 1e-4)
        self.site_model = site_model
        self.site_mode = site_model is not None
        self.cell_refine = (bool(keep_unmerged) or bool(dynamic)
                            or self.site_mode)
        self.dynamic = bool(dynamic)
        self.md_refine = bool(md_refine)
        self.partials = None
        self.mult = None
        self.lp = None
        self.s2_ref = None
        self.md_cos2 = None
        self.md_fixed = None
        self._inten_norm = 1.0
        self.elements = []
        base = (b_iso if isinstance(b_iso, dict)
                else {e.symbol: (0.0 if b_iso is None else float(b_iso))
                      for site in structure for e in site.species})
        self.b_elem_base = dict(base)
        if self.site_mode:
            (hkl, d0, tth, mult, lp, s2r, f_sp,
             species, occ) = core.reflection_table_sites(
                structure, wavelength=wavelength,
                two_theta_range=two_theta_range, nmax=nmax,
                polariz=polariz)
            self.hkl = np.asarray(hkl, dtype=float)
            self.d0 = np.asarray(d0, dtype=float)
            self.mult = np.asarray(mult, dtype=float)
            self.lp = np.asarray(lp, dtype=float)
            self.s2_ref = np.asarray(s2r, dtype=float)
            self.f_species = np.asarray(f_sp, dtype=float)
            self.species = list(species)
            self.site_occ = np.asarray(occ, dtype=float)
            self.orthorhombic = all(
                abs(float(a) - 90.0) < 1e-3
                for a in structure.lattice.angles)
            if md is not None:
                axis, r_fixed = md
                self.md_fixed = float(r_fixed)
                self.md_cos2 = np.asarray([
                    core.march_dollase_cos2(h, axis,
                                            structure.lattice.matrix)
                    for h in hkl], dtype=float)
            b0 = np.array([float(base.get(e, 0.0)) for e in self.species])
            self._inten_norm = 1.0
            md0 = (1.0 if (md is None or md_refine) else self.md_fixed)
            raw = self.site_intensity(site_model.positions({}), b0,
                                      self.s2_ref, md_r=md0)
            peak = float(raw.max()) if raw.size else 0.0
            self._inten_norm = peak if peak > 0 else 1.0
            self.inten = (raw / self._inten_norm * 100.0
                          if raw.size and peak > 0 else raw)
        elif self.dynamic:
            # 分元素 B / 可精修织构：保留逐反射的分元素复 F，强度每次重算
            hkl, d0, tth, mult, lp, s2r, partials = \
                core.reflection_table_details(
                    structure, wavelength=wavelength,
                    two_theta_range=two_theta_range, nmax=nmax,
                    polariz=polariz)
            self.hkl = np.asarray(hkl, dtype=int)
            self.d0 = np.asarray(d0, dtype=float)
            self.partials = partials
            self.mult = np.asarray(mult, dtype=float)
            self.lp = np.asarray(lp, dtype=float)
            self.s2_ref = np.asarray(s2r, dtype=float)
            self.elements = sorted(partials)
            self.orthorhombic = all(
                abs(float(a) - 90.0) < 1e-3 for a in structure.lattice.angles)
            if md is not None:
                axis, r_fixed = md
                self.md_fixed = float(r_fixed)
                self.md_cos2 = np.asarray([
                    core.march_dollase_cos2(h, axis, structure.lattice.matrix)
                    for h in hkl], dtype=float)
            f = np.zeros(len(tth), dtype=complex)
            for elem, amp in partials.items():
                f += amp * np.exp(-float(base.get(elem, 0.0)) * self.s2_ref)
            inten = self.mult * self.lp * np.abs(f) ** 2
            if md is not None and not self.md_refine:
                c2 = self.md_cos2
                inten *= (r_fixed ** 2 * c2
                          + (1.0 - c2) / r_fixed) ** -1.5
            self._inten_norm = float(inten.max()) if inten.size else 1.0
            self.inten = (inten / self._inten_norm * 100.0
                          if inten.size and self._inten_norm > 0 else inten)
        elif keep_unmerged:
            hkl, d0, tth, inten = core.reflection_table(
                structure, wavelength=wavelength,
                two_theta_range=two_theta_range, nmax=nmax,
                b_iso=b_iso, md=md, polariz=polariz)
            self.hkl = np.asarray(hkl, dtype=int)
            self.d0 = np.asarray(d0, dtype=float)
            self.orthorhombic = all(
                abs(float(a) - 90.0) < 1e-3 for a in structure.lattice.angles)
        else:
            tth, inten, _peaks, _is_hex = core.pattern_from_structure(
                structure, wavelength=wavelength,
                two_theta_range=two_theta_range, nmax=nmax,
                min_intensity=0.0, b_iso=b_iso, md=md, polariz=polariz,
                normalize=False)
            self.hkl = None
            self.d0 = None
            self.orthorhombic = False
        self.tth = np.asarray(tth, dtype=float)
        if not self.dynamic:
            inten = np.asarray(inten, dtype=float)
            # 记住归一化前的最大原始强度：逐反射强度的绝对和 =
            # Σ(I_fit) × _inten_norm / 100，相分数要用它把不同相的
            # "表内归一化"还原到同一把尺子上。
            self._inten_norm = (float(inten.max())
                                if inten.size and inten.max() > 0 else 1.0)
            self.inten = (inten / self._inten_norm * 100.0
                          if inten.size and inten.max() > 0 else inten)
        theta = np.radians(self.tth / 2.0)
        self.s2 = (np.sin(theta) / float(wavelength)) ** 2
        self.pol_base = polarization(self.tth, polariz)
        self.b_iso_base = None if (isinstance(b_iso, dict) or self.dynamic) \
            else b_iso
        # 逐位点路径区分"标量 b_iso = 绝对 B"与"字典/None = 在基准上加 ΔB"
        self.b_iso_absolute = (not isinstance(b_iso, dict)
                               and b_iso is not None)

    def site_intensity(self, coords, b_species, s2, md_r=None,
                       occ_scale=None):
        """逐位点模型：当前坐标/占位/温度因子下的相对强度（归一化）。

        coords     (n_sites, 3) 分数坐标
        b_species  (n_species,) 每个元素的绝对 B（Å²）
        s2         (n_ref,) 当前晶胞下的 sin²θ/λ²
        md_r       March–Dollase R；None = 用表里的固定值
        occ_scale  (n_sites,) 每个位点的占位缩放（相对 CIF 值）
        """
        bw = np.exp(-np.asarray(b_species, dtype=float)[None, :]
                    * np.asarray(s2, dtype=float)[:, None])
        occ = self.site_occ if occ_scale is None else \
            self.site_occ * np.asarray(occ_scale, dtype=float)[:, None]
        amp = (self.f_species * bw) @ occ.T                # (n_ref, n_sites)
        phase = self.hkl @ np.asarray(coords, dtype=float).T
        f = np.sum(amp * np.exp(2j * np.pi * phase), axis=1)
        inten = self.mult * self.lp * np.abs(f) ** 2
        if self.md_cos2 is not None:
            r = self.md_fixed if md_r is None else float(md_r)
            c2 = self.md_cos2
            inten = inten * (r * r * c2 + (1.0 - c2) / r) ** -1.5
        return inten / self._inten_norm


def _measure_observed_fwhm(tth, y, center, span):
    """在 center ± span 内量观测峰的高度半宽（局部基线以上的半高）。"""
    m = (tth >= center - span) & (tth <= center + span)
    if int(m.sum()) < 5:
        return None
    xs, ys = tth[m], y[m]
    i = int(np.argmax(ys))
    base = float(np.percentile(ys, 10))
    height = float(ys[i]) - base
    if height <= 0:
        return None
    half = base + 0.5 * height
    left = right = None
    for j in range(i - 1, 0, -1):
        if ys[j] <= half <= ys[j + 1]:
            left = float(np.interp(half, [ys[j], ys[j + 1]],
                                   [xs[j], xs[j + 1]]))
            break
    for j in range(i + 1, len(ys)):
        if ys[j] <= half <= ys[j - 1]:
            right = float(np.interp(half, [ys[j], ys[j - 1]],
                                    [xs[j], xs[j - 1]]))
            break
    if left is None or right is None or not (0.0 < right - left < 2.0 * span):
        return None
    return right - left


def _estimate_initial_zero(tth, y, table, search_deg=0.5, max_peaks=20):
    """用多条强峰的中位平移估 2θ 零位。

    只拿最强一根峰容易被邻近峰/峰尾带偏（密集谱实测偏 -0.19°，
    足以让后续整数峰位/峰宽优化掉进局部极小）。取前若干条反射的
    局部最大平移，中位数对个别重叠峰更稳。
    """
    shifts = []
    for idx in np.argsort(table.inten)[::-1][:max_peaks]:
        c0 = float(table.tth[idx])
        m = (tth > c0 - search_deg) & (tth < c0 + search_deg)
        if not m.any():
            continue
        shifts.append(float(tth[m][int(np.argmax(y[m]))] - c0))
    if not shifts:
        return 0.0
    return float(np.median(shifts))


def _estimate_initial_profile(tth, y, table):
    """从观测谱自动估 (zero, U, V, W) 初值。

    做法：取峰表里最强的若干条**孤立**反射，量观测 FWHM，然后按
    GSAS 的 Gaussian 方差形式 FWHM² = U·tan²θ+V·tanθ+W（centideg²）
    做一次加权线性最小二乘。这是给非线性优化一个物理上靠谱的起点；
    洛伦兹项（X/Y）仍从 0 起，后面单独一阶段放开。
    """
    zero = _estimate_initial_zero(tth, y, table)
    rows = []
    for idx in np.argsort(table.inten)[::-1][:20]:
        c = table.tth[idx] + zero
        if len(table.tth) > 1:
            dist = np.abs(table.tth - table.tth[idx])
            dist[idx] = np.inf
            span = min(0.5, max(0.05, 0.45 * float(np.min(dist))))
        else:
            span = 0.5
        fw = _measure_observed_fwhm(tth, y, c, span)
        if fw is not None:
            rows.append((float(table.tth[idx]), fw, float(table.inten[idx])))
    if len(rows) >= 3:
        t = np.tan(np.radians(np.array([r[0] for r in rows]) / 2.0))
        f2 = (np.array([r[1] for r in rows]) * 100.0) ** 2
        wt = np.sqrt(np.array([r[2] for r in rows], dtype=float))
        A = np.column_stack([t * t, t, np.ones_like(t)])
        coef, *_ = np.linalg.lstsq(A * wt[:, None], f2 * wt, rcond=None)
        u, v, w = (float(x) for x in coef)
        if not np.isfinite([u, v, w]).all() or w <= 0.0:
            u, v = 0.0, 0.0
            w = max(0.01, float(np.median(f2)) * 0.7)
        return zero, max(u, 0.0), v, w
    return zero, 0.0, 0.0, _estimate_initial_w(tth, y)


def _estimate_w_from_peaks(tth, y, table, zero=0.0):
    """只用峰表里最容易分辨的若干峰估常数 W（centideg²）。

    与 `_estimate_initial_profile` 的 U/V/W 联合外推不同：这里不让
    U/V 吸收低角趋势，直接取各峰 FWHM² 的中位数。只放开 W 时用它，
    避免密集峰下初值被外推到很宽的峰。
    """
    try:
        tth = np.asarray(tth, dtype=float)
        y = np.asarray(y, dtype=float)
    except (TypeError, ValueError):
        return 1.0
    rows = []
    for idx in np.argsort(table.inten)[::-1][:20]:
        c = table.tth[idx] + float(zero)
        if len(table.tth) > 1:
            dist = np.abs(table.tth - table.tth[idx])
            dist[idx] = np.inf
            span = min(0.5, max(0.05, 0.45 * float(np.min(dist))))
        else:
            span = 0.5
        fw = _measure_observed_fwhm(tth, y, c, span)
        if fw is not None:
            rows.append(float(fw))
    if rows:
        vals = [(fw * 100.0 / 2.3548200450309493) ** 2 for fw in rows]
        return max(0.01, float(np.median(vals)))
    return _estimate_initial_w(tth, y)


def _estimate_initial_w(tth, y):
    """从最强峰的高度半宽估一个 W（centideg²）初值；失败给 1.0。"""
    y = np.asarray(y, dtype=float)
    tth = np.asarray(tth, dtype=float)
    if len(y) < 5:
        return 1.0
    i = int(np.argmax(y))
    span = min(0.5, max(0.05, 0.05 * float(tth[-1] - tth[0])))
    fw = _measure_observed_fwhm(tth, y, float(tth[i]), span)
    if fw is None:
        return 1.0
    return max(0.01, (fw * 100.0 / 2.3548200450309493) ** 2)


class _Model:
    """在固定峰表上，把 (峰形参数 → 曲线) 包成最小二乘可调用的对象。"""

    def __init__(self, table, tth, y_target, weights, wavelength, fixed,
                 background_basis, refine_intensities=False,
                 intensity_poly=0, extra_models=None,
                 background_smooth=0.0):
        self.table = table
        self.tth = np.asarray(tth, dtype=float)
        self._tth_list = self.tth.tolist()   # _window 用 bisect（标量查询快）
        self.y = np.asarray(y_target, dtype=float)
        self.sqrt_w = np.sqrt(np.asarray(weights, dtype=float))
        self.wavelength = float(wavelength)
        self.fixed = dict(fixed)
        self.free_names = []
        self.background_basis = background_basis
        self.refine_intensities = bool(refine_intensities)
        self.intensity_poly = int(intensity_poly)
        self.extra_models = list(extra_models or [])
        self.extra_scales = []
        self.extra_peak_amps = {}
        # 背景曲率罚项：0 = 关；越大背景越"硬"（见 _penalty_rows）。
        self.background_smooth = float(background_smooth)
        # GUI 的“停止精修”：threading.Event；残差入口检查，置位后立刻抛
        # FitCancelled，终止 least_squares（不改变无取消时的数值路径）。
        self.cancel_event = None

    def _extra_columns(self, p):
        """额外相（如 Al 基片）的线性列块；仪器参数跟随主相。

        普通相 = 整条峰形一列（自由 scale）；Le Bail 相 = 每条
        非零反射一列（自由强度，非负），用于织构模型不可靠的基底。
        返回 (blocks, layout)，layout 项为 (label, kind, mask, ref)。
        """
        blocks = []
        layout = []
        for label, em in self.extra_models:
            em.fixed.update({k: p[k] for k in
                             ("zero", "sample_displacement", "u", "v", "w",
                              "x", "y", "z", "polariz", "size_mix",
                              "strain_mix") if k in p})
            # 额外相晶胞精修：label:<晶胞参数> 在全局 free 里，写回
            # em.fixed 后 em._parts 才会用新晶胞重算峰位。绑定由
            # em._cell() 按晶系处理（立方只认 a，六方 b=a/γ=120 等）。
            for key in ("a", "b", "c", "alpha", "beta", "gamma",
                        "b_iso", "size_um", "mustrain"):
                name = f"{label}:{key}"
                if name in p:
                    em.fixed[key] = float(p[name])
            if getattr(em, "lebail", False):
                mask = getattr(em, "lebail_mask", None)
                cols = em.peak_columns(em.fixed)
                if mask is not None:
                    cols = cols[:, mask]
                ref = None
                if mask is not None and np.any(mask):
                    inten = np.asarray(em.table.inten, dtype=float)[mask]
                    if inten.size:
                        ref = int(np.argmax(inten))
                blocks.append(cols)
                layout.append((label, "peaks", mask, ref))
            else:
                blocks.append(em.peak_curve(em.fixed)[:, None])
                layout.append((label, "scale", None, None))
        return blocks, layout

    def _split_extra(self, coef, start, layout):
        """从线性系数里拆出额外相：代表 scale + 逐反射强度。"""
        scales = []
        peak_amps = {}
        j = start
        for label, kind, mask, ref in layout:
            if kind == "scale":
                scales.append(float(coef[j]))
                j += 1
            else:
                n = int(np.count_nonzero(mask)) if mask is not None else 0
                amps = np.asarray(coef[j:j + n], dtype=float)
                peak_amps[label] = amps
                # 代表 scale：最强反射的振幅（报告/脚本仍按单值读）；
                # 用中位数会被大量零强度的弱反射拉成 0。
                if ref is not None and ref < n:
                    scales.append(float(amps[ref]))
                else:
                    scales.append(float(np.median(amps)) if n else 0.0)
                j += n
        return scales, peak_amps

    @staticmethod
    def _extra_names(layout):
        """额外相线性列的名字，与 _extra_columns 的列顺序一一对应。"""
        names = []
        for label, kind, mask, _ref in layout:
            if kind == "scale":
                names.append(f"{label}:scale")
            else:
                n = int(np.count_nonzero(mask)) if mask is not None else 0
                names.extend(f"{label}:i{j}" for j in range(n))
        return names

    def _bg_names(self):
        n_bg = 0 if self.background_basis is None \
            else int(self.background_basis.shape[1])
        return [f"bg{i}" for i in range(n_bg)]

    def _penalty_rows(self, ncol):
        """背景曲率罚项（二阶差分）；背景列必须在最后。"""
        n_bg = (0 if self.background_basis is None
                else self.background_basis.shape[1])
        if self.background_smooth <= 0.0 or n_bg < 3 or ncol < n_bg:
            return None
        n_data = ncol - n_bg
        D2 = np.zeros((n_bg - 2, n_bg))
        for i in range(n_bg - 2):
            D2[i, i] = 1.0
            D2[i, i + 1] = -2.0
            D2[i, i + 2] = 1.0
        P = np.zeros((n_bg - 2, ncol))
        P[:, n_data:] = math.sqrt(self.background_smooth) * D2
        return P

    def _lstsq(self, A):
        """加权最小二乘 + 背景曲率罚项。"""
        Aw = A * self.sqrt_w[:, None]
        rhs = self.y * self.sqrt_w
        P = self._penalty_rows(A.shape[1])
        if P is not None:
            Aw = np.vstack([Aw, P])
            rhs = np.concatenate([rhs, np.zeros(P.shape[0])])
        coef, *_ = np.linalg.lstsq(Aw, rhs, rcond=None)
        return coef

    def _lsq_linear(self, A, lb, ub):
        """有界加权最小二乘 + 背景曲率罚项。"""
        Aw = A * self.sqrt_w[:, None]
        rhs = self.y * self.sqrt_w
        P = self._penalty_rows(A.shape[1])
        if P is not None:
            Aw = np.vstack([Aw, P])
            rhs = np.concatenate([rhs, np.zeros(P.shape[0])])
        return lsq_linear(Aw, rhs, bounds=(lb, ub))

    def linear_covariance(self, reduced_chi2):
        """最终线性块的协方差 = pinv(AᵀWA)·约化卡方（含背景罚项行）。

        只在线性参数处于内部（非边界）时严格成立；Al 逐反射若顶到 0，
        对应 esd 只是近似。非线性参数（晶胞/峰形）的协方差不在内。
        """
        A = getattr(self, "_linear_A", None)
        if A is None or A.shape[1] == 0:
            return None
        Aw = A * self.sqrt_w[:, None]
        P = self._penalty_rows(A.shape[1])
        if P is not None:
            Aw = np.vstack([Aw, P])
        cov = np.linalg.pinv(Aw.T @ Aw, rcond=1e-12)
        return cov * max(float(reduced_chi2), 1e-30)

    def params(self, vec):
        p = dict(self.fixed)
        p.update(dict(zip(self.free_names, vec)))
        return p

    def _cell(self, p):
        """当前参数 → 完整晶胞 (a,b,c,α,β,γ)，按晶系施加绑定。

        自由参数只到该晶系允许的那几个；其余参数在 fixed/init 里带着
        CIF 初值。立方只认 a，四方/六方 b=a，菱方 b=c=a、β=γ=α，
        正交角度固定 90°；单斜/三斜用当前角度值。
        """
        table = self.table
        a = float(p.get("a", table.a0))
        b = float(p.get("b", table.b0))
        c = float(p.get("c", table.c0))
        al = float(p.get("alpha", table.alpha0))
        be = float(p.get("beta", table.beta0))
        ga = float(p.get("gamma", table.gamma0))
        system = table.cell_system
        if system == "cubic":
            b = c = a
            al = be = ga = 90.0
        elif system == "tetragonal":
            b = a
            al = be = ga = 90.0
        elif system == "hexagonal":
            b = a
            al = be = 90.0
            ga = 120.0
        elif system == "rhombohedral":
            b = c = a
            be = ga = al
        elif system == "orthorhombic":
            al = be = ga = 90.0
        return (a, b, c, al, be, ga)

    def _parts(self, p):
        """当前非线性参数下，每条峰的 (位置, 相对强度, FWHM, η)。"""
        zero = float(p["zero"])
        if self.table.hkl is not None:
            # 逐反射 hkl + 当前晶胞 → 任意晶系的 d 值（含非 90° 角）。
            d = d_spacing(self.table.hkl, self._cell(p))
            sin_t = np.clip(0.5 * self.wavelength / d, 0.0, 1.0)
            centers = 2.0 * np.degrees(np.arcsin(sin_t)) + zero
        else:                       # 合并峰表：位置固定（没有 hkl 可重算）
            centers = self.table.tth + zero
        disp = float(p.get("sample_displacement", 0.0))
        if disp:
            centers = centers + disp * np.cos(np.radians(centers / 2.0))
        sig, gam = reflection_sig_gam(
            centers, self.wavelength,
            u=p["u"], v=p["v"], w=p["w"], x=p["x"], y=p["y"], z=p["z"],
            size_um=p["size_um"], mustrain=p["mustrain"],
            size_mix=p["size_mix"], strain_mix=p["strain_mix"])
        fwhm, eta = sig_gam_to_fwhm_eta(sig, gam)
        if self.table.site_mode:
            # 逐位点：当前坐标 → 相位；B 仍按元素给
            s2 = (np.sin(np.radians(centers / 2.0)) / self.wavelength) ** 2
            b_sp = []
            for elem in self.table.species:
                if f"b_{elem}" in p:
                    b_e = float(p[f"b_{elem}"])
                elif self.table.b_iso_absolute:
                    b_e = float(p.get("b_iso", 0.0))
                else:
                    b_e = (float(self.table.b_elem_base.get(elem, 0.0))
                           + float(p.get("b_iso", 0.0)))
                b_sp.append(b_e)
            coords = self.table.site_model.positions(p)
            occ_scale = self.table.site_model.occupancy_scale(p)
            inten = self.table.site_intensity(
                coords, np.asarray(b_sp, dtype=float), s2,
                md_r=(float(p["md_r"]) if "md_r" in p
                      else self.table.md_fixed),
                occ_scale=occ_scale)
        elif self.table.dynamic:
            # 分元素 B + 可精修织构：逐反射重算 |Σ_e A_e e^(−B_e s²)|²
            s2 = (np.sin(np.radians(centers / 2.0)) / self.wavelength) ** 2
            f = np.zeros(len(centers), dtype=complex)
            for elem, amp in self.table.partials.items():
                b_e = float(p.get(f"b_{elem}",
                                  self.table.b_elem_base.get(elem, 0.0)))
                f += amp * np.exp(-b_e * s2)
            inten = self.table.mult * self.table.lp * np.abs(f) ** 2
            if self.table.md_cos2 is not None:
                r_md = float(p.get("md_r", self.table.md_fixed))
                c2 = self.table.md_cos2
                inten = inten * (r_md * r_md * c2
                                 + (1.0 - c2) / r_md) ** -1.5
            inten = inten / self.table._inten_norm
        else:
            inten = self.table.inten.copy()
            # 温度因子：全局 B 对 |F|² 整体乘 exp(−2ΔB·s²)
            b = float(p["b_iso"])
            if self.table.b_iso_base is not None:
                inten *= np.exp(-2.0 * (b - float(self.table.b_iso_base))
                                * self.table.s2)
        # 偏振度：只改偏振项，Lorentz 项不动
        pol = polarization(centers, float(p["polariz"]))
        inten *= pol / self.table.pol_base
        return centers, inten, fwhm, eta

    def _window(self, tt, fw):
        # GSAS-II 的峰范围：低角侧 50 FWHM、高角侧 75 FWHM（2θ>90° 对调）
        if tt > 90.0:
            half_lo, half_hi = _PEAK_WINDOW_HI, _PEAK_WINDOW_LO
        else:
            half_lo, half_hi = _PEAK_WINDOW_LO, _PEAK_WINDOW_HI
        half_lo *= fw
        half_hi *= fw
        tth = self._tth_list
        return (bisect.bisect_left(tth, tt - half_lo),
                bisect.bisect_left(tth, tt + half_hi))

    def peak_curve(self, p):
        """面积守恒的峰形曲线（不含 scale 与背景）。"""
        y = np.zeros_like(self.tth)
        centers, inten, fwhm, eta = self._parts(p)
        # 转成 Python 标量再循环：numpy 标量的每次运算都要走 dispatcher，
        # 这里是每帧几十万次的循环（2026-11-17 原地提速）。
        for tt, ii, fw, et in zip(centers.tolist(), inten.tolist(),
                                  fwhm.tolist(), eta.tolist()):
            if fw <= 0 or ii == 0:
                continue
            lo, hi = self._window(tt, fw)
            if hi <= lo:
                continue
            z = (self.tth[lo:hi] - tt) / fw
            shape = et / (1.0 + 4.0 * z * z) \
                + (1.0 - et) * np.exp(-_PV_K * z * z)
            area = fw * (et * _PV_HALF_PI + (1.0 - et) * _PV_AREA_G)
            y[lo:hi] += (ii / area) * shape
        return y

    def peak_columns(self, p):
        """每条峰单独一列（面积归一），供 Le Bail 式逐峰强度拟合。"""
        centers, inten, fwhm, eta = self._parts(p)
        cols = []
        for tt, ii, fw, et in zip(centers.tolist(), inten.tolist(),
                                  fwhm.tolist(), eta.tolist()):
            col = np.zeros_like(self.tth)
            if fw > 0 and ii != 0:
                lo, hi = self._window(tt, fw)
                if hi > lo:
                    z = (self.tth[lo:hi] - tt) / fw
                    shape = et / (1.0 + 4.0 * z * z) \
                        + (1.0 - et) * np.exp(-_PV_K * z * z)
                    area = fw * (et * _PV_HALF_PI
                                 + (1.0 - et) * _PV_AREA_G)
                    col[lo:hi] = (ii / area) * shape
            cols.append(col)
        return np.column_stack(cols) if cols else np.empty((len(self.tth), 0))

    def intensity_columns(self, p):
        """结构模式的光滑强度修正列：1 + a1·z + a2·z²（z 归一化 2θ）。

        物理上像吸收/消光/偏振的平滑响应；它只改**强度**，不改峰宽。
        构造为额外线性列，拟合器一次解出 a1、a2——不增加非线性参数。
        """
        centers, inten, fwhm, eta = self._parts(p)
        degree = self.intensity_poly
        span = max(0.5 * float(centers.max() - centers.min()), 1e-9) \
            if len(centers) else 1.0
        z = (centers - float(centers.mean())) / span if len(centers) else \
            np.zeros_like(centers)
        cols = [np.zeros_like(self.tth) for _ in range(degree + 1)]
        for tt, ii, fw, et, zz in zip(centers, inten, fwhm, eta, z):
            if fw <= 0 or ii == 0:
                continue
            lo, hi = self._window(tt, fw)
            if hi <= lo:
                continue
            pv = pv_area_normalized(self.tth[lo:hi], tt, fw, et)
            for d in range(degree + 1):
                cols[d][lo:hi] += ii * (zz ** d) * pv
        return np.column_stack(cols)

    def solve_linear(self, p, store_linear=False):
        """解线性参数：结构模式 = scale + 背景；Le Bail = 每峰强度 + 背景。

        store_linear=True 时把最终设计矩阵与列名存到 `_linear_A/_linear_names`
        （只给 `fit_pattern` 末尾算一次协方差用；优化过程中不存）。
        """
        _check_cancel(getattr(self, "cancel_event", None))
        bg_basis = self.background_basis
        extra_blocks, extra_layout = self._extra_columns(p)
        extra_cols = (np.column_stack(extra_blocks) if extra_blocks
                      else np.empty((len(self.y), 0)))
        n_extra = extra_cols.shape[1]

        if self.refine_intensities:
            M = self.peak_columns(p)
            n_peaks = M.shape[1]
            cols_all = (np.column_stack([M, extra_cols])
                        if n_extra else M)
            n_all = n_peaks + n_extra
            # 主相逐峰强度 + 额外相强度都必须非负：无约束 lstsq 后
            # 把负列剔掉重解（active-set）；比 lsq_linear 快且稳。
            active = np.ones(n_all, dtype=bool)
            coef = np.zeros(0)
            a_active = np.zeros(0)
            for _ in range(6):
                cols = [cols_all[:, active]]
                if bg_basis is not None:
                    cols.append(bg_basis)
                A = np.column_stack(cols) if cols[0].shape[1] or len(cols) > 1 \
                    else np.empty((len(self.y), 0))
                coef = self._lstsq(A)
                n_act = int(active.sum())
                a_active = np.asarray(coef[:n_act], dtype=float)
                if not active.any() or np.all(a_active >= 0.0):
                    break
                new_active = active.copy()
                new_active[active] = a_active >= 0.0
                if not new_active.any():
                    active = new_active
                    a_active = np.zeros(0)
                    if bg_basis is not None:
                        coef = self._lstsq(bg_basis)
                    else:
                        coef = np.zeros(0)
                    break
                active = new_active
            n_act = int(active.sum())
            # 最终 active 与循环里的 coef 可能不同步（第 6 轮刚剔列），
            # 按最终 active 重解一次，保证系数与列一一对应。
            cols = [cols_all[:, active]]
            if bg_basis is not None:
                cols.append(bg_basis)
            A = (np.column_stack(cols)
                 if (n_act or bg_basis is not None)
                 else np.empty((len(self.y), 0)))
            coef = self._lstsq(A)
            a_active = np.asarray(coef[:n_act], dtype=float)
            coef_all = np.zeros(n_all, dtype=float)
            if n_act:
                coef_all[active] = a_active
            amps = coef_all[:n_peaks]
            self.extra_scales, self.extra_peak_amps = self._split_extra(
                coef_all, n_peaks, extra_layout)
            if bg_basis is None:
                bg = np.zeros_like(self.y)
                coeffs = np.array([])
            else:
                bcoef = np.asarray(coef[n_act:], dtype=float)
                bg = bg_basis @ bcoef
                coeffs = bcoef
            if store_linear:
                all_names = ([f"peak{i}" for i in range(n_peaks)]
                             + self._extra_names(extra_layout))
                self._linear_A = A
                self._linear_names = ([all_names[i]
                                       for i in np.flatnonzero(active)]
                                      + self._bg_names())
            return A @ coef, 1.0, bg, coeffs, amps, None

        if self.intensity_poly:
            M = self.intensity_columns(p)
            n_main = M.shape[1]
            cols = [M]
            if n_extra:
                cols.append(extra_cols)
            if bg_basis is not None:
                cols.append(bg_basis)
            A = np.column_stack(cols)
            ncol = A.shape[1]
            lb = np.full(ncol, -np.inf)
            ub = np.full(ncol, np.inf)
            lb[0] = 0.0                       # 主相 scale 非负
            lb[n_main:n_main + n_extra] = 0.0  # 额外相列非负
            coef = self._lsq_linear(A, lb, ub).x
            scale = float(coef[0])
            a = (np.asarray(coef[1:n_main], dtype=float) / scale
                 if scale > 0 else np.zeros(self.intensity_poly))
            self.extra_scales, self.extra_peak_amps = self._split_extra(
                coef, n_main, extra_layout)
            if bg_basis is None:
                bg = np.zeros_like(self.y)
                coeffs = np.array([])
            else:
                bg = bg_basis @ coef[n_main + n_extra:]
                coeffs = np.asarray(coef[n_main + n_extra:], dtype=float)
            if store_linear:
                self._linear_A = A
                self._linear_names = (
                    ["scale"]
                    + [f"intensity_a{i}" for i in range(1, n_main)]
                    + self._extra_names(extra_layout) + self._bg_names())
            return A @ coef, scale, bg, coeffs, None, a

        y_model = self.peak_curve(p)
        cols = [y_model]
        if n_extra:
            cols.append(extra_cols)
        if bg_basis is not None:
            cols.append(bg_basis)
        A = np.column_stack(cols)
        ncol = A.shape[1]
        lb = np.full(ncol, -np.inf)
        ub = np.full(ncol, np.inf)
        lb[0] = 0.0                            # 主相 scale 非负
        lb[1:1 + n_extra] = 0.0                # 额外相列非负
        coef = self._lsq_linear(A, lb, ub).x
        scale = float(coef[0])
        self.extra_scales, self.extra_peak_amps = self._split_extra(
            coef, 1, extra_layout)
        if bg_basis is None:
            bg = np.zeros_like(self.y)
            coeffs = np.array([])
        else:
            bg = bg_basis @ coef[1 + n_extra:]
            coeffs = np.asarray(coef[1 + n_extra:], dtype=float)
        if store_linear:
            self._linear_A = A
            self._linear_names = (["scale"] + self._extra_names(extra_layout)
                                  + self._bg_names())
        return A @ coef, scale, bg, coeffs, None, None

    def residual(self, vec):
        _check_cancel(getattr(self, "cancel_event", None))
        y_calc, *_ = self.solve_linear(self.params(vec))
        return self.sqrt_w * (y_calc - self.y)


def _numerical_stderr(model, vec, free_names, reduced_chi2):
    """最终参数点的近似 esd：数值雅可比 → (JᵀJ)⁻¹ · 约化卡方。"""
    vec = np.asarray(vec, dtype=float)
    if len(vec) == 0:
        return {}
    base = model.residual(vec)
    cols = []
    for i in range(len(vec)):
        step = max(1e-7, abs(vec[i]) * 1e-6)
        vp = vec.copy()
        vp[i] += step
        cols.append((model.residual(vp) - base) / step)
    jac = np.column_stack(cols)
    try:
        cov = np.linalg.pinv(jac.T @ jac) * max(reduced_chi2, 1e-30)
        errs = np.sqrt(np.maximum(np.diag(cov), 0.0))
    except np.linalg.LinAlgError:       # pragma: no cover - 数值兜底
        errs = np.full(len(vec), np.nan)
    return {n: float(e) for n, e in zip(free_names, errs)}


def _piecewise_linear_basis(tth, spacing):
    """分段线性（帽函数）背景基：节点每隔 spacing 度，局部支撑。

    与全局 Chebyshev 不同，某个节点只影响左右各一个间隔；窄峰（~0.02°）
    不可能被 0.25–0.5° 的节点吃掉，所以适合"自动基线 + 局部修正"。
    """
    lo, hi = float(tth.min()), float(tth.max())
    knots = np.arange(lo, hi + spacing / 2.0, spacing)
    if knots[-1] < hi:
        knots = np.append(knots, hi)
    if len(knots) < 2:                  # pragma: no cover - 极短数据兜底
        knots = np.array([lo, hi + 1e-12])
    idx = np.clip(np.searchsorted(knots, tth) - 1, 0, len(knots) - 2)
    x0, x1 = knots[idx], knots[idx + 1]
    t = (tth - x0) / (x1 - x0)
    basis = np.zeros((len(tth), len(knots)))
    rows = np.arange(len(tth))
    basis[rows, idx] = 1.0 - t
    basis[rows, idx + 1] = t
    return basis, knots


def _phase_quantities(structure, table, scale, amps, p_final,
                      extra_models, params, model):
    """把各相换算成作用在原始 m|F|²LP 上的 scale（定量相分数用）。"""
    def _cell_from(mapping, fallback):
        return tuple(float(mapping.get(k, getattr(fallback.lattice, k)))
                     for k in ("a", "b", "c"))

    quantities = []
    norm_main = float(table._inten_norm) or 1.0
    if amps is not None and np.size(table.inten):
        # Le Bail 主相：模型总强度 / 原始表总强度 = 加权平均振幅×100/norm
        s_main = (float(np.sum(np.asarray(amps, dtype=float)
                               * np.asarray(table.inten, dtype=float)))
                  * 100.0 / (norm_main * float(np.sum(table.inten))))
        source = "le_bail"
    else:
        s_main = float(scale) * 100.0 / norm_main
        source = "structure"
    quantities.append(PhaseQuantity(
        label="main", structure=structure, scale=s_main,
        cell=_cell_from(p_final, structure), source=source))
    for label, em in extra_models:
        norm = float(em.table._inten_norm) or 1.0
        st = getattr(em.table, "structure", None)
        cell = tuple(float(em.fixed.get(k, getattr(st.lattice, k)))
                     for k in ("a", "b", "c"))
        if getattr(em, "lebail", False):
            mask = np.asarray(em.lebail_mask, dtype=bool) \
                if getattr(em, "lebail_mask", None) is not None \
                else np.ones(np.size(em.table.inten), dtype=bool)
            i_tab = np.asarray(em.table.inten, dtype=float)[mask]
            amps_x = np.asarray(model.extra_peak_amps.get(label, []),
                                dtype=float)
            s_x = (float(np.sum(amps_x * i_tab)) * 100.0
                   / (norm * float(np.sum(i_tab)))
                   if i_tab.size and amps_x.size == i_tab.size
                   else float("nan"))
            src = "le_bail"
        else:
            s_x = (float(params.get(f"{label}:scale", float("nan")))
                   * 100.0 / norm)
            src = "structure"
        quantities.append(PhaseQuantity(
            label=str(label), structure=st, scale=s_x,
            cell=cell, source=src))
    return quantities


def fit_pattern(structure, tth, intensity, *, wavelength=1.5406,
                polariz=0.5, b_iso=None, md=None,
                two_theta_range=None, nmax=10,
                background=4, background_poly=0, background_knots=0.0,
                background_smooth=0.0,
                weights="poisson", refine_intensities=False,
                intensity_poly=0, cell_refine=None, extra_phases=None,
                free=("zero", "u", "v", "w"),
                stages=None, initial=None, bounds=None,
                size_mix=1.0, strain_mix=1.0,
                phase_label=None, max_nfev=2000, site_symprec=1e-3,
                xtol=1e-12, ftol=1e-12, gtol=1e-12,
                cancel_event=None, progress_callback=None):
    """用 GSAS-II 口径的全谱模型拟合一条 1D 谱。

    参数：
        structure          pymatgen Structure（CIF 读入）
        tth, intensity     观测网格与计数（长度相同；网格不要求等距）
        wavelength         波长 Å
        polariz           光束偏振度；0.5 = 非偏振
        b_iso              初始/固定温度因子：float、{元素: B} 或 None。
                           若 free 含 b_iso：标量 = 绝对 B；字典 = 在 CIF
                           各元素 B 上叠加的**全局 ΔB**。若 free 里出现
                           b_<元素>（如 b_Fe、b_O），改为**分元素 B 精修**
                           （绝对 B，不能与 b_iso 同时精修）。
        two_theta_range    峰表范围；None = 由观测网格首尾决定
        background         背景：int = Chebyshev 阶数；None = 无；
                           数组 = 固定背景曲线（如自动基线）
        background_poly    仅当 background 是数组时：在固定背景上再叠加
                           一个 n 阶 Chebyshev **修正**（n=0 只修常数偏移）。
        background_knots   分段线性背景修正的节点间距（度，建议 0.25–0.5）。
                           与 background_poly 互斥；局部支撑，不会吃掉窄峰。
        background_smooth  背景曲率罚项强度（0 = 关）。>0 时在加权最小
                           二乘里加 λ·Σ(二阶差分)²，让背景不能为了迁就
                           峰模型误差而局部塌陷（如 LMFP 7.5° 的 Al (331)）；
                           代价是背景的局部自由度变小。
        weights            "poisson"（默认）、"uniform" 或与数据同长的数组
        refine_intensities True = Le Bail 式：每条峰的积分强度单独作为
                           线性参数解出（不再受结构因子/B/LP 约束）。
                           用来区分"峰形/背景没拟合好"还是"强度模型没拟合好"；
                           b_iso/polariz 此时简并，不能放进 free。
        intensity_poly     结构模式的光滑强度修正阶数（0/1/2）：
                           强度乘 1 + a1·z + a2·z²（z = 归一化 2θ）。
                           吸收/消光/偏振这类平滑响应用它，比逐峰自由强度
                           更有物理约束；系数与 scale 一起线性解出。
        cell_refine        True = 用逐反射 hkl/d 重建峰位，晶胞参数即使不在
                           free 里也按 initial 固定在该晶胞；None（默认）
                           = 仅当 free 含 a/b/c/α/β/γ 时启用。七个晶系都
                           支持，参数按晶系绑定（立方 a；四方/六方 a,c；
                           菱方 a,α；正交 a,b,c；单斜 a,b,c + 非 90° 角；
                           三斜六参数）。
        phase_label        主相标签（布拉格刻度行/报告用）；None = 取
                           pymatgen 的 reduced_formula（如 LaB6）。固溶体
                           的 reduced_formula 会被约简（Li2MnFe(PO4)2），
                           需要显示原始配方时显式传字符串。
        extra_phases       额外相列表（如 Al 基片）：每项 dict 支持
                           structure（必填）、label、a/b/c、alpha/beta/
                           gamma、size_um、mustrain、b_iso、md、
                           refine_intensities、refine_cell。默认只有
                           scale 是自由线性参数；refine_intensities=True
                           时该相改成 Le Bail 逐反射强度（织构模型不可靠
                           的基底用这个，峰强交给数据）。refine_cell 时
                           按该相晶系放开 a/b/c/α/β/γ（与主相同一套约束）。
                           仪器峰形始终跟随主相。
        free               要精修的参数名（zero/U/V/W/X/Y/Z/size_um/
                           mustrain/b_iso/polariz；正交晶胞可加 a/b/c；
                           分元素 B 用 b_<元素>；织构强度用 md_r，需同时
                           给 md=(轴, R) 作初始/边界参考；**原子坐标**用
                           coord_<位点标签>（如 coord_Fe5），按空间群把
                           等效位点绑成一组、只精修 Wyckoff 允许的方向；
                           占位率用 occ_<位点>（如 occ_Fe5，精修**总占位**，
                           混合位点的物种比例不动）；scale 与背景总是线性
                           解出。晶胞参数按晶系放开：a/b/c 以及
                           alpha/beta/gamma（单斜只接受非 90° 的那个角）。
        stages             分阶段精修，默认 DEFAULT_STAGES 按 free 过滤
                           （坐标参数会在最后的联合收口前自动加一阶段；
                           显式给 stages 时需自己把坐标参数写进去）
        initial            初值覆盖（同名参数）
        bounds             边界覆盖（同名参数）
        size_mix/strain_mix 尺寸/应变的 LG 混合，GSAS 默认 1（Lorentzian）
        site_symprec      空间群判定的容差（Å，默认 1e-3）；只影响 coord_*
        xtol/ftol/gtol    `least_squares` 收敛容差；默认 1e-12（开发期
                          精度）。原位批量传 1e-6：帧间变化远大于这个
                          量级，能少跑多次 Jacobian，结果与严格解一致。
        cancel_event      可选的取消事件；在阶段/残差入口检查。
        progress_callback 可选回调 `fn(done_runs, total_runs, names)`，
                          在每次“阶段 × 起跑点”开始/结束时调用，用于
                          诚实的分阶段进度；不得在回调里碰 Qt 控件。

    返回 `FitResult`。拟合在**观测点**上逐点比较，不做插值。
    """
    tth = np.asarray(tth, dtype=float)
    y_raw = np.asarray(intensity, dtype=float)
    if tth.shape != y_raw.shape:
        raise ValueError("tth 与 intensity 长度不一致")
    order = np.argsort(tth)
    tth, y_raw = tth[order], y_raw[order]
    # 固定背景 / 权重数组跟着数据一起排序，后面才能按同一掩膜裁剪。
    if background is not None and not isinstance(
            background, (int, np.integer)):
        bg_in = np.asarray(background, dtype=float)
        background = bg_in[order] if bg_in.shape == order.shape else background
    if not isinstance(weights, str):
        w_in = np.asarray(weights, dtype=float)
        weights = w_in[order] if w_in.shape == order.shape else weights
    # 非有限点（处理页裁剪区间留下的 NaN、坏像素）不参与拟合：它们会让
    # 权重和残差变成 NaN，`least_squares` 的 SVD 直接失败——用户
    # 2026-11-16 在"处理后的数据"上看到的 "SVD did not converge" 就是
    # 这条路（裁掉 2.8–3.1° 后 129 个 NaN 点进了权重 `1/max(y,1)`）。
    # 显式 two_theta_range 保持调用方给的范围，自动范围用剩下的有效点。
    good = np.isfinite(tth) & np.isfinite(y_raw)
    if not good.all():
        if isinstance(background, np.ndarray) \
                and background.shape == good.shape:
            background = background[good]
        if not isinstance(weights, str) \
                and getattr(weights, "shape", None) == good.shape:
            weights = weights[good]
        tth, y_raw = tth[good], y_raw[good]
        if tth.size < 10:
            raise ValueError("去掉 NaN/Inf 后有效点太少，无法精修")
    if two_theta_range is None:
        two_theta_range = (float(tth[0]), float(tth[-1]))

    free = tuple(free)
    # ── 原子坐标/占位：coord_<位点>、occ_<位点> 按空间群展开 ─────
    coord_aliases = [n for n in free if n.startswith("coord_")]
    occ_aliases = [n for n in free if n.startswith("occ_")]
    site_model = None
    site_params = []
    occ_params = []
    if coord_aliases or occ_aliases:
        if len(set(coord_aliases)) != len(coord_aliases):
            raise ValueError(f"坐标参数重复：{coord_aliases}")
        if len(set(occ_aliases)) != len(occ_aliases):
            raise ValueError(f"占位参数重复：{occ_aliases}")
        site_model = SiteModel(structure, symprec=site_symprec)
        for name in coord_aliases:
            orbit = site_model.orbit(name[len("coord_"):])
            if orbit.n_free == 0:
                raise ValueError(
                    f"位点 {orbit.label}（{orbit.wyckoff}）没有可精修的"
                    "坐标方向（特殊位置由对称性固定）")
            site_params.extend(orbit.params)
        for name in occ_aliases:
            orbit = site_model.orbit(name[len("occ_"):])
            if orbit.base_occ <= 0:
                raise ValueError(
                    f"位点 {orbit.label} 的 CIF 占位为 0，无法精修")
            occ_params.append(orbit.occ_param)
        extra_params = site_params + occ_params
        aliases = set(coord_aliases) | set(occ_aliases)
        dup = [n for n in extra_params if n in free and n not in aliases]
        if dup:
            raise ValueError(
                f"坐标/占位参数重复：{dup}（别名与显式参数只能给一种）")
        free = (tuple(n for n in free
                      if n not in coord_aliases and n not in occ_aliases)
                + tuple(site_params) + tuple(occ_params))
    if len(set(free)) != len(free):
        raise ValueError(f"free 里有重复参数：{free}")
    if cell_refine is None:
        cell_refine = any(n in free for n in CELL_PARAM_NAMES)
    else:
        cell_refine = bool(cell_refine)

    # ── 额外相晶胞精修：label:a/b/c 直接进全局 free（2026-10-27）──
    # 三相批量的 rich 用主相 a/b/c；poor 是额外相，需要自己的一套
    # 晶胞参数。Al 是立方参考相，只放开 a（或干脆不放开）。
    extra_cell_names = []
    extra_free_names = []
    extra_cell_init = {}
    extra_cell_bounds = {}
    if extra_phases:
        seen_extra_labels = set()
        for spec in extra_phases:
            label = str(spec.get("label", "extra"))
            if label in seen_extra_labels:
                raise ValueError(f"extra_phases label 重复：{label}")
            seen_extra_labels.add(label)
            st_extra = spec.get("structure")
            if st_extra is None:
                raise ValueError("extra_phases 每项必须给 structure")
            # 额外相可选自由 B / 尺寸 / 应变（L2 起步；坐标/占位仍只
            # 支持主相）。名字用 label:key 进全局 free。
            for key in spec.get("free", ()) or ():
                if key not in ("b_iso", "size_um", "mustrain"):
                    raise ValueError(
                        f"额外相 {label} 不支持的 free 参数：{key}")
                name = f"{label}:{key}"
                if name in free:
                    continue
                free = free + (name,)
                extra_free_names.append(name)
                b_default = spec.get("b_iso")
                default = {
                    "b_iso": (float(b_default)
                              if b_default is not None else 0.5),
                    "size_um": float(spec.get("size_um", 1e4)),
                    "mustrain": float(spec.get("mustrain", 0.0)),
                }[key]
                extra_cell_init[name] = default
                if key == "b_iso":
                    extra_cell_bounds[name] = (-50.0, 50.0)
                elif key == "size_um":
                    extra_cell_bounds[name] = (1e-3, 1e5)
                else:
                    extra_cell_bounds[name] = (0.0, 1e5)
            if not spec.get("refine_cell", False):
                continue
            abc = [float(spec.get(k, st_extra.lattice.abc[i]))
                   for i, k in enumerate(("a", "b", "c"))]
            angles = [float(spec.get(k, st_extra.lattice.angles[i]))
                      for i, k in enumerate(("alpha", "beta", "gamma"))]
            cell = (*abc, *angles)
            system = crystal_system(st_extra.lattice)
            for key in cell_free_names(system, cell):
                name = f"{label}:{key}"
                if name in free:
                    continue
                free = free + (name,)
                extra_cell_names.append(name)
                index = ("a", "b", "c", "alpha", "beta",
                         "gamma").index(key)
                val = float(cell[index])
                extra_cell_init[name] = val
                if key in ("alpha", "beta", "gamma"):
                    extra_cell_bounds[name] = (
                        max(10.0, val - 15.0), min(170.0, val + 15.0))
                else:
                    extra_cell_bounds[name] = (val - 1.0, val + 1.0)

    # ── 分元素 B / 可精修织构（动态强度） ─────────────────────────
    elem_names = [n[2:] for n in free
                  if n.startswith("b_") and n != "b_iso"]
    md_refine = "md_r" in free
    dynamic = bool(elem_names) or md_refine or site_model is not None
    structure_elems = {sp.symbol for site in structure
                       for sp in site.species}
    bad_elems = [e for e in elem_names if e not in structure_elems]
    if bad_elems:
        raise ValueError(f"结构里没有这些元素：{bad_elems}")
    if refine_intensities and (elem_names or md_refine
                               or site_model is not None):
        raise ValueError(
            "Le Bail 模式下逐峰强度已自由，分元素 B / 织构 R / 原子坐标 / "
            "占位率会简并")
    if elem_names and "b_iso" in free:
        raise ValueError("b_iso（全局 ΔB）不能和分元素 B 同时精修")
    if md_refine and md is None:
        raise ValueError("精修 md_r 时必须给 md=(轴, R)")

    # ── 峰表（固定结构；精修晶胞/动态强度时保留 hkl/d） ──────────
    if not dynamic and md is None and site_model is None:
        table = _cached_peak_table(
            structure, wavelength, two_theta_range, nmax,
            b_iso, polariz, keep_unmerged=bool(cell_refine))
    else:
        table = _PeakTable(
            structure, wavelength, two_theta_range, nmax,
            b_iso, polariz,
            keep_unmerged=cell_refine or dynamic, md=md,
            dynamic=dynamic, md_refine=md_refine,
            site_model=site_model)
    if table.cubic:
        bad_cell = [n for n in free if n in ("b", "c")]
        if bad_cell:
            raise ValueError("立方晶胞只精修 a（b = c = a）")

    # ── 权重（用原始计数；固定背景扣除不改变权重口径） ─────────────
    if isinstance(weights, str):
        if weights == "poisson":
            w = 1.0 / np.maximum(y_raw, 1.0)
        elif weights == "uniform":
            w = np.ones_like(y_raw)
        else:
            raise ValueError(f"未知权重口径：{weights}")
    else:
        w = np.asarray(weights, dtype=float)
        if w.shape != y_raw.shape:
            raise ValueError("weights 必须与数据同长")

    # ── 背景：固定数组 / Chebyshev 多项式 / 分段线性修正 ──────────
    if background_poly and not isinstance(background, np.ndarray):
        raise ValueError("background_poly 只用于 background 是固定数组的情形")
    if background_knots and background_poly:
        raise ValueError("background_knots 与 background_poly 只能二选一")
    if background_knots and isinstance(background, (int, np.integer)):
        raise ValueError("background_knots 不能与多项式背景同时用")
    z = 2.0 * (tth - tth.min()) / max(tth.max() - tth.min(), 1e-12) - 1.0
    if background is None:
        y_target = y_raw
        fixed_bg = None
        if background_knots:
            basis, _knots = _piecewise_linear_basis(tth, background_knots)
        else:
            basis = None
    elif isinstance(background, (int, np.integer)):
        if background < 0:
            raise ValueError("background 阶数不能为负")
        basis = np.polynomial.chebyshev.chebvander(z, int(background))
        y_target = y_raw
        fixed_bg = None
    else:
        fixed_bg = np.asarray(background, dtype=float)
        if fixed_bg.shape != y_raw.shape:
            raise ValueError("固定背景必须与数据同长")
        if background_knots:
            basis, _knots = _piecewise_linear_basis(tth, background_knots)
        elif background_poly:
            basis = np.polynomial.chebyshev.chebvander(
                z, int(background_poly))
        else:
            basis = None
        y_target = y_raw - fixed_bg

    # ── 初值 ────────────────────────────────────────────────────────
    dynamic_names = ([f"b_{e}" for e in elem_names]
                     + (["md_r"] if md_refine else [])
                     + list(site_params) + list(occ_params)
                     + list(extra_cell_names) + list(extra_free_names))
    bad = [n for n in free if n not in _ALLOWED and n not in dynamic_names]
    if bad:
        raise ValueError(f"不可精修的参数：{bad}")
    if refine_intensities:
        bad = [n for n in free if n in ("b_iso", "polariz")]
        if bad:
            raise ValueError(
                f"Le Bail 模式下每峰强度已自由，{bad} 会简并，不能精修")
        if intensity_poly:
            raise ValueError("Le Bail 模式下 intensity_poly 没有意义")
    if int(intensity_poly) < 0 or int(intensity_poly) > 4:
        raise ValueError("intensity_poly 取 0–4")
    allowed_cell = set(cell_free_names(table.cell_system, table.cell0))
    bad_cell = [name for name in free
                if name in CELL_PARAM_NAMES and name not in allowed_cell]
    if bad_cell:
        raise ValueError(
            f"{table.cell_system} 晶胞只允许精修 "
            f"{', '.join(cell_free_names(table.cell_system, table.cell0))}；"
            f"不接受 {', '.join(bad_cell)}")
    auto_zero, auto_u, auto_v, auto_w = _estimate_initial_profile(
        tth, y_target, table)
    # 只放开常数 W（不放开 U/V）时，U/V/W 联合外推得到的 W 初值可能远
    # 高于真值（密集峰/低角数据实测 163 vs 18），优化器容易停在宽峰的
    # 局部极小。此时直接用最强峰的 FWHM 估 W，更接近真实常宽。
    if "w" in free and not ({"u", "v"} & set(free)):
        auto_w = _estimate_w_from_peaks(tth, y_target, table, auto_zero)
        # U/V 不自由时保持 0。否则会带进 U/V/W 联合外推的 U/V（如
        # 630/-498），在 W 单独精修时把峰形拉歪（实测 W 冲到大值）。
        auto_u = 0.0
        auto_v = 0.0
    init = {
        "zero": auto_zero,
        "sample_displacement": 0.0,
        "u": auto_u,
        "v": auto_v,
        "w": auto_w,
        "a": table.a0,
        "b": table.b0,
        "c": table.c0,
        "alpha": table.alpha0,
        "beta": table.beta0,
        "gamma": table.gamma0,
        # X/Y 不精修时必须保持 0（否则等于偷偷给模型加 Lorentzian 尾巴）；
        # 精修时给一个小非零起点，避免停在"几乎没有尾巴"的局部极小。
        "x": 0.1 if "x" in free else 0.0,
        "y": 3.0 if "y" in free else 0.0,
        "z": 0.0,
        # 要放开的微结构项给一个"有宽度但不夸张"的起点（1 µm / 1 个
        # GSAS 微应变单位）；不放开时用"无限大晶粒、零应变"。
        "size_um": 1.0 if "size_um" in free else 1.0e4,
        "mustrain": 1.0 if "mustrain" in free else 0.0,
        "b_iso": 0.0 if b_iso is None or isinstance(b_iso, dict) else float(b_iso),
        "polariz": float(polariz),
        "size_mix": float(size_mix),
        "strain_mix": float(strain_mix),
    }
    for elem in elem_names:
        init[f"b_{elem}"] = float(table.b_elem_base.get(elem, 0.0))
    for name in site_params:
        init[name] = 0.0            # 位移系数，0 = CIF 原位
    for name in occ_params:
        orbit = site_model.orbit(name[len("occ_"):])
        init[name] = float(orbit.base_occ)
    if md_refine:
        init["md_r"] = float(md[1]) if md is not None else 1.0
    if isinstance(b_iso, dict):
        init["b_iso"] = 0.0          # 峰表已带各元素 B；自由参数是 ΔB
    if "b_iso" in free:
        # 峰表已带基准 B（标量或逐元素）时，自由 b_iso 表示叠加的
        # **全局 ΔB**；峰表没有基准 B 时，它就是绝对 B。
        if table.b_iso_base is None:
            table.b_iso_base = 0.0
        if b_iso is None or isinstance(b_iso, dict):
            init["b_iso"] = 0.0
    init.update(extra_cell_init)
    if initial:
        init.update(initial)
    user_bounds = bounds or {}
    cell_bounds = {
        "a": (table.a0 - 1.0, table.a0 + 1.0),
        "b": (table.b0 - 1.0, table.b0 + 1.0),
        "c": (table.c0 - 1.0, table.c0 + 1.0),
        "alpha": (max(10.0, table.alpha0 - 15.0),
                  min(170.0, table.alpha0 + 15.0)),
        "beta": (max(10.0, table.beta0 - 15.0),
                 min(170.0, table.beta0 + 15.0)),
        "gamma": (max(10.0, table.gamma0 - 15.0),
                  min(170.0, table.gamma0 + 15.0)),
    }
    bounds = {**DEFAULT_BOUNDS, **cell_bounds, **extra_cell_bounds,
              **user_bounds}
    if isinstance(b_iso, dict) and "b_iso" not in user_bounds:
        # 字典 B 时自由参数是 ΔB，允许为负（实验样品的 B 可能比 CIF 小）
        bounds["b_iso"] = (-50.0, 50.0)
    for elem in elem_names:
        bounds.setdefault(f"b_{elem}", (0.0, 50.0))
    for name in site_params:
        # 位移系数（分数坐标）；±0.05 ≈ 0.5 Å，远大于真实热振动
        bounds.setdefault(name, (-0.05, 0.05))
    for name in occ_params:
        bounds.setdefault(name, (0.0, 1.0))
    if md_refine:
        bounds.setdefault("md_r", (0.05, 20.0))

    # ── 分阶段 ──────────────────────────────────────────────────────
    default_stages = stages is None
    if stages is None:
        stages = []
        for s in DEFAULT_STAGES:
            hit = tuple(n for n in s if n in free)
            if hit:
                stages.append(hit)
        covered = {n for s in stages for n in s}
        rest = tuple(n for n in free
                     if n not in covered and n not in site_params
                     and n not in occ_params)
        if rest:
            stages.append(rest)
        if extra_cell_names:
            # 额外相晶胞和 zero/峰宽一起**先**动：初始晶胞故意给错时，
            # 如果把它们留到最后，优化器会先歪曲主相峰形去凑错的峰位，
            # 再放开晶胞也拉不回来（2026-10-27 合成 Al 实测 Rwp 43%）。
            first = tuple(stages[0]) if stages else ()
            stages[0] = tuple(dict.fromkeys(
                first + tuple(extra_cell_names)))
            stages[1:] = [tuple(n for n in s if n not in extra_cell_names)
                          for s in stages[1:]]
            stages = [s for s in stages if s]
    else:
        stages = [tuple(s) for s in stages]
        bad = [n for s in stages for n in s if n not in free]
        if bad:
            raise ValueError(f"stages 中有未在 free 里的参数：{bad}")
    if default_stages and (site_params or occ_params):
        # 坐标 → 占位，放在峰形/背景之后、B 与最后的联合收口之前
        extra = [tuple(s) for s in (site_params, occ_params) if s]
        pos = max(0, len(stages) - 1)
        for stage in reversed(extra):
            stages.insert(pos, stage)
        if site_params and occ_params:
            # 坐标与占位相关：各自精修完再联合收口一次
            stages.append(tuple(site_params + occ_params))

    # X/Y（Lorentzian 尾巴）同时从 0 出发容易掉进"几乎没有尾巴"的
    # 局部极小：2026-10-23 用 LaB6 实测，停在 X≈0.03 / Y≈0.6 时
    # Rwp 5.8、峰高比计算低 5%，而 X≈0.1 / Y≈1–3 的谷底 Rwp 4.6、
    # 峰高与实测一致。默认分阶段下给这一阶段几个小起点，各跑一遍取
    # 加权残差最小者；显式传 stages 的调用保持原样。
    _XY_STARTS = ({"x": 0.1, "y": 1.0}, {"x": 0.1, "y": 3.0})

    extra_models = []
    for spec in (extra_phases or []):
        st = spec.get("structure")
        if st is None:
            raise ValueError("extra_phases 每项必须给 structure")
        label = str(spec.get("label", "extra"))
        b_extra = spec.get("b_iso")
        extra_table = _cached_peak_table(
            st, wavelength, two_theta_range, nmax, b_extra, polariz,
            keep_unmerged=True, md=spec.get("md"))
        extra_fixed = {
            "zero": init["zero"], "u": init["u"], "v": init["v"],
            "w": init["w"], "x": init["x"], "y": init["y"],
            "z": init["z"],
            "a": float(spec.get("a", extra_table.a0)),
            "b": float(spec.get("b", extra_table.b0)),
            "c": float(spec.get("c", extra_table.c0)),
            "alpha": float(spec.get("alpha", extra_table.alpha0)),
            "beta": float(spec.get("beta", extra_table.beta0)),
            "gamma": float(spec.get("gamma", extra_table.gamma0)),
            "size_um": float(spec.get("size_um", 1e4)),
            "mustrain": float(spec.get("mustrain", 0.0)),
            "b_iso": (0.0 if b_extra is None or isinstance(b_extra, dict)
                      else float(b_extra)),
            "polariz": float(polariz),
            "size_mix": float(spec.get("size_mix", 1.0)),
            "strain_mix": float(spec.get("strain_mix", 1.0)),
        }
        em = _Model(extra_table, tth, y_target, w, wavelength,
                    extra_fixed, None, refine_intensities=False,
                    intensity_poly=0)
        em.free_names = []
        # 额外相也可以走 Le Bail：织构/强度模型不可靠的基底（Al 箔）
        # 把峰强交给数据，避免背景被峰模型误差拉出坑。
        em.lebail = bool(spec.get("refine_intensities", False))
        if em.lebail:
            inten_extra = np.asarray(extra_table.inten, dtype=float)
            # 表内强度归一化到 100；1e-31 这类是数值噪声，不是真反射
            cut = (1e-9 * float(np.max(inten_extra))
                   if inten_extra.size else 0.0)
            em.lebail_mask = inten_extra > max(cut, 1e-9)
        else:
            em.lebail_mask = None
        extra_models.append((label, em))

    model = _Model(table, tth, y_target, w, wavelength, init, basis,
                   refine_intensities=refine_intensities,
                   intensity_poly=intensity_poly,
                   background_smooth=background_smooth,
                   extra_models=extra_models)
    model.cancel_event = cancel_event
    values = dict(init)
    result = None
    used_stages = []

    # 先排好所有“阶段 × 起跑点”的运行计划：进度条的最大值是真正的
    # 优化器运行次数，不会按时间或迭代数编一个假百分比。
    plan = []
    for stage in stages:
        names = [n for n in free if n in stage]
        if not names:
            continue
        starts = [None]
        if default_stages and "zero" in names:
            # 密集峰/晶胞初值有偏差时，自动零位可能被峰位错配带偏；
            # 额外从 zero=0 起一次，取代价更小的。只影响首阶段，代价小。
            starts.append({"zero": 0.0})
        if default_stages and set(names) <= {"x", "y"}:
            starts += [{k: v for k, v in s.items() if k in names}
                       for s in _XY_STARTS]
        plan.append((names, starts))
    total_runs = sum(len(starts) for _names, starts in plan)
    done_runs = 0

    def _report_progress(names):
        if progress_callback is not None:
            try:
                progress_callback(done_runs, total_runs, tuple(names))
            except Exception:                 # noqa: BLE001
                pass                          # 进度显示不能影响拟合

    _report_progress(plan[0][0] if plan else ())
    for names, starts in plan:
        _check_cancel(cancel_event)
        used_stages.append(tuple(names))
        model.free_names = names
        model.fixed = {k: v for k, v in values.items() if k not in names}
        lo = np.array([bounds[n][0] for n in names], dtype=float)
        hi = np.array([bounds[n][1] for n in names], dtype=float)
        best = None
        for start in starts:
            _check_cancel(cancel_event)
            trial = dict(values)
            if start:
                trial.update(start)
            x0 = np.clip(np.array([trial[n] for n in names], dtype=float),
                         lo, hi)
            cand = least_squares(
                model.residual, x0, bounds=(lo, hi), x_scale="jac",
                max_nfev=max_nfev, xtol=xtol, ftol=ftol, gtol=gtol)
            if best is None or cand.cost < best.cost:
                best = cand
            done_runs += 1
            _report_progress(names)
        result = best
        values.update(dict(zip(names, result.x)))

    # ── 最终曲线与指标（全部 free 参数一起） ─────────────────────────
    _check_cancel(cancel_event)
    model.free_names = list(free)
    model.fixed = {k: v for k, v in values.items() if k not in free}
    vec = np.array([values[n] for n in free], dtype=float)
    p_final = model.params(vec)
    y_calc_target, scale, bg, coeffs, amps, inten_coeffs = \
        model.solve_linear(p_final, store_linear=True)
    if fixed_bg is not None:
        y_calc_total = y_calc_target + fixed_bg
        # solve_linear 返回的是固定背景之上的修正项；报告里给总背景
        bg = fixed_bg + bg
    else:
        y_calc_total = y_calc_target
    resid = y_calc_total - y_raw
    rwp = 100.0 * math.sqrt(float(np.sum(w * resid ** 2))
                            / max(float(np.sum(w * y_raw ** 2)), 1e-300))
    rp = (100.0 * float(np.sum(np.abs(resid)))
          / max(float(np.sum(np.abs(y_raw))), 1e-300))
    chi2 = float(np.sum(w * resid ** 2))
    n_peaks = len(table.tth)
    n_params = (len(free) + n_peaks
                if refine_intensities else len(free) + 1 + int(intensity_poly))
    n_params += basis.shape[1] if basis is not None else 0
    n_params += sum(
        int(np.count_nonzero(em.lebail_mask))
        if getattr(em, "lebail", False) else 1
        for _label, em in extra_models)
    reduced = chi2 / max(1, len(y_raw) - n_params)
    stderr = _numerical_stderr(model, vec, list(free), reduced) \
        if len(free) else {}
    linear_cov = model.linear_covariance(reduced)
    linear_names = (list(getattr(model, "_linear_names", []))
                    if linear_cov is not None else None)

    params = {n: float(values[n]) for n in free}
    params["scale"] = float(scale)
    params["size_mix"] = float(size_mix)
    params["strain_mix"] = float(strain_mix)
    if inten_coeffs is not None:
        for i, a in enumerate(np.asarray(inten_coeffs).ravel(), start=1):
            params[f"intensity_a{i}"] = float(a)
    for (label, em), sc in zip(extra_models, model.extra_scales):
        params[f"{label}:scale"] = float(sc)
        for key in ("a", "b", "c", "size_um", "mustrain", "b_iso"):
            params[f"{label}:{key}"] = float(em.fixed[key])
    peak_intensities = (None if amps is None
                        else np.asarray(amps, dtype=float) * table.inten)
    # 峰位（含 zero/晶胞精修后的位置）总是给出：布拉格刻度/报告都要用。
    # 第二相的位置从各自的 _Model 取（_extra_columns 已用 p_final 更新过）。
    extra_tth = {label: np.asarray(em._parts(em.fixed)[0], dtype=float)
                 for label, em in model.extra_models}
    extra_phase_norm = {label: float(em.table._inten_norm)
                        for label, em in model.extra_models}
    extra_phase_table_sum = {
        label: float(np.sum(em.table.inten))
        for label, em in model.extra_models}
    extra_lebail = {}
    for label, em in model.extra_models:
        if not getattr(em, "lebail", False):
            continue
        mask = np.asarray(em.lebail_mask, dtype=bool)
        i_tab = np.asarray(em.table.inten, dtype=float)[mask]
        amps_extra = np.asarray(
            model.extra_peak_amps.get(label, np.zeros(0)), dtype=float)
        extra_lebail[label] = {
            "tth": extra_tth[label][mask],
            "i_fit": amps_extra * i_tab,
            "i_table": i_tab,
            "norm": float(em.table._inten_norm),
        }
    if phase_label is None:
        try:
            phase_label = structure.composition.reduced_formula
        except Exception:               # pragma: no cover - 非 pymatgen 对象
            phase_label = None
    site_coords = {}
    if site_model is not None:
        site_coords = site_model.summary(
            {n: values[n] for n in site_model.param_names if n in values})
    phase_weights = None
    phase_weight_note = ""
    if model.extra_models:              # 单相谱不报"100%"，没信息量
        try:
            quantities = _phase_quantities(
                structure, table, scale, amps, p_final,
                model.extra_models, params, model)
            if quantities:
                quantities[0].label = str(phase_label or "main")
            phase_weights = phase_weight_percent(quantities)
            phase_weight_note = WT_NOTE
        except Exception as err:                   # noqa: BLE001
            phase_weight_note = f"定量相分数不可用：{err}"
    return FitResult(
        params=params, stderr=stderr, rwp=rwp, rp=rp, chi2=chi2,
        reduced_chi2=reduced, n_obs=len(y_raw), n_params=n_params,
        success=bool(result.success if result is not None else True),
        message=(result.message if result is not None else "no free parameters"),
        tth=tth, y_obs=y_raw, y_calc=y_calc_total, residual=resid,
        background=bg, scale=float(scale), background_coeffs=coeffs,
        initial=init, stages=tuple(used_stages),
        peak_intensities=peak_intensities,
        # 峰表强度/norm 在结构模式也给出：相分数要用
        # scale × Σ(table.inten) × norm/100 还原相对散射强度
        peak_table_intensities=table.inten.copy(),
        peak_table_norm=float(table._inten_norm),
        extra_phase_norm=(extra_phase_norm or None),
        extra_phase_table_sum=(extra_phase_table_sum or None),
        peak_tth=np.asarray(model._parts(p_final)[0], dtype=float),
        peak_hkl=(np.asarray(table.hkl) if table.hkl is not None else None),
        extra_peak_tth=(extra_tth or None),
        extra_peak_hkl=({label: np.asarray(em.table.hkl)
                         for label, em in model.extra_models
                         if em.table.hkl is not None} or None),
        extra_lebail=(extra_lebail or None),
        phase_label=phase_label, site_coords=site_coords,
        linear_names=linear_names, linear_cov=linear_cov,
        phase_weights=phase_weights,
        phase_weight_note=phase_weight_note)


def rwp(y_obs, y_calc, weights="poisson"):
    """独立的 Rwp 计算（不依赖拟合器，测试/报告共用）。"""
    y_obs = np.asarray(y_obs, dtype=float)
    y_calc = np.asarray(y_calc, dtype=float)
    if isinstance(weights, str):
        w = (1.0 / np.maximum(y_obs, 1.0) if weights == "poisson"
             else np.ones_like(y_obs))
    else:
        w = np.asarray(weights, dtype=float)
    return 100.0 * math.sqrt(float(np.sum(w * (y_obs - y_calc) ** 2))
                             / max(float(np.sum(w * y_obs ** 2)), 1e-300))
