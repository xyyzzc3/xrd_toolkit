"""单峰峰形拟合（2026-10-23）：Gaussian / Lorentzian / pseudo-Voigt /
split-Pearson VII。

与 `fit.py` 的全谱拟合分工不同：这里只取一根峰附近的一小段数据，
用"局部线性背景 + 一个峰"做非线性最小二乘，回答"这根峰的峰位、
FWHM、线型、面积是多少"。全谱拟合仍用 GSAS 口径的伪 Voigt。

线型约定（x、c、FWHM 都用度，峰高在中心处为 1）：

* Gaussian     exp(−4ln2·z²)，z = 2(x−c)/Γ
* Lorentzian   1/(1+4z²)
* pseudo-Voigt η·L + (1−η)·G（η=0/1 即 Gaussian/Lorentzian）
* Pearson VII [1 + (2z)²(2^(1/m)−1)]^(−m)（m=1 → Lorentzian，
  m→∞ → Gaussian；FWHM = Γ）
* split-Pearson VII：左右各用自己的 Γ（Γₗ/Γᵣ 可以不同），m 共用

面积由拟合曲线在窗口内数值积分得到（不做解析归一）。
"""
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import least_squares

SHAPES = ("gaussian", "lorentzian", "pseudovoigt", "split_pearson7")
LAM_K1 = 1.5406
LAM_K2 = 1.54439
# FWHM 拟合上限（度）：薄膜/纳米晶的宽峰常见 0.6–1.5°，旧的固定 0.6°
# 会把宽峰截在边界上。
_MAX_FWHM = 2.0


def kalpha2_sep_deg(tth, lam1=LAM_K1, lam2=LAM_K2):
    """Kα2 相对 Kα1 在同一反射上的 2θ 差（度）。"""
    theta = np.radians(np.asarray(tth, dtype=float) / 2.0)
    return (2.0 * np.tan(theta) * (float(lam2) - float(lam1))
            / float(lam1) * 180.0 / np.pi)


def gaussian(x, center, fwhm):
    z = 2.0 * (np.asarray(x, float) - center) / fwhm
    return np.exp(-np.log(2.0) * z * z)


def lorentzian(x, center, fwhm):
    z = 2.0 * (np.asarray(x, float) - center) / fwhm
    return 1.0 / (1.0 + z * z)


def pseudo_voigt(x, center, fwhm, eta):
    return eta * lorentzian(x, center, fwhm) + \
        (1.0 - eta) * gaussian(x, center, fwhm)


def pearson7(x, center, fwhm, m):
    z = 2.0 * (np.asarray(x, float) - center) / fwhm
    return (1.0 + z * z * (2.0 ** (1.0 / m) - 1.0)) ** (-m)


def split_pearson7(x, center, fwhm_left, fwhm_right, m):
    x = np.asarray(x, float)
    fw = np.where(x < center, fwhm_left, fwhm_right)
    z = 2.0 * (x - center) / fw
    return (1.0 + z * z * (2.0 ** (1.0 / m) - 1.0)) ** (-m)


