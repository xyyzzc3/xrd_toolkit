"""LMFP 原位序列的三相全精修引擎（2026-10-30 从脚本抽出）。

命令行 `scripts/fit_insitu.py` 默认走这份流程（81 帧金标准口径）；
GUI [原位] 工作台 2026-11-17 起走通用引擎 `insitu_generic`，两边
共用 `insitu_policy` 的双起点判断（2026-11-27 统一）。

三相：
  * LMFP_rich  富锂相（LiMn0.6Fe0.4PO4，主相，晶胞 a/b/c 自由）
  * LMFP_poor  贫锂相（Mn0.6Fe0.4PO4 heterosite，额外相，晶胞 a/b/c 自由）
  * Al         集流体参考相（立方，a 固定 4.061 Å；峰强逐反射自由）

每帧：读图 → mask → 1D 积分 → 自动基线 → 三相结构精修。
第一帧用较多迭代充分收敛；后续帧从上一帧种子起步，严格收敛就采用；
不收敛、或种子 Rwp 达到守卫阈值（默认 2.45%）时再补跑 CIF 端元起点
（2026-11-11 自动双起点；2026-11-24 加 Rwp 守卫；2026-11-03 版本的
每帧双起点仍可用 `dual_start="always"`），取 Rwp 更低者；Rwp 打平时
取晶胞变化小的解。
不收敛/高 Rwp/晶胞跳变的帧标异常，不中断；晶胞跳变后连续 2 帧
落在同一个新晶胞时重锁种子，避免两相区一跳就永远用旧种子。

2026-11-17 提速：峰表跨帧缓存、峰形计算内联（数学等价），收敛容差
1e-6 + 后续帧迭代上限 120。实测 10 帧与"200 次迭代的严格参考解"一致
（Rwp/晶胞/f_rich 到 1e-4），6 帧总耗时约从 60 s 降到 23 s；大多数帧
2–3 次迭代就停，困难帧（两相区）才用满迭代。上限 80 在第 75 帧
（相变边界）会欠收敛，提高到 120 后 81 帧全部 ok、总时间反而略降。

相分数口径（2026-10-27 与用户定的第一版）：
  A_p = scale_p × Σ(table.inten_p) × table.norm_p / 100
  f_rich = A_rich / (A_rich + A_poor)，Al 只作参考、不参与 LMFP 分数。
这是**相对散射强度分数**，看趋势用；2026-10-31 起另有 Rietveld 口径的
`wt_rich` / `wt_poor` / `wt_al`（`FitResult.phase_weights`），只对晶态相，
Al 仍单列、不进 LMFP 的归一化分母。
"""
import csv
import math
import re
import time
from pathlib import Path
from typing import NamedTuple

import numpy as np

from xrd_toolkit.config import get_config
from xrd_toolkit.paths import ROOT, structures_dir
from xrd_toolkit.services.background import estimate_baseline_sliding
from xrd_toolkit.services.data_loader import load_diffraction_image
from xrd_toolkit.services.frame_qc import frame_quality
from xrd_toolkit.services.integrator import integrate_1d
from xrd_toolkit.services.mask import load_mask
from xrd_toolkit.simulation import (
    b_iso_from_cif, fit_pattern, load_structure)
from xrd_toolkit.simulation.insitu_policy import (
    DEFAULT_AUTO_RWP_GUARD, needs_second_start)

_STRUCT = structures_dir()
DEFAULT_RICH = _STRUCT / "LiMn0.6Fe0.4PO4_olivine.cif"
DEFAULT_POOR = _STRUCT / "Mn0.6Fe0.4PO4_heterosite_rich_axis.cif"
DEFAULT_AL = _STRUCT / "Al_metal.cif"
# 仓库自带的 LaB₆ 标样帧只用于开发/命令行；打包后由用户在界面里选
LAB6_TIF = ROOT / "data" / "lab6-00024.tif"
LAB6_CIF = _STRUCT / "LaB6_NIST660c.cif"

