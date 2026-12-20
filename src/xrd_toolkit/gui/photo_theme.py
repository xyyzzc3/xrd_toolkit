"""从用户背景照片提取主色并派生整套界面配色（2026-12-18）。

原则（用户确认的方案）：
  * 照片决定「色相 / 氛围」，日间 / 夜间（或跟随系统）决定「明暗」；
  * 中性底色只带轻微照片色调，强调色/选中态明显跟照片走；
  * 告警红 / 警告橙等语义色保持稳定；主文字始终柔和、不刺眼；
  * 所有关键前景色自动检查对比度（主文字 ≥ 7、次要文字/强调文字
    ≥ 4.5、按钮白字 ≥ 4.5），不达标就调明度，保证任何照片都能读；
  * 黑白/低饱和照片：中性灰底 + 品牌蓝强调（不硬取噪声色相）；
  * 图表画布保持论文白底（2026-12-18 用户要求：屏上与导出都白底），
    所以不派生 PLOT_* 令牌，也不改数据曲线/色图。

对外：`derive_tokens(average_image)` / `tokens_for_file(path)` 返回
`{"light": dict, "dark": dict}`，键集与 `gui.theme.LIGHT_TOKENS /
DARK_TOKENS` 一致。
"""
from __future__ import annotations

import colorsys
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize
from PySide6.QtGui import QImage, QImageReader

from xrd_toolkit.gui import theme

_BRAND_HUE = 214.0          # 默认品牌蓝相，灰度照片回退用
_CACHE: dict = {}
_CACHE_MAX = 8


# ── 颜色小工具 ──────────────────────────────────────────────────
def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(x)))


def _hsl(h_deg: float, s: float, l: float) -> str:
    """HSL（h 度，s/l 0..1）→ #rrggbb。"""
    h = (float(h_deg) % 360.0) / 360.0
    r, g, b = colorsys.hls_to_rgb(h, _clamp(l), _clamp(s))
    return "#" + "".join(f"{int(round(_clamp(v) * 255)):02x}"
                         for v in (r, g, b))


def _hex_rgb(hex_color: str) -> tuple[float, float, float]:
    h = str(hex_color).lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _rgb_to_hls(r: float, g: float, b: float) -> tuple[float, float, float]:
    """返回 (hue 度, lightness 0..1, saturation 0..1)。"""
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360.0, l, s


def _hex_hsl(hex_color: str) -> tuple[float, float, float]:
    return _rgb_to_hls(*_hex_rgb(hex_color))


def _rel_lum_rgb(rgb) -> float:
    def lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(float(x)) for x in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _rel_lum(hex_color: str) -> float:
    return _rel_lum_rgb(_hex_rgb(hex_color))


def contrast_ratio(a: str, b: str) -> float:
    """WCAG 相对对比度（1..21）。"""
    la, lb = _rel_lum(a), _rel_lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _fit_lightness(h: float, s: float, l: float, bg: str,
                   min_ratio: float, *, lighten: bool) -> str:
    """调 HSL 明度直到与 bg 的对比度 ≥ min_ratio（保持色相/饱和）。"""
    cur = _clamp(l)
    step = 0.01 if lighten else -0.01
    for _ in range(101):
        color = _hsl(h, s, cur)
        if contrast_ratio(color, bg) >= min_ratio:
            return color
        nxt = cur + step
        if nxt < 0.0 or nxt > 1.0:
            return _hsl(h, s, _clamp(nxt))
        cur = nxt
    return _hsl(h, s, cur)


def _fit_lightness_multi(h: float, s: float, l: float,
                         bgs: list[str], min_ratio: float, *,
                         lighten: bool) -> str:
    """调明度直到与所有候选背景的对比度都 ≥ min_ratio。"""
    cur = _clamp(l)
    step = 0.01 if lighten else -0.01
    for _ in range(101):
        color = _hsl(h, s, cur)
        if all(contrast_ratio(color, bg) >= min_ratio for bg in bgs):
            return color
        nxt = cur + step
        if nxt < 0.0 or nxt > 1.0:
            return _hsl(h, s, _clamp(nxt))
        cur = nxt
    return _hsl(h, s, cur)