def fit_joint_peaks(tth, intensity, centers, *, shape="pseudovoigt",
                    half_window=0.12, background="linear",
                    kalpha2_ratio=0.0,
                    kalpha2_lam=(LAM_K1, LAM_K2), weights=None):
    """在同一窗口内**联合**拟合多根重叠峰（共享背景、共享 η）。

    与 `fit_single_peak` 的分工：单峰拟合适合孤立峰；这里适合峰距小于
    峰宽、单峰拟合会把邻居峰当背景的情况。返回与 centers 一一对应的
    `SinglePeakFit` 列表（峰心/峰宽/面积都是联合解）。

    weights=None 保持旧口径（绝对强度残差）；"sqrt" 按 1/√强度 加权
    （弱峰/强峰更均衡，适合衬底强峰上叠一层弱薄膜峰）；"relative" 按
    1/强度 加权；也可以传入与 tth 等长或窗口内等长的权重数组。
    """
    if shape not in ("gaussian", "lorentzian", "pseudovoigt"):
        raise ValueError("联合拟合暂支持 gaussian/lorentzian/pseudovoigt")
    if background not in ("none", "linear", "quadratic"):
        raise ValueError("background 取 none / linear / quadratic")
    ratio = float(kalpha2_ratio or 0.0)
    if ratio < 0.0 or ratio > 1.0:
        raise ValueError("kalpha2_ratio 必须在 0–1 之间")
    if ratio > 0 and (not kalpha2_lam or len(kalpha2_lam) < 2):
        raise ValueError("Kα2 双线需要 (λ1, λ2)")
    centers = sorted(float(c) for c in centers)
    if len(centers) < 2:
        raise ValueError("联合拟合至少需要 2 根峰")
    x_all = np.asarray(tth, dtype=float)
    y_all = np.asarray(intensity, dtype=float)
    lo = centers[0] - float(half_window)
    hi = centers[-1] + float(half_window)
    m = (x_all > lo) & (x_all < hi)
    x, y = x_all[m], y_all[m]
    if len(x) < 8 * len(centers):
        raise ValueError("联合拟合窗口内数据点太少")
    w = np.ones_like(y)
    if weights is None or (isinstance(weights, str)
                           and weights.lower() in ("", "none")):
        pass
    elif isinstance(weights, str):
        key = weights.lower()
        if key == "sqrt":
            w = 1.0 / np.sqrt(np.maximum(y, 1.0))
        elif key == "relative":
            w = 1.0 / np.maximum(y, 1.0)
        else:
            raise ValueError("weights 取 none / sqrt / relative 或权重数组")
    else:
        arr = np.asarray(weights, dtype=float)
        if arr.shape == x_all.shape:
            w = arr[m]
        elif arr.shape == y.shape:
            w = arr
        else:
            raise ValueError("权重数组长度要与 tth 或拟合窗口一致")
        if not np.all(np.isfinite(w)) or np.any(w < 0):
            raise ValueError("权重必须是非负有限数")
    w = w / max(float(np.sqrt(np.mean(w ** 2))), 1e-12)
    ymin = float(np.min(y))
    fw0, amp0 = [], []
    for c in centers:
        fw0.append(min(max(1e-4, float(_initial_fwhm(x, y, c))),
                       _MAX_FWHM * 0.99))
        i = int(np.argmin(np.abs(x - c)))
        amp0.append(max(1e-9, float(y[i]) - ymin))
    n = len(centers)
    nb = {"none": 0, "linear": 1, "quadratic": 2}[background]
    mid = 0.5 * (lo + hi)
    extra0 = [0.5] if shape == "pseudovoigt" else []
    p0 = centers + fw0 + amp0 + extra0 + [ymin] + [0.0] * nb
    lower = ([c - 0.15 for c in centers]
             + [1e-4] * n + [0.0] * n
             + ([0.0] if shape == "pseudovoigt" else [])
             + [-np.inf] * (1 + nb))
    upper = ([c + 0.15 for c in centers]
             + [_MAX_FWHM] * n + [np.inf] * n
             + ([1.0] if shape == "pseudovoigt" else [])
             + [np.inf] * (1 + nb))

    def unpack(q):
        cs = np.asarray(q[:n], dtype=float)
        fws = np.asarray(q[n:2 * n], dtype=float)
        amps = np.asarray(q[2 * n:3 * n], dtype=float)
        k = 3 * n
        eta = float(q[k]) if shape == "pseudovoigt" else np.nan
        if shape == "pseudovoigt":
            k += 1
        bc = np.asarray(q[k:], dtype=float)
        bg = np.zeros_like(x)
        for power, value in enumerate(bc):
            bg += value * (x - mid) ** power
        return cs, fws, amps, eta, bg

    def model(q):
        cs, fws, amps, eta, bg = unpack(q)
        out = bg.copy()
        for c, fw, amp in zip(cs, fws, amps):
            out += _peak_with_kalpha2(
                x, shape, c, fw, np.nan, np.nan, np.nan, eta, amp,
                ratio, kalpha2_lam)
        return out

    fit = least_squares(lambda q: (model(q) - y) * w, p0,
                        bounds=(lower, upper), x_scale="jac",
                        max_nfev=2000, xtol=1e-12, ftol=1e-12, gtol=1e-12)
    cs, fws, amps, eta, bg = unpack(fit.x)
    pred = model(fit.x)
    rwp = float(np.sqrt(np.sum((pred - y) ** 2)
                        / max(np.sum(y ** 2), 1e-12)) * 100.0)
    rwp_w = float(np.sqrt(np.sum(((pred - y) * w) ** 2)
                         / max(np.sum((y * w) ** 2), 1e-12)) * 100.0)
    out = []
    for i, (c, fw, amp) in enumerate(zip(cs, fws, amps)):
        comp = _peak_with_kalpha2(
            x, shape, c, fw, np.nan, np.nan, np.nan, eta, amp,
            ratio, kalpha2_lam)
        out.append(SinglePeakFit(
            shape=shape, center=float(c), fwhm=float(fw),
            eta=float(eta), height=float(amp),
            area=float(np.trapezoid(comp, x)), background=bg,
            rwp=rwp, kalpha2_ratio=ratio,
            params={"joint": True, "kalpha2_ratio": ratio,
                    "weighted_rwp": rwp_w}))
    return out