# 与 fit_lmfp.py 一致的 Al 参考晶胞（实测峰位）
AL_A = 4.061
# 第一帧/后续帧的最大函数评估次数（时间-稳定性折中）
# 2026-11-17 原位提速：配合 1e-6 收敛容差，后续帧上限 120。实测 80 次
# 在第 75 帧（相变边界）会欠收敛（f_rich 0.747 / Rwp 2.434，而 120 次与
# 300 次参考解一致：0.664 / 2.377）；提高到 120 后 81 帧全部 ok，且总
# 时间反而略降（困难帧不再触发双起点重跑）。大多数帧只迭代 2–3 次。
FIRST_NFEV = 120
FRAME_NFEV = 120
# 拟合收敛容差（2026-11-17 原位提速）：原来固定 1e-12，优化器要把最后
# 一点点噪声也啃干净；帧间 Rwp/晶胞变化比这个量大几个数量级，1e-6
# 足够。实测 10 帧：与 200 次迭代的严格参考解一致（Rwp/晶胞/f_rich
# 到 1e-4），大多数帧 2–3 次迭代就停。
FIT_XTOL = 1e-6
FIT_FTOL = 1e-6
FIT_GTOL = 1e-6
# 异常判据：晶胞相对上一好种子跳超过这么多 Å 就标记（不中止）
CELL_JUMP_RICH = 0.12
CELL_JUMP_POOR = 0.25
# 双起点（2026-11-03）：种子起点 + CIF 端元起点。Rwp 差在这以内时，
# 取晶胞变化更小的解（避免为了 0.01% 的 Rwp 去追一个跳变解）。
ROBUST_TIE_RWP = 0.05
# 自动双起点的补充触发（2026-11-24）：strict success 只说明优化器正常
# 退出，不说明种子解优于 CIF 起点（frame 28 实测 2.473 vs 2.416）。
# 只对种子 Rwp 高的帧跑第二起点；相变区无条件跑第二起点的版本在
# 81 帧验证中改变了种子链（frame 35 f 0.569→0.587），已否决。
# 2026-11-27 规则抽到 `insitu_policy`，通用引擎共用同一份。
AUTO_RWP_GUARD = DEFAULT_AUTO_RWP_GUARD
# 连续 N 帧落在同一个新晶胞（容差 Å）时接受为新种子。原来只认“和旧种子
# 差 < CELL_JUMP_*”，两相区一跳就永远不更新，44/46/48/49 会重复报假跳。
PENDING_CELL_TOL = 0.02
PENDING_FRAMES = 2
# 物理晶胞边界：贫锂相不能漂到比富锂还大（pilot 里 b 曾冲到 6.83）
CELL_BOUNDS = {
    "a": (10.20, 10.50), "b": (5.90, 6.15), "c": (4.65, 4.76),
    "LMFP_poor:a": (9.50, 10.35),
    "LMFP_poor:b": (5.50, 6.05),
    "LMFP_poor:c": (4.65, 4.90),
}
# 背景曲率罚项（同 fit_lmfp.py）
BG_SMOOTH = 0.1
# 背景模型（2026-11-06 A 验证）：
#   "estimated" = 滑动基线 + 0.25° 分段修正 + 曲率罚（**生产默认**）
#   "chebyshev" = 背景多项式与峰联合拟合（仅保留给实验/脚本）
# 合成回收里 chebyshev 10 阶把 40 wt% 偏差从 −4.9 收到 +0.9，但真实
# 10 帧上 Rwp 反而更差（3.5 vs 2.1）、wt 对阶数敏感（82–95），所以
# 真实数据否决了这个改进；生产背景保持不变。
BG_MODEL = "estimated"
BG_CHEBYSHEV_ORDER = 10
# 主相平滑强度修正阶数（2026-11-06 定论）：2 阶与"rich 相比例"在两相
# 拟合里几乎简并——真实 10 帧上中间的 rich wt 最多比 GSAS 低 19 wt%；
# 0 阶把平均绝对偏差从 13.5 降到 4.2 wt%，Rwp 只 +0.04~0.10。生产默认 0。
INTENSITY_POLY = 0
# 积分口径（与脚本一致）
NPT = 3000
TTH_MIN = 1.0
TTH_MAX = 8.0


def _tag(path):
    """从 LMFP_1_atten0-00029.tif 取 29；取不到时退回 0。"""
    m = re.search(r"(\d+)$", Path(path).stem)
    return int(m.group(1)) if m else 0


def frame_order_key(path):
    """帧排序键：尾部数字帧号优先，同号按文件名（稳定、可复现）。

    「选文件夹」与「用勾选的帧」共用这一把键（2026-12-21）：
    以前勾选帧按文件名字典序排，frame_10 会跑到 frame_2 前面，
    两种入口的帧顺序/拟合种子链就会不一致。
    """
    p = Path(path)
    return (_tag(p), p.name)


def frames_in_dir(data_dir, limit=0, stride=1):
    """目录里的原始图像，按帧号排序；limit=0 表示全部。

    扩展名与文件栏一致（SUPPORTED_EXTS，含 .tiff/.edf 等），
    避免「选文件夹」漏掉「用勾选的帧」能跑的帧（2026-12-21）。
    """
    from xrd_toolkit.cli import SUPPORTED_EXTS
    root = Path(data_dir)
    files = sorted(
        (p for p in root.glob("*")
         if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS),
        key=frame_order_key)
    files = files[::max(1, int(stride))]
    if limit:
        files = files[:int(limit)]
    return files


# 脚本里叫 _frames；保留这个名字给旧调用点/测试
_frames = frames_in_dir


def load_seed_cells(path):
    """读生产批次 CSV，返回 {帧号: {"rich": (a,b,c), "poor": (a,b,c)}}。

    给"只跑指定帧"的验证批次做种子：第 n 帧用生产 CSV 里第 n−1 帧的
    晶胞起步，避免跳帧后种子断链。
    """
    if not path:
        return {}
    path = Path(path).expanduser()
    if not path.exists():
        return {}
    out = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                frame = int(float(row["frame"]))
                out[frame] = {
                    "rich": tuple(float(row[f"rich_{axis}"])
                                  for axis in "abc"),
                    "poor": tuple(float(row[f"poor_{axis}"])
                                  for axis in "abc"),
                }
            except (KeyError, ValueError):
                continue
    return out


def _instrument(geom, lam, *, lab6_tif=None, lab6_cif=None):
    """LaB6 标样：Le Bail 定 zero/U/V/W/X/Y；失败时返回 None。"""
    lab6_tif = Path(lab6_tif) if lab6_tif is not None else LAB6_TIF
    lab6_cif = Path(lab6_cif) if lab6_cif is not None else LAB6_CIF
    if not lab6_tif.exists():
        return None
    st = load_structure(str(lab6_cif))
    b6 = b_iso_from_cif(str(lab6_cif))
    img = load_diffraction_image(str(lab6_tif))
    t, y = integrate_1d(img, npt=NPT, tth_min_deg=1.0,
                        tth_max_deg=8.0, **geom)
    bg = estimate_baseline_sliding(t, y, 0.2)
    return fit_pattern(
        st, t, y, wavelength=lam, b_iso=b6, background=bg,
        background_knots=0.25, weights="poisson",
        refine_intensities=True, free=("zero", "u", "v", "w", "x", "y"),
        max_nfev=200)