def _fit_semantic(base_hex: str, bgs: list[str], *,
                  lighten: bool) -> str:
    """语义色（告警/危险）在派生底上仍保证 ≥4.5 对比度。"""
    h, l, s = _hex_hsl(base_hex)
    return _fit_lightness_multi(h, s, l, bgs, 4.5, lighten=lighten)


def _hue_dist(a: float, b: float) -> float:
    d = abs((a - b) % 360.0)
    return min(d, 360.0 - d)


# ── 照片取色 ────────────────────────────────────────────────────
def _image_pixels(image: QImage) -> np.ndarray | None:
    if image is None or image.isNull():
        return None
    small = image.scaled(64, 64,
                         __import__("PySide6.QtCore", fromlist=["Qt"])
                         .Qt.AspectRatioMode.KeepAspectRatio,
                         __import__("PySide6.QtCore", fromlist=["Qt"])
                         .Qt.TransformationMode.SmoothTransformation)
    if small.isNull():
        return None
    small = small.convertToFormat(QImage.Format.Format_RGB32)
    w, h = small.width(), small.height()
    bpl = small.bytesPerLine()
    if w <= 0 or h <= 0 or bpl <= 0:
        return None
    buf = np.frombuffer(small.constBits(), dtype=np.uint8,
                        count=bpl * h)
    arr = buf.reshape(h, bpl)[:, :w * 4].reshape(h, w, 4)[:, :, :3]
    # Format_RGB32 在小端机器上字节序为 B,G,R,A
    rgb = arr[:, :, ::-1].astype(np.float64) / 255.0
    return rgb.reshape(-1, 3)


def _kmeans(pixels: np.ndarray, k: int = 4):
    """确定性 k-means（固定随机种子），返回 centers, counts。"""
    n = len(pixels)
    k = min(k, n)
    rng = np.random.default_rng(20261218)
    centers = [pixels[int(np.argmin(
        ((pixels - pixels.mean(axis=0)) ** 2).sum(axis=1)))].copy()]
    # 若最接近均值的点就是均值附近，用第一个像素兜底
    d = ((pixels - centers[0]) ** 2).sum(axis=1)
    if d.sum() <= 1e-12:
        return np.array([pixels.mean(axis=0)]), np.array([n])
    for _ in range(1, k):
        probs = d / d.sum()
        idx = int(rng.choice(n, p=probs))
        centers.append(pixels[idx].copy())
        d = np.minimum(d, ((pixels - centers[-1]) ** 2).sum(axis=1))
    centers_arr = np.asarray(centers)
    labels = np.zeros(n, dtype=np.int64)
    for _ in range(12):
        dist = ((pixels[:, None, :] - centers_arr[None, :, :]) ** 2).sum(axis=2)
        labels = np.argmin(dist, axis=1)
        for j in range(len(centers_arr)):
            mask = labels == j
            if mask.any():
                centers_arr[j] = pixels[mask].mean(axis=0)
    counts = np.bincount(labels, minlength=len(centers_arr))
    return centers_arr, counts


def _extract_colors(pixels: np.ndarray) -> dict:
    """从像素数组提取主色/辅助色/氛围饱和度。"""
    centers, counts = _kmeans(pixels, 4)
    total = float(counts.sum()) or 1.0
    clusters = []
    for center, count in zip(centers, counts):
        if count <= 0:
            continue
        r, g, b = (float(x) for x in center)
        h, l, s = _rgb_to_hls(r, g, b)
        clusters.append({
            "h": h, "l": l, "s": s, "w": count / total,
            "rgb": (r, g, b),
        })
    if not clusters:
        return {"gray": True, "primary_h": _BRAND_HUE, "atmos": 0.0,
                "secondary_h": _BRAND_HUE}
    # 彩色簇得分：面积 × 饱和度权重（灰背景上的小面积彩点也能胜出）
    for c in clusters:
        c["score"] = c["w"] * (0.04 + 0.96 * (c["s"] ** 1.3))
    ordered = sorted(clusters, key=lambda c: c["score"], reverse=True)
    primary = ordered[0]
    secondary = next(
        (c for c in ordered[1:]
         if _hue_dist(c["h"], primary["h"]) > 25.0 and c["s"] > 0.10),
        ordered[1] if len(ordered) > 1 else primary)
    # 全图平均饱和度（氛围强弱）
    mx = pixels.max(axis=1)
    mn = pixels.min(axis=1)
    mean_s = float(np.mean(np.where(mx > 1e-9, (mx - mn) / np.maximum(mx, 1e-9),
                                    0.0)))
    gray = primary["s"] < 0.06 and mean_s < 0.06
    return {
        "gray": bool(gray),
        "primary_h": float(primary["h"]) if not gray else _BRAND_HUE,
        "secondary_h": float(secondary["h"]) if not gray else _BRAND_HUE,
        "atmos": float(primary["s"]) if not gray else 0.0,
        "mean_s": mean_s,
    }