@dataclass
class SinglePeakFit:
    """单峰拟合结果（局部背景 + 一个峰）。"""

    shape: str
    center: float
    fwhm: float                 # split 线型取 (Γₗ+Γᵣ)/2 的等效值
    fwhm_left: float = float("nan")
    fwhm_right: float = float("nan")
    eta: float = float("nan")   # 仅 pseudo-Voigt
    m: float = float("nan")     # 仅 Pearson VII
    height: float = float("nan")
    area: float = float("nan")
    background: object = None   # np.ndarray，窗口内的局部背景
    rwp: float = float("nan")
    kalpha2_ratio: float = 0.0  # >0 = 同时拟合 Kα2 双线（实验室靶）
    params: dict = field(default_factory=dict)


def _peak_with_kalpha2(x, shape, c, fw, fwl, fwr, m, eta, amp,
                       ratio, kalpha2_lam=(LAM_K1, LAM_K2)):
    """一个峰 + 可选的 Kα2 分量（峰心在 c + ΔKα2）。"""
    out = amp * _shape(x, shape, c, fw, fwl, fwr, m, eta)
    if ratio > 0:
        lam1, lam2 = kalpha2_lam
        c2 = c + float(kalpha2_sep_deg(c, lam1, lam2))
        out = out + ratio * amp * _shape(
            x, shape, c2, fw, fwl, fwr, m, eta)
    return out


def _shape(x, shape, c, fw, fwl, fwr, m, eta):
    if shape == "gaussian":
        return gaussian(x, c, fw)
    if shape == "lorentzian":
        return lorentzian(x, c, fw)
    if shape == "pseudovoigt":
        return pseudo_voigt(x, c, fw, eta)
    if shape == "split_pearson7":
        return split_pearson7(x, c, fwl, fwr, m)
    raise ValueError(f"未知线型：{shape}（可选 {SHAPES}）")


def _initial_fwhm(x, y, c0):
    i = int(np.argmin(np.abs(x - c0)))
    y0 = float(np.min(y))
    h = float(y[i]) - y0
    if h <= 0:
        return 0.02
    half = y0 + 0.5 * h
    # 左右半高宽平均
    left = right = None
    for j in range(i, 0, -1):
        if y[j - 1] <= half <= y[j]:
            left = float(np.interp(half, [y[j], y[j - 1]],
                                   [x[j], x[j - 1]]))
            break
    for j in range(i, len(y) - 1):
        if y[j + 1] <= half <= y[j]:
            right = float(np.interp(half, [y[j], y[j + 1]],
                                    [x[j], x[j + 1]]))
            break
    if left is None or right is None or right <= left:
        return 0.02
    return max(1e-4, right - left)