def _extra_phases(poor, al, poor_cell, *, refine_poor_cell=True):
    """三相里的两个额外相：poor 结构 scale + 晶胞；Al 逐反射。

    `refine_poor_cell=False` 给少数相两段拟合用：第二段固定多数相
    （poor 为多数时 poor 就是多数相），poor 晶胞不再动。
    """
    return [
        {"structure": poor, "label": "LMFP_poor",
         "a": float(poor_cell[0]), "b": float(poor_cell[1]),
         "c": float(poor_cell[2]),
         "size_um": 0.1, "mustrain": 0.0, "b_iso": 0.5,
         "refine_cell": bool(refine_poor_cell),
         "refine_intensities": False},
        {"structure": al, "label": "Al",
         "a": AL_A, "b": AL_A, "c": AL_A,
         "size_um": 0.1, "mustrain": 0.0, "b_iso": 0.5,
         "refine_intensities": True},
    ]


class Fractions(NamedTuple):
    """相对散射强度分数（2026-11-27 改成具名元组，不再用魔法下标）。"""

    A_rich: float
    A_poor: float
    A_al: float
    f_rich: float


def _fractions(result):
    """相对散射强度分数 + Al 参考强度。"""
    A_rich = (float(result.scale)
              * float(np.sum(result.peak_table_intensities))
              * float(result.peak_table_norm) / 100.0
              if result.peak_table_intensities is not None
              and result.peak_table_norm else float("nan"))
    A_poor = float("nan")
    try:
        A_poor = (float(result.params["LMFP_poor:scale"])
                  * float(result.extra_phase_table_sum["LMFP_poor"])
                  * float(result.extra_phase_norm["LMFP_poor"]) / 100.0)
    except (KeyError, TypeError, AttributeError):
        pass
    A_al = float("nan")
    try:
        eb = result.extra_lebail["Al"]
        A_al = float(np.sum(eb["i_fit"])) * float(eb["norm"]) / 100.0
    except (KeyError, TypeError, AttributeError):
        pass
    total = A_rich + A_poor
    f_rich = (A_rich / total
              if math.isfinite(total) and total > 0 else float("nan"))
    return Fractions(A_rich, A_poor, A_al, f_rich)


def _fraction_esd(result, A_rich, A_poor):
    """f_rich 的线性参数 esd（scale 协方差传播）。

    只含线性块（scale/强度修正/背景）的协方差；非线性参数（晶胞/峰形）
    的不确定度不在内，所以是**下限**。Al 的逐反射强度不进 f_rich。
    """
    try:
        names = list(result.linear_names)
        cov = np.asarray(result.linear_cov, dtype=float)
        if not names or cov.ndim != 2:
            return float("nan")
        i_r = names.index("scale")
        i_p = names.index("LMFP_poor:scale")
        k_r = (float(np.sum(result.peak_table_intensities))
               * float(result.peak_table_norm) / 100.0)
        k_p = (float(result.extra_phase_table_sum["LMFP_poor"])
               * float(result.extra_phase_norm["LMFP_poor"]) / 100.0)
    except (AttributeError, KeyError, TypeError, ValueError):
        return float("nan")
    total = A_rich + A_poor
    if not (math.isfinite(total) and total > 0
            and math.isfinite(k_r) and math.isfinite(k_p)
            and k_r != 0 and k_p != 0):
        return float("nan")
    Jr = k_r * A_poor / total ** 2
    Jp = -k_p * A_rich / total ** 2
    sub = cov[np.ix_([i_r, i_p], [i_r, i_p])]
    var = float(np.array([Jr, Jp]) @ sub @ np.array([Jr, Jp]))
    return math.sqrt(var) if math.isfinite(var) and var >= 0 else float("nan")


def _cell(result, label=None):
    keys = ("a", "b", "c") if label is None else (
        f"{label}:a", f"{label}:b", f"{label}:c")
    try:
        return tuple(float(result.params[k]) for k in keys)
    except KeyError:
        return (float("nan"),) * 3


def _fit_initial(inst, rich_cell, poor_cell):
    """一帧的初值：仪器 zero/U/V/W/X/Y + 两相晶胞。"""
    return {
        "zero": float(inst.params["zero"]),
        "u": float(inst.params["u"]), "v": float(inst.params["v"]),
        "w": float(inst.params["w"]), "x": float(inst.params["x"]),
        "y": float(inst.params["y"]),
        "a": float(rich_cell[0]), "b": float(rich_cell[1]),
        "c": float(rich_cell[2]),
        "size_um": 0.093, "mustrain": 0.0, "b_iso": 0.0,
        "LMFP_poor:a": float(poor_cell[0]),
        "LMFP_poor:b": float(poor_cell[1]),
        "LMFP_poor:c": float(poor_cell[2]),
    }


def _cells_close(a, b, tol):
    return all(abs(float(x) - float(y)) <= tol for x, y in zip(a, b))


def _cell_change(res, seed):
    """相对上一帧种子的晶胞变化（只用于 Rwp 打平时的取舍）。"""
    rich_cell = _cell(res)
    poor_cell = _cell(res, "LMFP_poor")
    return (sum(abs(a - b) for a, b in zip(rich_cell, seed["rich"]))
            + sum(abs(a - b) for a, b in zip(poor_cell, seed["poor"])))


def _choose_fit(res_seed, res_cif, seed):
    """双起点选择：Rwp 优先；差 ≤ ROBUST_TIE_RWP 时取晶胞变化小的。"""
    candidates = [r for r in (res_seed, res_cif)
                  if r is not None and math.isfinite(float(r.rwp))]
    if not candidates:
        return res_seed if res_seed is not None else res_cif
    best = min(candidates, key=lambda r: float(r.rwp))
    if (len(candidates) == 2
            and abs(float(res_seed.rwp) - float(res_cif.rwp))
            <= ROBUST_TIE_RWP):
        best = min(candidates, key=lambda r: _cell_change(r, seed))
    return best