# ── 令牌派生 ────────────────────────────────────────────────────
def _derive_light(info: dict) -> dict:
    base = theme.LIGHT_TOKENS
    out = dict(base)
    h = info["primary_h"]
    atmos = _clamp(info["atmos"])
    gray = info["gray"]
    tint = 0.02 if gray else _clamp(0.08 + 0.18 * atmos, 0.08, 0.24)

    def n(hue, s_factor, l):
        return _hsl(hue, tint * s_factor, l)

    bg = n(h, 0.9, 0.955)
    surface = n(h, 0.55, 0.988)
    surface_alt = n(h, 0.85, 0.925)
    card = n(h, 0.7, 0.972)
    border = n(h, 0.75, 0.80)
    border_strong = n(h, 0.85, 0.74)
    mdi = n(h, 0.85, 0.935)
    text = _fit_lightness(h, 0.12, 0.13, surface, 7.0, lighten=False)
    muted = _fit_lightness(h, 0.10, 0.36, surface, 4.5, lighten=False)
    section = _fit_lightness(h, 0.12, 0.23, surface, 5.0, lighten=False)
    disabled = n(h, 0.08, 0.62)
    placeholder = n(h, 0.06, 0.55)
    hover = n(h, 0.9, 0.905)
    press = n(h, 0.9, 0.85)
    button_bg = n(h, 0.6, 0.975)
    btn_bg = n(h, 0.9, 0.925)
    btn_hover = n(h, 0.9, 0.885)
    btn_press = n(h, 0.9, 0.84)

    acc_h = info["primary_h"] if not gray else _BRAND_HUE
    acc_s = 0.55 if gray else _clamp(0.38 + 0.30 * atmos, 0.42, 0.60)
    bgs = [bg, surface, surface_alt, card]
    accent = _fit_lightness(acc_h, acc_s, 0.40, "#ffffff", 4.5,
                            lighten=False)
    accent_hover = _fit_lightness(acc_h, acc_s, 0.34, "#ffffff", 4.5,
                                  lighten=False)
    primary_bg = _hsl(acc_h, acc_s, 0.29)
    primary_hover = _hsl(acc_h, acc_s, 0.24)
    primary_press = _hsl(acc_h, acc_s, 0.19)
    accent_soft = _hsl(acc_h, acc_s * 0.35, 0.89)
    accent_text = _fit_lightness_multi(
        acc_h, acc_s, 0.33, bgs + [accent_soft], 4.5, lighten=False)
    select = _hsl(acc_h, acc_s * 0.38, 0.84)
    select_text = _fit_lightness(acc_h, acc_s * 0.45, 0.22, select, 4.5,
                                 lighten=False)
    periodic_match_border = _hsl(acc_h, acc_s * 0.5, 0.70)
    danger = _fit_semantic(base["DANGER"], bgs, lighten=False)
    danger_text = _fit_semantic(base["DANGER_TEXT"], bgs, lighten=False)
    warn = _fit_semantic(base["WARN"], bgs, lighten=False)

    out.update({
        "BG": bg,
        "SURFACE": surface,
        "SURFACE_ALT": surface_alt,
        "CARD_BG": card,
        "BORDER": border,
        "BORDER_STRONG": border_strong,
        "TEXT": text,
        "MUTED": muted,
        "SECTION_TEXT": section,
        "DISABLED": disabled,
        "MDI_BG": mdi,
        "HOVER_BG": hover,
        "PRESS_BG": press,
        "BUTTON_BG": button_bg,
        "BTN_BG": btn_bg,
        "BTN_HOVER": btn_hover,
        "BTN_PRESS": btn_press,
        "PRIMARY_BG": primary_bg,
        "PRIMARY_HOVER": primary_hover,
        "PRIMARY_PRESS": primary_press,
        "PLACEHOLDER": placeholder,
        "ACCENT": accent,
        "ACCENT_HOVER": accent_hover,
        "ACCENT_SOFT": accent_soft,
        "ACCENT_TEXT": accent_text,
        "SELECT": select,
        "SELECT_TEXT": select_text,
        "DANGER": danger,
        "DANGER_TEXT": danger_text,
        "WARN": warn,
        "SELECT_STRONG": accent,
        "INFO": accent_text,
        "PERIODIC_SELECTED_BG": accent,
        "PERIODIC_SELECTED_TEXT": "#ffffff",
        "PERIODIC_MATCH_BG": accent_soft,
        "PERIODIC_MATCH_TEXT": accent_text,
        "PERIODIC_MATCH_BORDER": periodic_match_border,
        "PANEL_BAR_BG": surface_alt,
        "PANEL_BAR_ACTIVE": accent_soft,
        "PANEL_BAR_LINE": border_strong,
        "PANEL_BAR_TEXT": text,
        "PANEL_BAR_HOVER": hover,
        "PANEL_BAR_PRESS": press,
    })
    return out