def fit_single_peak(tth, intensity, center, *, shape="pseudovoigt",
                    half_window=0.12, background="linear",
                    kalpha2_ratio=0.0,
                    kalpha2_lam=(LAM_K1, LAM_K2)):
    """拟合一根峰：局部背景（0/1/2 阶）+ 一个峰。

    参数：
        tth, intensity  完整 1D 数据（自动取 center ± half_window）
        center          初始峰位（度）
        shape           gaussian / lorentzian / pseudovoigt / split_pearson7
        half_window     窗口半宽（度）
        background      "none" / "linear" / "quadratic"
        kalpha2_ratio   >0 时同一根峰再叠一个 Kα2 分量（实验室靶常用
                        0.5；间距由 kalpha2_lam 决定），峰心/峰宽/面积
                        报 Kα1 分量

    返回 `SinglePeakFit`。拟合量是峰高（中心处），面积在窗口内积分。
    """
    if shape not in SHAPES:
        raise ValueError(f"未知线型：{shape}（可选 {SHAPES}）")
    ratio = float(kalpha2_ratio or 0.0)
    if ratio < 0.0 or ratio > 1.0:
        raise ValueError("kalpha2_ratio 必须在 0–1 之间")
    if ratio > 0 and (not kalpha2_lam or len(kalpha2_lam) < 2):
        raise ValueError("Kα2 双线需要 (λ1, λ2)")
    x_all = np.asarray(tth, dtype=float)
    y_all = np.asarray(intensity, dtype=float)
    m = (x_all > center - half_window) & (x_all < center + half_window)
    x, y = x_all[m], y_all[m]
    if len(x) < 8:
        raise ValueError("窗口内数据点太少")
    fw0 = min(max(1e-4, float(_initial_fwhm(x, y, center))),
              _MAX_FWHM * 0.99)
    amp0 = max(float(y.max() - np.min(y)), 1.0e-9)
    nb = {"none": 0, "linear": 1, "quadratic": 2}.get(background)
    if nb is None:
        raise ValueError("background 取 none / linear / quadratic")
    b0 = float(np.min(y))
    # 参数顺序：峰参数 + 背景系数
    if shape in ("gaussian", "lorentzian"):
        p0 = [center, fw0, amp0] + [b0] + [0.0] * nb
        lo = [center - 0.05, 1e-4, 0.0] + [-np.inf] * (1 + nb)
        hi = [center + 0.05, _MAX_FWHM, np.inf] + [np.inf] * (1 + nb)
    elif shape == "pseudovoigt":
        p0 = [center, fw0, 0.5, amp0] + [b0] + [0.0] * nb
        lo = [center - 0.05, 1e-4, 0.0, 0.0] + [-np.inf] * (1 + nb)
        hi = [center + 0.05, _MAX_FWHM, 1.0, np.inf] + [np.inf] * (1 + nb)
    else:                                   # split_pearson7
        p0 = [center, fw0, fw0, 2.0, amp0] + [b0] + [0.0] * nb
        lo = [center - 0.05, 1e-4, 1e-4, 0.3, 0.0] + [-np.inf] * (1 + nb)
        hi = [center + 0.05, _MAX_FWHM, _MAX_FWHM, 30.0, np.inf] + [np.inf] * (1 + nb)

    def unpack(q):
        if shape in ("gaussian", "lorentzian"):
            c, fw, amp = q[:3]
            fwl = fwr = fw
            eta = np.nan
            mm = np.nan
        elif shape == "pseudovoigt":
            c, fw, eta, amp = q[:4]
            fwl = fwr = fw
            mm = np.nan
        else:
            c, fwl, fwr, mm, amp = q[:5]
            fw = 0.5 * (fwl + fwr)
            eta = np.nan
        n_peak = {"gaussian": 3, "lorentzian": 3, "pseudovoigt": 4,
                  "split_pearson7": 5}[shape]
        bc = q[n_peak:]
        bg = np.zeros_like(x)
        for k, val in enumerate(bc):
            bg += val * (x - center) ** k
        return c, fw, fwl, fwr, eta, mm, amp, bg

    def residual(q):
        c, fw, fwl, fwr, eta, mm, amp, bg = unpack(q)
        return bg + _peak_with_kalpha2(
            x, shape, c, fw, fwl, fwr, mm, eta, amp, ratio,
            kalpha2_lam) - y

    out = least_squares(residual, p0, bounds=(lo, hi), x_scale="jac",
                        max_nfev=4000)
    c, fw, fwl, fwr, eta, mm, amp, bg = unpack(out.x)
    model = bg + _peak_with_kalpha2(
        x, shape, c, fw, fwl, fwr, mm, eta, amp, ratio, kalpha2_lam)
    area = float(np.trapezoid(np.maximum(model - bg, 0.0), x))
    rwp = 100.0 * float(np.sqrt(np.sum((model - y) ** 2)
                                / max(np.sum(y ** 2), 1e-30)))
    return SinglePeakFit(
        shape=shape, center=float(c), fwhm=float(fw),
        fwhm_left=float(fwl), fwhm_right=float(fwr),
        eta=float(eta), m=float(mm), height=float(amp), area=area,
        background=bg, rwp=rwp, kalpha2_ratio=ratio,
        params={"center": float(c), "fwhm": float(fw),
                "fwhm_left": float(fwl), "fwhm_right": float(fwr),
                "eta": float(eta), "m": float(mm), "height": float(amp),
                "area": area, "kalpha2_ratio": ratio})