def _need_second_start(res_seed, f_rich, cif_is_seed, mode,
                       auto_rwp_guard=AUTO_RWP_GUARD):
    """自动双起点是否跑 CIF 端元起点（薄包装，规则在 insitu_policy）。

    2026-11-24：原来只看 ``res_seed.success``；frame 28 的种子解
    success=True 但 Rwp 2.473，CIF 起点 2.416，说明“严格退出”不等于
    “更好”。现在种子 Rwp ≥ 守卫阈值时也跑第二起点。
    2026-11-27：判断抽到 `insitu_policy.needs_second_start`，通用引擎
    共用；本函数只负责从结果对象里取 success/rwp。
    """
    return needs_second_start(
        getattr(res_seed, "success", True),
        getattr(res_seed, "rwp", float("nan")),
        f_rich, cif_is_seed, mode, auto_rwp_guard)


def _background_kwargs(bg, background_model=None, background_order=None):
    """按背景模型给 fit_pattern 组装背景参数（生产/回收实验共用）。

    "estimated" 用调用方传进来的滑动基线数组 + 0.25° 分段修正；
    "chebyshev" 忽略该数组，背景系数与峰一起线性求解。
    """
    model = BG_MODEL if background_model is None else str(background_model)
    if model == "chebyshev":
        order = (BG_CHEBYSHEV_ORDER if background_order is None
                 else int(background_order))
        return {"background": int(order)}, 0.0
    if model == "estimated":
        return {"background": bg, "background_knots": 0.25}, BG_SMOOTH
    raise ValueError(f"未知背景模型：{model}")


def _fit_once(t, y, bg, rich, poor, al, lam, inst, rich_cell, poor_cell,
              max_nfev, *, background_model=None, background_order=None,
              intensity_poly=None):
    """从一个晶胞起点跑一次三相结构精修。

    `background_model` 缺省用模块常量 BG_MODEL（现为 estimated）；
    改成 "chebyshev" 时背景不再冻结，而是和两相 scale 一起解。
    """
    bg_kwargs, bg_smooth = _background_kwargs(
        bg, background_model, background_order)
    ipoly = (INTENSITY_POLY if intensity_poly is None
             else int(intensity_poly))
    return fit_pattern(
        rich, t, y, wavelength=lam, b_iso=0.0, **bg_kwargs,
        background_smooth=bg_smooth,
        weights="poisson", cell_refine=True, intensity_poly=ipoly,
        extra_phases=_extra_phases(poor, al, poor_cell),
        phase_label="LMFP_rich", free=("zero", "a", "b", "c"),
        initial=_fit_initial(inst, rich_cell, poor_cell),
        stages=[("zero", "a", "b", "c",
                 "LMFP_poor:a", "LMFP_poor:b", "LMFP_poor:c")],
        bounds=CELL_BOUNDS, max_nfev=max_nfev,
        xtol=FIT_XTOL, ftol=FIT_FTOL, gtol=FIT_GTOL)


def load_frame(path, geom, mask, *, npt=NPT, tth_min=TTH_MIN,
               tth_max=TTH_MAX, bg_window=0.2, collect_qc=False,
               saturation=65535.0):
    """读一帧 → (t, y, bg, timers)；collect_qc=True 时多返回一个 qc dict。

    单独抽出来给少数相两段拟合实验复用（第二段要用同一份 t/y/bg，
    重新积分一次虽便宜，但口径必须逐点一致）。

    `bg_window` 是自动基线的滑动窗口宽度（度，2026-11-19 B4）：通用
    原位方案可以按方案改；旧 LMFP 引擎走默认 0.2，金标准口径不变。
    `collect_qc` 只在批处理里开：读图后顺手算饱和/零值/总计数体检，
    不额外读盘；默认关，老调用方仍按 4 元组解包。
    """
    timers = {}
    t0 = time.perf_counter()
    img = load_diffraction_image(str(path))
    timers["load"] = time.perf_counter() - t0
    qc = (frame_quality(img, mask, saturation=saturation)
          if collect_qc else None)
    t1 = time.perf_counter()
    t, y = integrate_1d(img, npt=npt, tth_min_deg=tth_min,
                        tth_max_deg=tth_max, mask=mask, **geom)
    timers["integrate"] = time.perf_counter() - t1
    t2 = time.perf_counter()
    bg = estimate_baseline_sliding(t, y, float(bg_window))
    timers["bg"] = time.perf_counter() - t2
    if collect_qc:
        return t, y, bg, timers, qc
    return t, y, bg, timers