def _derive_dark(info: dict) -> dict:
    base = theme.DARK_TOKENS
    out = dict(base)
    h = info["primary_h"]
    atmos = _clamp(info["atmos"])
    gray = info["gray"]
    tint = 0.02 if gray else _clamp(0.08 + 0.14 * atmos, 0.08, 0.20)

    def n(hue, s_factor, l):
        return _hsl(hue, tint * s_factor, l)

    bg = n(h, 0.6, 0.125)
    surface = n(h, 0.45, 0.17)
    surface_alt = n(h, 0.45, 0.205)
    card = n(h, 0.5, 0.195)
    border = n(h, 0.5, 0.27)
    border_strong = n(h, 0.5, 0.34)
    mdi = n(h, 0.55, 0.14)
    text = _fit_lightness(h, 0.10, 0.87, surface, 7.0, lighten=True)
    muted = _fit_lightness(h, 0.08, 0.64, surface, 4.5, lighten=True)
    section = _fit_lightness(h, 0.09, 0.73, surface, 5.0, lighten=True)
    disabled = n(h, 0.06, 0.44)
    placeholder = _fit_lightness(h, 0.06, 0.52, surface, 3.0, lighten=True)
    button_bg = n(h, 0.45, 0.19)
    btn_bg = n(h, 0.45, 0.235)
    btn_hover = n(h, 0.45, 0.275)
    btn_press = n(h, 0.45, 0.315)
    hover = n(h, 0.45, 0.24)
    press = n(h, 0.45, 0.29)

    acc_h = info["primary_h"] if not gray else _BRAND_HUE
    acc_s = 0.52 if gray else _clamp(0.36 + 0.28 * atmos, 0.40, 0.58)
    bgs = [bg, surface, surface_alt, card]
    accent = _fit_lightness(acc_h, acc_s, 0.42, "#ffffff", 4.5,
                            lighten=False)
    accent_hover = _fit_lightness(acc_h, acc_s, 0.48, "#ffffff", 4.5,
                                  lighten=False)
    primary_bg = _hsl(acc_h, acc_s, 0.39)
    primary_hover = _hsl(acc_h, acc_s, 0.35)
    primary_press = _hsl(acc_h, acc_s, 0.31)
    accent_soft = _hsl(acc_h, min(0.45, acc_s * 0.55), 0.24)
    accent_text = _fit_lightness_multi(
        acc_h, acc_s, 0.68, bgs + [accent_soft], 4.5, lighten=True)
    select = _hsl(acc_h, acc_s * 0.4, 0.28)
    select_text = _fit_lightness(h, 0.12, 0.89, select, 4.5, lighten=True)
    periodic_match_bg = accent_soft
    periodic_match_border = _hsl(acc_h, acc_s * 0.4, 0.42)
    danger = _fit_semantic(base["DANGER"], bgs, lighten=True)
    danger_text = _fit_semantic(base["DANGER_TEXT"], bgs, lighten=True)
    warn = _fit_semantic(base["WARN"], bgs, lighten=True)

    out.update({
        "BG": bg,
        "SURFACE": surface,
        "SURFACE_ALT": surface_alt,
        "CARD_BG": card,
        "BORDER": border,
        "BORDER_STRONG": border_strong,
        "TEXT": text,
        "MUTED": muted,
        "SECTION_TEXT": section,
        "DISABLED": disabled,
        "MDI_BG": mdi,
        "HOVER_BG": hover,
        "PRESS_BG": press,
        "BUTTON_BG": button_bg,
        "BTN_BG": btn_bg,
        "BTN_HOVER": btn_hover,
        "BTN_PRESS": btn_press,
        "PRIMARY_BG": primary_bg,
        "PRIMARY_HOVER": primary_hover,
        "PRIMARY_PRESS": primary_press,
        "PLACEHOLDER": placeholder,
        "PRIMARY_DISABLED_BG": n(h, 0.4, 0.26),
        "PRIMARY_DISABLED_TEXT": n(h, 0.06, 0.55),
        "ACCENT": accent,
        "ACCENT_HOVER": accent_hover,
        "ACCENT_SOFT": accent_soft,
        "ACCENT_TEXT": accent_text,
        "SELECT": select,
        "SELECT_TEXT": select_text,
        "DANGER": danger,
        "DANGER_TEXT": danger_text,
        "WARN": warn,
        "SELECT_STRONG": accent,
        "INFO": accent_text,
        "PERIODIC_SELECTED_BG": accent,
        "PERIODIC_SELECTED_TEXT": "#ffffff",
        "PERIODIC_MATCH_BG": periodic_match_bg,
        "PERIODIC_MATCH_TEXT": accent_text,
        "PERIODIC_MATCH_BORDER": periodic_match_border,
        "PANEL_BAR_BG": surface,
        "PANEL_BAR_ACTIVE": accent_soft,
        "PANEL_BAR_LINE": border_strong,
        "PANEL_BAR_TEXT": text,
        "PANEL_BAR_HOVER": hover,
        "PANEL_BAR_PRESS": press,
    })
    return out


