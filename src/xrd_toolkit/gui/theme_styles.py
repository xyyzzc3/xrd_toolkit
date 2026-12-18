"""内置渐变主题风格（2026-12-18）：森林 / 海洋 / 晚霞 / 极光。

所有背景都是程序用 QPainter 画出来的渐变 + 柔光（不引用任何外部图片或
版权素材），配色由 `photo_theme.derive_seed_tokens` 从各自主色派生，
和照片派生配色共用同一套对比度护栏。风格与明暗正交：
  * 主题（跟随系统 / 日间 / 夜间）决定明暗版本；
  * 主题风格（默认 / 森林 / 海洋 / 晚霞 / 极光）决定色相与渐变背景；
  * 有背景照片时照片作背景（覆盖渐变）；「界面配色跟随照片」开启时
    配色由照片派生，否则用当前风格配色。
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap, QRadialGradient

from xrd_toolkit.gui import photo_theme, theme

STYLES = {
    "default": {
        "label": "默认（品牌蓝）",
    },
    "forest": {
        "label": "森林",
        "hue": 145.0, "atmos": 0.55,
        "light": ("#eef8f1", "#c8e8d3", "#8acfa4", "#3f9b73"),
        "dark": ("#0d1a14", "#133023", "#1b4a35", "#2f6f52"),
    },
    "ocean": {
        "label": "海洋",
        "hue": 202.0, "atmos": 0.55,
        "light": ("#eaf6fb", "#b8e0f3", "#6fc1de", "#2a86ad"),
        "dark": ("#071722", "#0c2c3e", "#124862", "#1e6f8e"),
    },
    "sunset": {
        "label": "晚霞",
        "hue": 15.0, "atmos": 0.55,
        "light": ("#fff4ec", "#ffd6b8", "#f59876", "#b85a78"),
        "dark": ("#1b0f1b", "#3a1830", "#6e2a43", "#a9464c"),
    },
    "aurora": {
        "label": "极光",
        "hue": 255.0, "atmos": 0.50,
        "light": ("#eef3ff", "#c7d8ff", "#9adbe6", "#8178e0"),
        "dark": ("#0a0f1d", "#14203e", "#1d3b5e", "#3a4f96"),
    },
}
STYLE_ORDER = ("default", "forest", "ocean", "sunset", "aurora")

_TOKEN_CACHE: dict = {}
_PIX_CACHE: dict = {}


def is_style(name: str) -> bool:
    return name in STYLES


def style_label(name: str) -> str:
    return STYLES.get(name, STYLES["default"])["label"]


def style_tokens(name: str) -> dict:
    """返回 {"light": dict, "dark": dict}；默认风格返回基础日/夜令牌。"""
    name = name if name in STYLES else "default"
    if name == "default":
        return {"light": theme.LIGHT_TOKENS, "dark": theme.DARK_TOKENS}
    cached = _TOKEN_CACHE.get(name)
    if cached is not None:
        return cached
    spec = STYLES[name]
    pair = photo_theme.derive_seed_tokens(
        spec["hue"], spec.get("atmos", 0.5))
    _TOKEN_CACHE[name] = pair
    return pair


def style_pixmap(name: str, mode: str = "light") -> QPixmap:
    """程序生成的渐变背景图（640×480，cover 缩放）；默认风格返回空图。"""
    name = name if name in STYLES else "default"
    if name == "default":
        return QPixmap()
    mode = "dark" if mode == "dark" else "light"
    key = (name, mode)
    cached = _PIX_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached
    w, h = 640, 480
    pm = QPixmap(w, h)
    painter = QPainter(pm)
    try:
        stops = STYLES[name][mode]
        grad = QLinearGradient(0.0, 0.0, float(w), float(h))
        for pos, col in zip((0.0, 0.32, 0.68, 1.0), stops):
            grad.setColorAt(pos, QColor(col))
        painter.fillRect(QRectF(0, 0, w, h), grad)
        # 两团柔光：让毯面有层次，毛玻璃透出来不死板
        alpha = 70 if mode == "light" else 46
        c_hi = QColor(stops[2])
        c_hi.setAlpha(alpha)
        c_hi_end = QColor(c_hi)
        c_hi_end.setAlpha(0)
        rg = QRadialGradient(QPointF(w * 0.78, h * 0.22), w * 0.58)
        rg.setColorAt(0.0, c_hi)
        rg.setColorAt(1.0, c_hi_end)
        painter.fillRect(QRectF(0, 0, w, h), rg)
        c_lo = QColor(stops[-1])
        c_lo.setAlpha(max(25, alpha // 2))
        c_lo_end = QColor(c_lo)
        c_lo_end.setAlpha(0)
        rg2 = QRadialGradient(QPointF(w * 0.16, h * 0.86), w * 0.52)
        rg2.setColorAt(0.0, c_lo)
        rg2.setColorAt(1.0, c_lo_end)
        painter.fillRect(QRectF(0, 0, w, h), rg2)
    finally:
        painter.end()
    _PIX_CACHE[key] = pm
    return pm