def _fit_second_stage(t, y, bg, rich, poor, al, lam, inst, res, f_rich, *,
                      max_nfev=FRAME_NFEV, background_model=None,
                      background_order=None, intensity_poly=None):
    """少数相两段拟合的第二段：固定多数相晶胞，只放开少数相晶胞。

    `f_rich` 是相对散射分数（与图上实心/淡色同一口径）：≥0.5 时 rich
    为多数相，固定 rich 晶胞、放开 poor；否则反过来。第二段从第一段
    解出发，只动少数相的 a/b/c，zero 和仪器峰形保持第一段的解。

    2026-11-06 实测：从联合解出发时这一段**不会移动少数相**——联合解
    对少数相已经是条件极值。它只在少数相从端元值重新起步时才有意义；
    `scripts/minority_stage_check.py` 里另做了端元约束版本。
    """
    rich_cell = _cell(res)
    poor_cell = _cell(res, "LMFP_poor")
    rich_majority = (not math.isfinite(f_rich)) or f_rich >= 0.5
    if rich_majority:
        # 额外相晶胞名由 refine_cell=True 自动加进 free（不能显式写；
        # fit_pattern 的顶层校验只认主相参数名）。
        free = ()
        stage_names = ("LMFP_poor:a", "LMFP_poor:b", "LMFP_poor:c")
        extra = _extra_phases(poor, al, poor_cell)
    else:
        free = ("a", "b", "c")
        stage_names = ("a", "b", "c")
        extra = _extra_phases(poor, al, poor_cell, refine_poor_cell=False)
    init = _fit_initial(inst, rich_cell, poor_cell)
    try:
        init["zero"] = float(res.params["zero"])
    except (KeyError, TypeError):
        pass
    bg_kwargs, bg_smooth = _background_kwargs(
        bg, background_model, background_order)
    ipoly = (INTENSITY_POLY if intensity_poly is None
             else int(intensity_poly))
    return fit_pattern(
        rich, t, y, wavelength=lam, b_iso=0.0, **bg_kwargs,
        background_smooth=bg_smooth,
        weights="poisson", cell_refine=True, intensity_poly=ipoly,
        extra_phases=extra, phase_label="LMFP_rich", free=free,
        initial=init, stages=[stage_names], bounds=CELL_BOUNDS,
        max_nfev=max_nfev, xtol=FIT_XTOL, ftol=FIT_FTOL, gtol=FIT_GTOL)


def _fraction_value(result):
    """安全读取 f_rich；失败返回 NaN（只用于触发判断/CSV 诊断）。"""
    if result is None:
        return float("nan")
    try:
        return float(_fractions(result).f_rich)
    except Exception:                                   # noqa: BLE001
        return float("nan")


def _safe_float(value):
    """诊断列用：转不成数字就给 NaN，不要让溯源信息拖挂整帧。"""
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


def _fit_one(path, rich, poor, al, geom, lam, inst, mask, seed, *,
             max_nfev, npt=NPT, tth_min=TTH_MIN, tth_max=TTH_MAX,
             background_model=None, background_order=None,
             intensity_poly=None, dual_start="auto",
             auto_rwp_guard=AUTO_RWP_GUARD):
    """一帧：读图/积分/背景 + 三相精修 + 计时。

    2026-11-03：只从上一帧种子起步会在两相区卡在“minority 相被 majority
    拉偏”的局部极小（frame 34 实测 Rwp 2.62 / poor_a 10.13；从 CIF 端元
    再起一次是 2.30 / 9.87）。所以默认跑**双起点**，按 `_choose_fit`
    取更好的。

    2026-11-11（用户第 16 条：原位提速）：`dual_start="auto"` 先只跑
    上一帧种子；这一解**严格收敛**就采用，不再白跑 CIF 端元起点——
    81 帧里绝大多数帧都收敛，省掉一半拟合时间。首解没严格收敛
    （两相区常见的 exit flag=False）时仍跑两个起点，保住稳健性。
    2026-11-24：strict success 不等于更好（frame 28 种子 2.473 vs
    CIF 2.416），所以种子 Rwp ≥ 2.45 时也跑第二起点；相变区无条件
    跑第二起点的版本在 81 帧验证中改变了种子链，已否决。见
    `_need_second_start`。
    "always" = 旧的每帧双起点；"off" 只跑种子（对照/调试用）。
    """
    t0 = time.perf_counter()
    t, y, bg, timers = load_frame(
        path, geom, mask, npt=npt, tth_min=tth_min, tth_max=tth_max)

    seed_rich = tuple(float(x) for x in seed["rich"])
    seed_poor = tuple(float(x) for x in seed["poor"])
    cif_rich = tuple(float(x) for x in rich.lattice.abc)
    cif_poor = tuple(float(x) for x in poor.lattice.abc)

    t3 = time.perf_counter()
    res_seed = _fit_once(t, y, bg, rich, poor, al, lam, inst,
                         seed_rich, seed_poor, max_nfev,
                         background_model=background_model,
                         background_order=background_order,
                         intensity_poly=intensity_poly)
    res_cif = None
    cif_is_seed = (_cells_close(seed_rich, cif_rich, 1e-4)
                   and _cells_close(seed_poor, cif_poor, 1e-4))
    f_seed = _fraction_value(res_seed)
    need_second = _need_second_start(res_seed, f_seed, cif_is_seed,
                                     dual_start, auto_rwp_guard)
    if need_second:
        res_cif = _fit_once(t, y, bg, rich, poor, al, lam, inst,
                            cif_rich, cif_poor, max_nfev,
                            background_model=background_model,
                            background_order=background_order,
                            intensity_poly=intensity_poly)
    f_cif = _fraction_value(res_cif)
    res = _choose_fit(res_seed, res_cif, seed)
    timers["fit"] = time.perf_counter() - t3
    timers["total"] = time.perf_counter() - t0
    timers["dual_start"] = int(res_cif is not None)
    timers["start_used"] = (
        "cif" if res_cif is not None and res is res_cif else "seed")
    timers["rwp_seed"] = _safe_float(getattr(res_seed, "rwp", None))
    timers["rwp_cif"] = (_safe_float(getattr(res_cif, "rwp", None))
                         if res_cif is not None else float("nan"))
    timers["success_seed"] = int(bool(res_seed.success))
    timers["success_cif"] = (int(bool(res_cif.success))
                             if res_cif is not None else -1)
    timers["f_rich_seed"] = f_seed
    timers["f_rich_cif"] = f_cif
    return res, timers