def derive_tokens(image: QImage | None) -> dict | None:
    """从一张 QImage 派生 {light, dark} 两套完整令牌；无效图返回 None。"""
    pixels = _image_pixels(image)
    if pixels is None or len(pixels) == 0:
        return None
    info = _extract_colors(pixels)
    return {"light": _derive_light(info), "dark": _derive_dark(info)}


def derive_seed_tokens(primary_h: float, atmos: float = 0.5,
                       *, gray: bool = False) -> dict:
    """按给定主色相/氛围强度直接派生 {light, dark} 令牌（内置主题用）。"""
    info = {
        "gray": bool(gray),
        "primary_h": float(primary_h),
        "secondary_h": float(primary_h),
        "atmos": float(atmos),
        "mean_s": float(atmos),
    }
    return {"light": _derive_light(info), "dark": _derive_dark(info)}


def _read_image(path: Path) -> QImage | None:
    try:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid() and max(size.width(), size.height()) > 256:
            scale = 256.0 / float(max(size.width(), size.height()))
            reader.setScaledSize(QSize(max(1, int(size.width() * scale)),
                                       max(1, int(size.height() * scale))))
        image = reader.read()
    except Exception:                                  # noqa: BLE001
        return None
    return image if not image.isNull() else None


def tokens_for_file(path: str | Path) -> dict | None:
    """按文件（带 mtime+size 缓存）派生令牌；读不出/损坏返回 None。"""
    p = Path(path)
    try:
        stat = p.stat()
    except OSError:
        return None
    key = (str(p), stat.st_mtime_ns, stat.st_size)
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    image = _read_image(p)
    if image is None:
        return None
    pair = derive_tokens(image)
    if pair is not None:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = pair
    return pair