def _status(res, f_rich, rich_cell, poor_cell, seed, max_rwp,
            *, check_cells=True):
    """异常判据：高 Rwp/无相信号/晶胞跳变；不收敛但 Rwp 合格 = ok_soft。

    2026-10-28：`least_squares` 的 success=False 只说明优化器退出标志
    （相变段 max_nfev 撞上限），不等于结果不可用。Rwp 和相分数
    都合格时改标 `ok_soft`，把「严格收敛」和「可用」分开报；真正发散
    （高 Rwp/无相信号）仍标异常。2026-11-03：晶胞跳变检查放在
    `not res.success` 之前——两相区 exit flag=False 的帧如果晶胞也跳了，
    应该报 `cell_jump`，不能被 `ok_soft` 盖掉。
    """
    if res is None:
        return "error"
    if not math.isfinite(res.rwp) or res.rwp > max_rwp:
        return f"high_rwp({res.rwp:.1f}%)"
    if not math.isfinite(f_rich):
        return "no_phase_signal"
    # 先判晶胞跳变，再判优化器退出标志：exit flag=False 的两相区帧
    # 如果晶胞也跳了，应该报 cell_jump 而不是被 ok_soft 盖掉。
    if check_cells:
        for got, want, lim in ((rich_cell, seed["rich"], CELL_JUMP_RICH),
                               (poor_cell, seed["poor"], CELL_JUMP_POOR)):
            if any(abs(a - b) > lim for a, b in zip(got, want)):
                return "cell_jump"
    if not res.success:
        return "ok_soft"
    return "ok"


def _row(frame, path, res, f_rich, timers, status, *, usable=False):
    rich_cell = _cell(res) if res is not None else (float("nan"),) * 3
    poor_cell = _cell(res, "LMFP_poor") if res is not None else (
        float("nan"),) * 3
    al_a = (float(res.params.get("Al:a", float("nan")))
            if res is not None else float("nan"))
    if res is not None:
        A_rich, A_poor, A_al, _ = _fractions(res)
        f_esd = _fraction_esd(res, A_rich, A_poor)
    else:
        A_al = f_esd = float("nan")
    weights = {row.label: row.weight_percent
               for row in (getattr(res, "phase_weights", None) or [])} \
        if res is not None else {}
    wt_al = weights.get("Al", float("nan"))
    # wt_rich / wt_poor 只在两个 LMFP 相之间归一化（与 f_rich 同一口径：
    # Al 基片只作参考，不进 LMFP 分母）；wt_al 是含 Al 的全相分数。
    wt_rich = weights.get(getattr(res, "phase_label", None), float("nan")) \
        if res is not None else float("nan")
    wt_poor = weights.get("LMFP_poor", float("nan"))
    lmfp_total = wt_rich + wt_poor
    if math.isfinite(lmfp_total) and lmfp_total > 0:
        wt_rich = 100.0 * wt_rich / lmfp_total
        wt_poor = 100.0 * wt_poor / lmfp_total
    else:
        wt_rich = wt_poor = float("nan")
    esd = res.stderr if res is not None else {}

    def _e(name):
        value = esd.get(name)
        try:
            value = float(value)
        except (TypeError, ValueError):
            return float("nan")
        return value if math.isfinite(value) else float("nan")

    return {
        "frame": frame,
        "file": Path(path).name,
        "status": status,
        "usable": bool(usable),
        "rwp": res.rwp if res is not None else float("nan"),
        "rp": res.rp if res is not None else float("nan"),
        "f_rich": f_rich,
        "f_poor": (1.0 - f_rich if math.isfinite(f_rich)
                   else float("nan")),
        "f_rich_esd": f_esd,
        # 定量 wt%（2026-10-31）：只对晶态相；Al 单列、不参与 LMFP 分母
        "wt_rich": wt_rich,
        "wt_poor": wt_poor,
        "wt_al": wt_al,
        "rich_a": rich_cell[0], "rich_b": rich_cell[1],
        "rich_c": rich_cell[2],
        "rich_a_esd": _e("a"), "rich_b_esd": _e("b"),
        "rich_c_esd": _e("c"),
        "poor_a": poor_cell[0], "poor_b": poor_cell[1],
        "poor_c": poor_cell[2],
        "poor_a_esd": _e("LMFP_poor:a"),
        "poor_b_esd": _e("LMFP_poor:b"),
        "poor_c_esd": _e("LMFP_poor:c"),
        "al_a": al_a,
        "al_ref": A_al,
        # 双起点诊断（2026-11-24）：哪个起点胜出、各自 Rwp/success/f。
        # 老 CSV 没有这些列，读入时按缺省值处理；新批处理写入。
        "dual_start": int(timers.get("dual_start", 0)),
        "start_used": timers.get("start_used", ""),
        "rwp_seed": timers.get("rwp_seed", float("nan")),
        "rwp_cif": timers.get("rwp_cif", float("nan")),
        "success_seed": timers.get("success_seed", -1),
        "success_cif": timers.get("success_cif", -1),
        "f_rich_seed": timers.get("f_rich_seed", float("nan")),
        "f_rich_cif": timers.get("f_rich_cif", float("nan")),
        "t_load_s": timers.get("load", float("nan")),
        "t_integrate_s": timers.get("integrate", float("nan")),
        "t_bg_s": timers.get("bg", float("nan")),
        "t_fit_s": timers.get("fit", float("nan")),
        "t_total_s": timers.get("total", float("nan")),
    }


def write_summary(outdir, rows, mask_on, phase_set=None):
    """把批处理摘要写到 outdir/fit_summary.txt。

    phase_set 给定时按方案的相名写标题与分数说明（通用页面）；
    不给时保持原来的 LMFP 三相措辞（命令行/旧脚本照旧）。
    """
    strict = [r for r in rows if r["status"] == "ok"]
    soft = [r for r in rows if r["status"] == "ok_soft"]
    usable = [r for r in rows if r.get("usable")]
    n = len(rows)
    total = float(np.nansum([r["t_total_s"] for r in rows]))
    means = {k: float(np.nanmean([r[f"t_{k}_s"] for r in rows]))
             for k in ("load", "integrate", "bg", "fit", "total")}
    status = {}
    for r in rows:
        key = r["status"].split("(", 1)[0]
        status[key] = status.get(key, 0) + 1
    # 双起点溯源（2026-11-27）：只统计真正有拟合记录的帧；旧 CSV / 通用
    # 引擎旧版本没有这一列时不要误报成 "0 帧 / seed=N"。
    starts = [str(r.get("start_used") or "").strip() for r in rows]
    start_counts = {}
    for start in starts:
        if start:
            start_counts[start] = start_counts.get(start, 0) + 1
    qc_counts = {}
    qc_bad = []
    for r in rows:
        flag = str(r.get("qc_flag") or "").strip()
        if not flag:
            continue
        qc_counts[flag] = qc_counts.get(flag, 0) + 1
        if flag != "ok":
            qc_bad.append(r.get("frame"))
    if phase_set is not None:
        title = (f"=== {getattr(phase_set, 'name', 'in-situ')} "
                 "in-situ batch ===")
        labels = [p.label for p in phase_set.sample_phases()]
        frac_note = (
            "phase fractions: "
            + ", ".join(f"f_{label}" for label in labels)
            + " = relative scattering intensity; "
            + "/".join(f"wt_{label}" for label in labels)
            + " = Rietveld wt% (crystalline phases only; reference "
            "phases are reported separately).")
    else:
        title = "=== LMFP in-situ three-phase batch ==="
        labels = ["rich", "poor"]
        frac_note = (
            "phase fractions: f_rich = relative scattering intensity; "
            "wt_rich/wt_poor = Rietveld wt% (crystalline phases only; "
            "Al is reported separately and excluded from the LMFP denominator).")
    lines = [
        title,
        f"frames: {n}",
        f"strict ok: {len(strict)}  ok_soft: {len(soft)}  "
        f"others: {n - len(strict) - len(soft)}",
        f"usable: {len(usable)}/{n} (Rwp<=max, finite cells, non-error)",
        "status: " + ", ".join(f"{k}={v}" for k, v in sorted(status.items())),
        ("dual start: "
         + f"{sum(1 for r in rows if int(r.get('dual_start', 0)))} frames"
         + "  (start used: "
         + ", ".join(f"{key}={value}"
                     for key, value in sorted(start_counts.items()))
         + ")") if start_counts else "dual start: not recorded",
        ("frame QC: "
         + ", ".join(f"{key}={value}"
                     for key, value in sorted(qc_counts.items()))
         + (f"  bad frames: {qc_bad[:12]}"
            + (" …" if len(qc_bad) > 12 else "")
            if qc_bad else "")) if qc_counts else "frame QC: not recorded",
        f"mask: {'on' if mask_on else 'off'}",
        f"total: {total:.1f} s  ({total / 60.0:.1f} min)",
        f"mean per frame: {means['total']:.1f} s",
        "mean split: load {load:.2f} s + integrate {integrate:.2f} s"
        " + bg {bg:.2f} s + fit {fit:.2f} s".format(**means),
        f"strict convergence: {100.0 * len(strict) / max(n, 1):.1f}%"
        "  (ok_soft = optimizer exit flag, Rwp/phase fractions still good)",
        f"2x frames estimate: {2 * total / 60.0:.1f} min"
        " (linear; integration and fit both scale with N)",
        frac_note,
    ]
    for label in labels:
        key = f"wt_{label}"
        vals = [float(r.get(key, float("nan"))) for r in rows]
        vals = [v for v in vals if math.isfinite(v)]
        if vals:
            lines.append(f"mean wt% {label}: {float(np.mean(vals)):.2f}")
    path = Path(outdir) / "fit_summary.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path, means, total


# 旧脚本名（测试与命令行沿用）
_write_summary = write_summary


class InSituBatch:
    """一批评分的状态机：种子继承、异常标记、逐帧结果。

    `fit_frame` 是纯计算（可在后台线程调用）：读图、积分、三相精修
    （双起点），把结果追加到 `rows`/`fitted`，并在可用帧上更新下一帧的
    种子；晶胞跳变后连续 2 帧一致时重锁。同一批只能串行调用（GUI 逐帧
    链式跑，不会并发）。
    """

    def __init__(self, *, rich, poor, al, geom, lam, instrument, mask,
                 max_rwp=20.0, first_nfev=FIRST_NFEV,
                 frame_nfev=FRAME_NFEV, npt=NPT,
                 tth_min=TTH_MIN, tth_max=TTH_MAX,
                 background_model=BG_MODEL,
                 background_order=BG_CHEBYSHEV_ORDER,
                 intensity_poly=INTENSITY_POLY,
                 auto_rwp_guard=AUTO_RWP_GUARD):
        self.rich = rich
        self.poor = poor
        self.al = al
        self.geom = dict(geom)
        self.lam = float(lam)
        self.background_model = str(background_model)
        self.background_order = int(background_order)
        self.intensity_poly = int(intensity_poly)
        self.auto_rwp_guard = (None if auto_rwp_guard is None
                               else float(auto_rwp_guard))
        self.instrument = instrument
        self.mask = mask
        self.max_rwp = float(max_rwp)
        self.first_nfev = int(first_nfev)
        self.frame_nfev = int(frame_nfev)
        self.npt = int(npt)
        self.tth_min = float(tth_min)
        self.tth_max = float(tth_max)
        self.seed = {
            "rich": tuple(float(x) for x in rich.lattice.abc),
            "poor": tuple(float(x) for x in poor.lattice.abc),
        }
        self.rows = []
        self.fitted = []
        self.frame_no = 0
        # 新晶胞连续出现 PENDING_FRAMES 帧才接受为种子（两相区重锁）
        self.pending_seed = None
        self.pending_count = 0

    def fit_frame(self, path):
        """跑一帧，返回 row dict（异常也返回 error 行，不抛出）。"""
        self.frame_no += 1
        i = self.frame_no
        path = Path(path)
        res = None
        timers = {}
        status = "error"
        f_rich = float("nan")
        try:
            res, timers = _fit_one(
                path, self.rich, self.poor, self.al, self.geom, self.lam,
                self.instrument, self.mask, self.seed,
                max_nfev=(self.first_nfev if i == 1 else self.frame_nfev),
                npt=self.npt, tth_min=self.tth_min, tth_max=self.tth_max,
                background_model=self.background_model,
                background_order=self.background_order,
                intensity_poly=self.intensity_poly,
                auto_rwp_guard=self.auto_rwp_guard)
            _a, _p, _al, f_rich = _fractions(res)
            rich_cell = _cell(res)
            poor_cell = _cell(res, "LMFP_poor")
            status = _status(res, f_rich, rich_cell, poor_cell, self.seed,
                             self.max_rwp, check_cells=(i > 1))
        except Exception as err:                       # noqa: BLE001
            f_rich = float("nan")
            status = f"error: {type(err).__name__}: {err}"
        rich_cell = _cell(res) if res is not None else (
            float("nan"),) * 3
        poor_cell = _cell(res, "LMFP_poor") if res is not None else (
            float("nan"),) * 3
        finite_cells = all(math.isfinite(x)
                           for x in rich_cell + poor_cell)
        cell_ok = (i == 1) or (
            all(abs(a - b) <= CELL_JUMP_RICH
                for a, b in zip(rich_cell, self.seed["rich"]))
            and all(abs(a - b) <= CELL_JUMP_POOR
                    for a, b in zip(poor_cell, self.seed["poor"])))
        usable = (res is not None and finite_cells
                  and math.isfinite(res.rwp)
                  and res.rwp <= self.max_rwp
                  and not status.startswith("error")
                  and not status.startswith("high_rwp")
                  and status != "no_phase_signal")
        row = _row(i, path, res, f_rich, timers, status, usable=usable)
        self.rows.append(row)
        # 种子更新：晶胞正常就立刻接；跳变后若连续 PENDING_FRAMES 帧
        # 都落在同一个新晶胞，也接受——避免两相区一跳就永远用旧种子。
        if usable:
            new_seed = {"rich": rich_cell, "poor": poor_cell}
            if cell_ok:
                self.seed = new_seed
                self.pending_seed = None
                self.pending_count = 0
            else:
                if (self.pending_seed is not None
                        and _cells_close(rich_cell,
                                         self.pending_seed["rich"],
                                         PENDING_CELL_TOL)
                        and _cells_close(poor_cell,
                                         self.pending_seed["poor"],
                                         PENDING_CELL_TOL)):
                    self.pending_count += 1
                else:
                    self.pending_seed = new_seed
                    self.pending_count = 1
                if self.pending_count >= PENDING_FRAMES:
                    self.seed = new_seed
                    self.pending_seed = None
                    self.pending_count = 0
        if (res is not None and math.isfinite(f_rich)
                and not status.startswith("error")):
            self.fitted.append((i, path, res, f_rich, status))
        return row


def prepare_setup(config_name="lmfp1_lab6", *, rich_path=None, poor_path=None,
                  al_path=None, mask_path=None, lab6_tif=None,
                  lab6_cif=None, max_rwp=20.0,
                  first_nfev=FIRST_NFEV, frame_nfev=FRAME_NFEV,
                  npt=NPT, tth_min=TTH_MIN, tth_max=TTH_MAX,
                  background_model=BG_MODEL,
                  background_order=BG_CHEBYSHEV_ORDER,
                  intensity_poly=INTENSITY_POLY,
                  auto_rwp_guard=AUTO_RWP_GUARD):
    """旧 LMFP 引擎的准备步骤：读结构、定仪器、读 mask，返回 InSituBatch。

    2026-11-27 起 GUI [原位] 工作台走通用引擎（`insitu_generic`），
    本函数留给命令行/旧脚本与金标准对照。

    lab6_tif 是用户的 LaB₆ 标样帧（打包后仓库样例不带）；None 时退回
    仓库里的 `data/lab6-00024.tif`，没有就报错。这一步含拟合（数秒），
    GUI 要放在后台线程跑。
    """
    geom = dict(get_config(config_name)["geometry"])
    lam = geom["wavelength_m"] * 1e10
    rich = load_structure(str(rich_path or DEFAULT_RICH))
    poor = load_structure(str(poor_path or DEFAULT_POOR))
    al = load_structure(str(al_path or DEFAULT_AL))
    inst = _instrument(geom, lam, lab6_tif=lab6_tif, lab6_cif=lab6_cif)
    if inst is None:
        raise RuntimeError("没有 LaB₆ 标样图，无法固定仪器峰形")
    mask = None
    if mask_path:
        mask = load_mask(Path(mask_path).expanduser())
    return InSituBatch(
        rich=rich, poor=poor, al=al, geom=geom, lam=lam,
        instrument=inst, mask=mask, max_rwp=max_rwp,
        first_nfev=first_nfev, frame_nfev=frame_nfev,
        npt=npt, tth_min=tth_min, tth_max=tth_max,
        background_model=background_model, background_order=background_order,
        intensity_poly=intensity_poly, auto_rwp_guard=auto_rwp_guard)
