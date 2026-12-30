"""GUI 主题：日间 / 夜间两套令牌 + 即时切换（2026-12-17）。

2026-11-27 曾定「只做浅色、不做深色」；2026-12-17 用户改定：
先做日间 + 夜间（默认跟随系统，可手动选日间/夜间，切换即时生效），
之后再做用户背景照片模式。

结构：
  * 令牌表 `LIGHT_TOKENS` / `DARK_TOKENS` 是唯一颜色来源；模块级常量
    （BG/SURFACE/...）保留为日间值，兼容旧代码与现有测试只读引用；
  * `build_palette(mode)` / `build_stylesheet(mode)` 按令牌生成；
  * 控件样式走 `style(widget, 模板)` / `hint(widget)` / `tone(widget, …)`：
    模板（或 callable）挂在控件属性上，换主题时遍历所有控件重新套，
    因此不需要重启；
  * 图表由 simulation.plot_style 的显示层负责（屏上跟随、导出保持白底）；
  * 选择存 `ui_state.json` 的 `theme.mode`（system/light/dark）。
"""
from __future__ import annotations

import math
import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor, QFont, QIcon, QLinearGradient, QPainter, QPalette, QPen,
    QPixmap, QPolygonF)
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QLabel, QMdiArea, QMdiSubWindow,
    QPushButton, QVBoxLayout, QWidget)

# ── 令牌表 ────────────────────────────────────────────────────────
LIGHT_TOKENS = {
    "BG": "#f4f6f9",            # 窗口底色
    "SURFACE": "#ffffff",       # 内容/输入底色
    "SURFACE_ALT": "#eef2f7",   # 表头、交替行、MDI 工作区
    "CARD_BG": "#f7f9fb",       # 参数坞卡片底
    "BORDER": "#c3cfdc",        # 普通分隔
    "BORDER_STRONG": "#b3c1d0",  # 区域分界（工作台框、splitter、面板标题栏）
    "TEXT": "#1c2733",
    "MUTED": "#5b6773",
    "SECTION_TEXT": "#33424f",
    "ACCENT": "#1d5496",
    "ACCENT_HOVER": "#17447c",
    "ACCENT_SOFT": "#dce8f7",
    "ACCENT_TEXT": "#1d5496",   # 强调色文字（选中页签/徽标/提示）
    "SELECT": "#cfe0f5",
    "SELECT_TEXT": "#12365f",
    "DANGER": "#a93226",
    "DANGER_TEXT": "#c0392b",
    "DANGER_SOFT": "#fdf0ee",
    "DANGER_BORDER": "#e3b7b1",
    "WARN": "#9c5c00",
    "INFO": "#1f5fa8",
    "DISABLED": "#9aa4ae",
    "MDI_BG": "#eef2f7",
    "HOVER_BG": "#e6edf6",
    "PRESS_BG": "#cfdff2",
    "BUTTON_BG": "#f7f9fc",
    # 2026-12-21 按钮层级（方案 A）：常用次要按钮加深浅底，
    # 主操作独立用更深的主蓝，不改动 ACCENT（仍用于选中/强调线条）。
    "BTN_BG": "#e9eff6",
    "BTN_HOVER": "#dce6f2",
    "BTN_PRESS": "#cfdff2",
    "PRIMARY_BG": "#17457d",
    "PRIMARY_HOVER": "#123966",
    "PRIMARY_PRESS": "#0e2f55",
    "ON_ACCENT": "#ffffff",
    "PRIMARY_DISABLED_BG": "#b8c6d6",
    "PRIMARY_DISABLED_TEXT": "#f2f5f8",
    "PLACEHOLDER": "#888888",
    "CLOSE_HOVER": "#d64545",
    "SELECT_STRONG": "#2f6fd0",
    "PERIODIC_SELECTED_BG": "#2f6fd0",
    "PERIODIC_SELECTED_TEXT": "#ffffff",
    "PERIODIC_MATCH_BG": "#dce9fb",
    "PERIODIC_MATCH_TEXT": "#1f4f9a",
    "PERIODIC_MATCH_BORDER": "#7aa7e8",
    # 面板自绘标题栏
    "PANEL_BAR_BG": "#eef2f7",
    "PANEL_BAR_ACTIVE": "#dce8f7",
    "PANEL_BAR_LINE": "#b3c1d0",
    "PANEL_BAR_TEXT": "#1c2733",
    "PANEL_BAR_HOVER": "#e6edf6",
    "PANEL_BAR_PRESS": "#cfdff2",
    "PANEL_BAR_CLOSE_HOVER": "#d64545",
}

# 夜间主题（2026-12-18 柔和化）：PyCharm 新 UI 风格的中性炭灰
DARK_TOKENS = {
    # 2026-12-18：按用户反馈调柔和——参考 PyCharm 新 UI 深色：
    # 窗口 #1E1F22 / 面板 #2B2D30 / 卡片 #2F3236 / 边框 #3D4045；
    # 文字 #DFE1E5（不刺眼的白）与 #9DA1A9；强调蓝/告警色降饱和。
    "BG": "#1e1f22",
    "SURFACE": "#2b2d30",
    "SURFACE_ALT": "#313438",
    "CARD_BG": "#2f3236",
    "BORDER": "#3d4045",
    "BORDER_STRONG": "#4b4e54",
    "TEXT": "#dfe1e5",
    "MUTED": "#9da1a9",
    "SECTION_TEXT": "#b8bcc4",
    "ACCENT": "#3f6ea6",
    "ACCENT_HOVER": "#4676ae",
    "ACCENT_SOFT": "#2b3a4d",
    "ACCENT_TEXT": "#9ec0e8",
    "SELECT": "#2f4059",
    "SELECT_TEXT": "#e4e8ee",
    "DANGER": "#dc8b86",
    "DANGER_TEXT": "#dc8b86",
    "DANGER_SOFT": "#382b2b",
    "DANGER_BORDER": "#654040",
    "WARN": "#cfa35e",
    "INFO": "#86afe0",
    "DISABLED": "#666a72",
    "MDI_BG": "#232529",
    "HOVER_BG": "#33363a",
    "PRESS_BG": "#3c4045",
    "BUTTON_BG": "#2f3236",
    # 夜间“加深”不往黑里压：次要按钮比 SURFACE 略亮一档 +
    # 更强边框，主操作主蓝提高饱和度/对比。
    "BTN_BG": "#34383e",
    "BTN_HOVER": "#3d4249",
    "BTN_PRESS": "#464c54",
    "PRIMARY_BG": "#356193",
    "PRIMARY_HOVER": "#2f5685",
    "PRIMARY_PRESS": "#294a74",
    "ON_ACCENT": "#ffffff",
    "PRIMARY_DISABLED_BG": "#3a3d42",
    "PRIMARY_DISABLED_TEXT": "#858a92",
    "PLACEHOLDER": "#7d828b",
    "CLOSE_HOVER": "#b85a58",
    "SELECT_STRONG": "#3f6ea6",
    "PERIODIC_SELECTED_BG": "#3f6ea6",
    "PERIODIC_SELECTED_TEXT": "#f0f2f5",
    "PERIODIC_MATCH_BG": "#303c4b",
    "PERIODIC_MATCH_TEXT": "#cfd5de",
    "PERIODIC_MATCH_BORDER": "#51657c",
    "PANEL_BAR_BG": "#2b2d30",
    "PANEL_BAR_ACTIVE": "#2f3d50",
    "PANEL_BAR_LINE": "#4b4e54",
    "PANEL_BAR_TEXT": "#dfe1e5",
    "PANEL_BAR_HOVER": "#33363a",
    "PANEL_BAR_PRESS": "#3c4045",
    "PANEL_BAR_CLOSE_HOVER": "#b85a58",
}

# 兼容旧代码/测试的日间常量（导入期快照，只读用途；动态取色一律走 tokens()）
BG = LIGHT_TOKENS["BG"]
SURFACE = LIGHT_TOKENS["SURFACE"]
SURFACE_ALT = LIGHT_TOKENS["SURFACE_ALT"]
CARD_BG = LIGHT_TOKENS["CARD_BG"]
BORDER = LIGHT_TOKENS["BORDER"]
BORDER_STRONG = LIGHT_TOKENS["BORDER_STRONG"]
TEXT = LIGHT_TOKENS["TEXT"]
MUTED = LIGHT_TOKENS["MUTED"]
SECTION_TEXT = LIGHT_TOKENS["SECTION_TEXT"]
ACCENT = LIGHT_TOKENS["ACCENT"]
ACCENT_HOVER = LIGHT_TOKENS["ACCENT_HOVER"]
ACCENT_SOFT = LIGHT_TOKENS["ACCENT_SOFT"]
SELECT = LIGHT_TOKENS["SELECT"]
SELECT_TEXT = LIGHT_TOKENS["SELECT_TEXT"]
DANGER = LIGHT_TOKENS["DANGER"]
DANGER_SOFT = LIGHT_TOKENS["DANGER_SOFT"]
DISABLED = LIGHT_TOKENS["DISABLED"]
MDI_BG = LIGHT_TOKENS["MDI_BG"]

# ── 跨平台统一 UI 字体 ─────────────────────────────────────────
# Windows 的默认 UI 字体（Segoe UI）与 macOS 系统字体不同，而且 QSS 里
# 用 pt 时 Windows(96dpi) 与 macOS(72dpi) 换算出的像素相差约 1/3，
# 导致两边控件高度/字宽/换行不一致。这里统一用「固定像素字号 + 固定
# 跨平台字体族列表」：Arial 两边都有（西文/数字），中文按平台回退到
# 微软雅黑 / 苹方，布局比例一致。
UI_FONT_FAMILIES = (
    "Arial",
    "Microsoft YaHei UI",
    "Microsoft YaHei",
    "PingFang SC",
    "Hiragino Sans GB",
    "Noto Sans CJK SC",
    "DejaVu Sans",
)
UI_FONT_PX = 13          # 基准界面字号（像素；与平台 dpi 无关）
UI_HINT_PX = 12          # 灰字说明默认字号（像素）


def ui_font(pixel_size: int = UI_FONT_PX, weight=None) -> QFont:
    """返回跨平台一致的 QFont（固定字体族列表 + 像素字号）。"""
    font = QFont()
    font.setFamilies(list(UI_FONT_FAMILIES))
    font.setPixelSize(max(1, int(pixel_size)))
    if weight is not None:
        try:
            font.setWeight(weight)
        except Exception:                          # noqa: BLE001
            pass
    return font


def _css_font_size(size) -> str:
    """把字号统一成 px（兼容旧代码里传进来的 pt 字符串）。"""
    text = str(size or f"{UI_HINT_PX}px").strip()
    if text.endswith("pt"):
        try:
            px = max(1, round(float(text[:-2]) * 96.0 / 72.0))
            return f"{px}px"
        except (TypeError, ValueError):
            return f"{UI_HINT_PX}px"
    return text


# 灰色说明文字模板；`HINT_CSS` 是日间渲染结果（旧测试按它比对，保持字面一致）
HINT_TEMPLATE = "color: {MUTED}; font-size: 12px;"
HINT_CSS = HINT_TEMPLATE.format(**LIGHT_TOKENS)

# 兼容旧引用（现在统一改用 UI_FONT_PX 像素字号）
_MIN_POINT_SIZE = 9.5

_PREFS = ("system", "light", "dark")
_preference = "system"
_active_mode: str | None = None
_listener_installed = False
# 照片派生配色覆盖（None = 用内置日/夜令牌）
_photo_light: dict | None = None
_photo_dark: dict | None = None
# 原生窗口标题栏外观（macOS 小窗/非全屏时顶部系统标题栏）：
# _native_forced = "light"/"dark" 表示我们主动 setColorScheme 强制过；
# None = 未强制（跟随系统；不再读被自己强制后的 colorScheme）
_native_forced: str | None = None
_in_apply = False
_ignore_scheme_signal = False


# ── 主题状态与持久化 ────────────────────────────────────────────
def normalize_preference(value) -> str:
    return value if value in _PREFS else "system"


def load_preference() -> str:
    """从 ui_state.json 读 theme.mode（缺失/损坏 → system）。"""
    try:
        from xrd_toolkit.gui import ui_state
        section = ui_state.load_state().get("theme")
        if isinstance(section, dict):
            return normalize_preference(section.get("mode"))
    except Exception:                                  # noqa: BLE001
        pass
    return "system"


def save_preference(pref: str) -> None:
    """写回 ui_state.json 的 theme 一节（失败静默，不挡住界面）。"""
    try:
        from xrd_toolkit.gui import ui_state
        ui_state.update_section("theme", {"mode": normalize_preference(pref)})
    except Exception:                                  # noqa: BLE001
        pass


def preference() -> str:
    return _preference


def _system_is_dark(app=None) -> bool:
    """系统是否深色；读不到/离屏 Unknown 一律当日间。"""
    try:
        from PySide6.QtGui import QGuiApplication
        app = app or QGuiApplication.instance()
        if app is None:
            return False
        hints = app.styleHints()
        scheme = hints.colorScheme()
        cs = getattr(Qt, "ColorScheme", None)
        if cs is not None:
            if scheme == cs.Dark:
                return True
            if scheme == cs.Light:
                return False
    except Exception:                                  # noqa: BLE001
        pass
    return False


def _style_hints(app=None):
    try:
        from PySide6.QtGui import QGuiApplication
        app = app or QGuiApplication.instance()
        return app.styleHints() if app is not None else None
    except Exception:                                  # noqa: BLE001
        return None


def _release_native_override(app=None) -> None:
    """撤销我们对原生标题栏外观的强制（回到跟随系统）。"""
    global _native_forced, _ignore_scheme_signal
    hints = _style_hints(app)
    if _native_forced is None or hints is None:
        _native_forced = None
        return
    has_unset = hasattr(hints, "unsetColorScheme")
    _ignore_scheme_signal = True
    try:
        if has_unset:
            hints.unsetColorScheme()
    except Exception:                                  # noqa: BLE001
        pass
    finally:
        _native_forced = None
        _ignore_scheme_signal = False


def _apply_native_color_scheme(app=None) -> None:
    """让 macOS/Windows 原生窗口标题栏跟随用户明确选的日/夜主题。

    「跟随系统」时不强制（调用 unsetColorScheme 回到系统外观）；
    「日间/夜间」时强制原生外观，避免系统浅色时小窗顶部留一条白条。
    """
    global _native_forced, _ignore_scheme_signal
    hints = _style_hints(app)
    if hints is None:
        return
    if not (hasattr(hints, "setColorScheme") and hasattr(
            hints, "unsetColorScheme")):
        return
    desired = _native_forced_desired()
    if desired == _native_forced:
        return
    _ignore_scheme_signal = True
    try:
        if desired is None:
            hints.unsetColorScheme()
        else:
            cs = getattr(Qt, "ColorScheme", None)
            if cs is not None:
                hints.setColorScheme(
                    cs.Dark if desired == "dark" else cs.Light)
        _native_forced = desired
    except Exception:                                  # noqa: BLE001
        pass
    finally:
        _ignore_scheme_signal = False


def _native_forced_desired() -> str | None:
    if _preference == "dark":
        return "dark"
    if _preference == "light":
        return "light"
    return None


def reset_native_color_scheme(app=None) -> None:
    """内部/测试收尾：撤销原生标题栏强制并清状态。"""
    global _native_forced
    hints = _style_hints(app)
    _release_native_override(app)
    if hints is not None and hasattr(hints, "unsetColorScheme"):
        try:
            old = _ignore_scheme_signal
            _ignore_scheme_signal = True
            hints.unsetColorScheme()
            _ignore_scheme_signal = old
        except Exception:                              # noqa: BLE001
            pass
    _native_forced = None


def resolve_mode(pref: str | None = None, app=None) -> str:
    pref = normalize_preference(pref if pref is not None else _preference)
    if pref == "dark":
        return "dark"
    if pref == "light":
        return "light"
    # 跟随系统：若之前被我们强制过原生外观，先撤销再读真实系统深浅色
    if _native_forced is not None:
        _release_native_override(app)
    return "dark" if _system_is_dark(app) else "light"


def effective_mode(app=None) -> str:
    if _active_mode in ("light", "dark"):
        return _active_mode
    return resolve_mode(preference(), app)


def tokens(mode: str | None = None) -> dict:
    mode = mode or effective_mode()
    if mode == "dark":
        return _photo_dark if _photo_dark is not None else DARK_TOKENS
    return _photo_light if _photo_light is not None else LIGHT_TOKENS


def photo_theme_active() -> bool:
    """当前是否启用了照片派生配色。"""
    return _photo_light is not None or _photo_dark is not None


def set_photo_tokens(light_tokens: dict | None, dark_tokens: dict | None
                     ) -> bool:
    """设置/清除照片派生令牌；返回是否有变化（不触发重刷界面）。"""
    global _photo_light, _photo_dark
    new_light = dict(light_tokens) if light_tokens is not None else None
    new_dark = dict(dark_tokens) if dark_tokens is not None else None
    changed = (new_light != _photo_light) or (new_dark != _photo_dark)
    _photo_light = new_light
    _photo_dark = new_dark
    return changed


# ── QPalette / QSS ──────────────────────────────────────────────
def build_palette(mode: str | None = None) -> QPalette:
    """按模式生成 QPalette；Fusion 下 MDI 标题栏/选中色都从这里取。"""
    t = tokens(mode)
    palette = QPalette()
    role = QPalette.ColorRole
    group = QPalette.ColorGroup

    palette.setColor(role.Window, QColor(t["BG"]))
    palette.setColor(role.WindowText, QColor(t["TEXT"]))
    palette.setColor(role.Base, QColor(t["SURFACE"]))
    palette.setColor(role.AlternateBase, QColor(t["SURFACE_ALT"]))
    palette.setColor(role.Text, QColor(t["TEXT"]))
    palette.setColor(role.Button, QColor(t["BUTTON_BG"]))
    palette.setColor(role.ButtonText, QColor(t["TEXT"]))
    palette.setColor(role.BrightText, QColor("#ffffff"))
    palette.setColor(role.Highlight, QColor(t["SELECT"]))
    palette.setColor(role.HighlightedText, QColor(t["SELECT_TEXT"]))
    palette.setColor(role.ToolTipBase, QColor(t["SURFACE"]))
    palette.setColor(role.ToolTipText, QColor(t["TEXT"]))
    palette.setColor(role.PlaceholderText, QColor(t["MUTED"]))
    palette.setColor(role.Link, QColor(t["ACCENT_TEXT"]))
    # MDI 标题栏在非活动状态会取 Inactive/Disabled 组；不显式写的话
    # 浅色标题栏上会出现浅灰字（2026-11-28 截图确认）。
    for state in (group.Active, group.Inactive):
        for key in (role.Text, role.WindowText, role.ButtonText):
            palette.setColor(state, key, QColor(t["TEXT"]))
    for key in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(group.Disabled, key, QColor(t["MUTED"]))
    palette.setColor(group.Disabled, role.Base, QColor(t["SURFACE_ALT"]))
    palette.setColor(group.Disabled, role.Button, QColor(t["BUTTON_BG"]))
    palette.setColor(group.Disabled, role.Highlight, QColor(t["HOVER_BG"]))
    palette.setColor(group.Disabled, role.HighlightedText, QColor(t["MUTED"]))
    return palette


def paint_hairline_h(painter: QPainter, x1: float, x2: float, y: float,
                     color: str, alpha: float = 0.5) -> None:
    """水平发丝分隔线：中间略深、两端渐隐（替代一条硬实线）。"""
    if x2 <= x1:
        return
    c0 = QColor(color)
    c0.setAlpha(0)
    cm = QColor(color)
    cm.setAlpha(int(round(max(0.0, min(1.0, alpha)) * 255)))
    grad = QLinearGradient(QPointF(x1, y), QPointF(x2, y))
    grad.setColorAt(0.0, c0)
    grad.setColorAt(0.45, cm)
    grad.setColorAt(0.55, cm)
    grad.setColorAt(1.0, c0)
    painter.save()
    painter.setPen(QPen(grad, 1.0))
    painter.drawLine(QPointF(x1, y), QPointF(x2, y))
    painter.restore()


_SPIN_SVG_CACHE: dict[tuple[str, bool], str] = {}


def _spin_arrow_path(color: str, up: bool) -> str:
    """数字框上下微调的小箭头（按当前主题色生成 SVG 并缓存到系统临时目录）。

    QSS 的 image 需要文件路径；静态资源没法跟着日/夜/照片主题换色，
    所以按令牌色写一个 12×12 的细线折角箭头，主题切换自动取另一份。
    """
    color = str(color).strip()
    key = (color.lower(), bool(up))
    if key in _SPIN_SVG_CACHE:
        return _SPIN_SVG_CACHE[key]
    folder = Path(tempfile.gettempdir()) / "xrd_toolkit_theme_assets"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        name = f"spin_{'up' if up else 'down'}_{color.lstrip('#')}.svg"
        path = folder / name
        if not path.exists():
            pts = "M3 7.6 L6 4.4 L9 7.6" if up else "M3 4.4 L6 7.6 L9 4.4"
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" width="12" '
                'height="12" viewBox="0 0 12 12">'
                f'<path d="{pts}" fill="none" stroke="{color}" '
                'stroke-width="1.7" stroke-linecap="round" '
                'stroke-linejoin="round"/></svg>')
            path.write_text(svg, encoding="utf-8")
        url = path.as_posix()
    except OSError:
        url = ""
    _SPIN_SVG_CACHE[key] = url
    return url


def css_rgba(hex_color: str, alpha: float) -> str:
    """#rrggbb + 0..1 alpha → Qt 样式表可用的 rgba(r, g, b, 0-255)。"""
    h = str(hex_color).lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, IndexError):
        return str(hex_color)
    a = max(0, min(255, int(round(max(0.0, min(1.0, float(alpha))) * 255))))
    return f"rgba({r}, {g}, {b}, {a})"


def build_stylesheet(mode: str | None = None) -> str:
    """全局 QSS：全部从令牌拼，日/夜各自生成。"""
    t = tokens(mode)
    up_url = _spin_arrow_path(t["MUTED"], True)
    down_url = _spin_arrow_path(t["MUTED"], False)
    combo_down_url = down_url
    spin_arrows_qss = ""
    if up_url and down_url:
        spin_arrows_qss = (
            "QSpinBox, QDoubleSpinBox { padding-right: 21px; }\n"
            "QSpinBox::up-button, QDoubleSpinBox::up-button,\n"
            "QSpinBox::down-button, QDoubleSpinBox::down-button {\n"
            "    subcontrol-origin: border;\n"
            "    width: 16px;\n"
            "    margin: 2px 3px 1px 0px;\n"
            "    border: none;\n"
            "    border-radius: 4px;\n"
            "    background: transparent;\n"
            "}\n"
            "QSpinBox::down-button, QDoubleSpinBox::down-button {\n"
            "    margin: 1px 3px 2px 0px;\n"
            "}\n"
            "QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,\n"
            "QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {\n"
            f"    background: {css_rgba(t['ACCENT'], 0.14)};\n"
            "}\n"
            "QSpinBox::up-button:pressed, QDoubleSpinBox::up-button:pressed,\n"
            "QSpinBox::down-button:pressed, QDoubleSpinBox::down-button:pressed {\n"
            f"    background: {css_rgba(t['ACCENT'], 0.26)};\n"
            "}\n"
            "QSpinBox::up-button:disabled, QDoubleSpinBox::up-button:disabled,\n"
            "QSpinBox::down-button:disabled, QDoubleSpinBox::down-button:disabled {\n"
            "    background: transparent;\n"
            "}\n"
            "QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {\n"
            f'    image: url("{up_url}"); width: 10px; height: 10px;\n'
            "}\n"
            "QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {\n"
            f'    image: url("{down_url}"); width: 10px; height: 10px;\n'
            "}\n")
    return f"""
QToolBar {{
    background: {t['BG']};
    border: 0;
    padding: 5px 6px;
    spacing: 2px;
}}
QToolBar QPushButton {{
    padding: 5px 8px;
    border-radius: 6px;
    border: 1px solid transparent;
    background: transparent;
    color: {t['TEXT']};
}}
QToolBar QPushButton:hover {{
    background: {css_rgba(t['ACCENT'], 0.13)};
}}
QToolBar QPushButton:checked {{
    background: {t['ACCENT_SOFT']};
    border-color: transparent;
    color: {t['ACCENT_TEXT']};
    font-weight: bold;
}}
QToolBar QPushButton:pressed {{
    background: {css_rgba(t['ACCENT'], 0.22)};
}}

/* 2026-12-19：分析条/工具栏调和的延伸——普通按钮、输入框、下拉、
   数字框、分组框、菜单、滚动条都用同一套主题令牌的轻圆角样式，
   不再靠 Fusion 原生灰按钮/系统焦点框。 */
QPushButton {{
    background: {t['BTN_BG']};
    color: {t['TEXT']};
    border: 1px solid {t['BORDER_STRONG']};
    border-radius: 6px;
    padding: 5px 11px;
}}
QPushButton:hover {{
    background: {t['BTN_HOVER']};
    border-color: {t['BORDER_STRONG']};
}}
QPushButton:pressed {{ background: {t['BTN_PRESS']}; }}
QPushButton:checked {{
    background: {t['ACCENT_SOFT']};
    border-color: {css_rgba(t['ACCENT'], 0.35)};
    color: {t['ACCENT_TEXT']};
}}
QPushButton:disabled {{
    background: {t['SURFACE_ALT']};
    border-color: {t['BORDER']};
    color: {t['MUTED']};
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {t['SURFACE']};
    color: {t['TEXT']};
    border: 1px solid {t['BORDER']};
    border-radius: 5px;
    padding: 2px 4px;
    selection-background-color: {t['SELECT']};
    selection-color: {t['SELECT_TEXT']};
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
    border-color: {t['BORDER_STRONG']};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {t['ACCENT']};
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled,
QDoubleSpinBox:disabled {{
    background: {t['SURFACE_ALT']};
    color: {t['MUTED']};
    border-color: {t['BORDER']};
}}
QComboBox::drop-down {{ border: none; width: 16px; }}
QComboBox::down-arrow {{
    image: url("{combo_down_url}"); width: 10px; height: 10px;
}}
QComboBox QAbstractItemView {{
    background: {t['SURFACE']};
    color: {t['TEXT']};
    border: 1px solid {t['BORDER_STRONG']};
    selection-background-color: {t['SELECT']};
    selection-color: {t['SELECT_TEXT']};
    outline: 0;
}}
QCheckBox, QRadioButton {{ spacing: 6px; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 14px; height: 14px;
}}
{spin_arrows_qss}QGroupBox {{
    background: transparent;
    border: 1px solid {css_rgba(t['BORDER_STRONG'], 0.32)};
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 8px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 4px;
    color: {t['SECTION_TEXT']};
}}
QMenu {{
    background: {t['SURFACE']};
    color: {t['TEXT']};
    border: 1px solid {t['BORDER_STRONG']};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{
    padding: 5px 22px 5px 10px;
    border-radius: 5px;
}}
QMenu::item:selected {{
    background: {css_rgba(t['ACCENT'], 0.15)};
    color: {t['TEXT']};
}}
QMenu::item:disabled {{ color: {t['MUTED']}; }}
QMenu::separator {{
    height: 1px; background: {t['BORDER']}; margin: 4px 6px;
}}
QScrollBar:vertical {{
    background: transparent; width: 10px; margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {css_rgba(t['BORDER_STRONG'], 0.78)};
    border-radius: 3px; min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: {css_rgba(t['ACCENT'], 0.65)};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent; height: 10px; margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {css_rgba(t['BORDER_STRONG'], 0.78)};
    border-radius: 3px; min-width: 24px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {css_rgba(t['ACCENT'], 0.65)};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}

QPushButton[role="primary"] {{
    background: {t['PRIMARY_BG']};
    color: {t['ON_ACCENT']};
    border: 1px solid {t['PRIMARY_BG']};
    border-radius: 6px;
    padding: 8px 16px;
    font-weight: bold;
}}
QPushButton[role="primary"]:hover {{
    background: {t['PRIMARY_HOVER']};
    border-color: {t['PRIMARY_HOVER']};
}}
QPushButton[role="primary"]:pressed {{
    background: {t['PRIMARY_PRESS']};
    border-color: {t['PRIMARY_PRESS']};
}}
QPushButton[role="primary"]:disabled {{
    background: {t['PRIMARY_DISABLED_BG']};
    border-color: {t['PRIMARY_DISABLED_BG']};
    color: {t['PRIMARY_DISABLED_TEXT']};
}}
QPushButton[role="secondary"] {{
    background: {t['BTN_BG']};
    color: {t['TEXT']};
    border: 1px solid {t['BORDER_STRONG']};
    border-radius: 6px;
    padding: 5px 11px;
}}
QPushButton[role="secondary"]:hover {{
    background: {t['BTN_HOVER']};
    border-color: {t['BORDER_STRONG']};
}}
QPushButton[role="secondary"]:pressed {{
    background: {t['BTN_PRESS']};
}}
QPushButton[role="secondary"]:disabled {{
    background: {t['SURFACE_ALT']};
    border-color: {t['BORDER']};
    color: {t['MUTED']};
}}
QPushButton[role="danger"] {{
    color: {t['DANGER']};
    background: {t['SURFACE']};
    border: 1px solid {t['DANGER_BORDER']};
    border-radius: 6px;
    padding: 5px 12px;
}}
QPushButton[role="danger"]:hover {{
    background: {t['DANGER_SOFT']};
    border-color: {t['DANGER']};
}}
QPushButton[role="save"] {{
    background: {t['SURFACE']};
    color: {t['TEXT']};
    border: 1px solid {t['BORDER_STRONG']};
    border-radius: 6px;
    padding: 4px 10px;
    font-weight: 500;
}}
QPushButton[role="save"]:hover {{
    background: {t['HOVER_BG']};
    border-color: {t['ACCENT']};
    color: {t['ACCENT_TEXT']};
}}
QPushButton[role="save"]:pressed {{
    background: {t['PRESS_BG']};
    border-color: {t['ACCENT']};
}}
QPushButton[role="save"]:disabled {{
    background: {t['SURFACE_ALT']};
    border-color: {t['BORDER']};
    color: {t['MUTED']};
}}
QPushButton[role="subtle"] {{
    background: transparent;
    color: {t['TEXT']};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px 8px;
}}
QPushButton[role="subtle"]:hover {{
    background: {t['HOVER_BG']};
    border-color: {t['BORDER_STRONG']};
}}
QPushButton[role="subtle"]:pressed {{
    background: {t['PRESS_BG']};
}}
QPushButton[role="subtle"]:checked {{
    background: {t['ACCENT_SOFT']};
    border-color: {css_rgba(t['ACCENT'], 0.35)};
    color: {t['ACCENT_TEXT']};
}}
QPushButton[role="subtle"]:disabled {{
    background: transparent;
    border-color: transparent;
    color: {t['MUTED']};
}}

QHeaderView::section {{
    background: {t['SURFACE_ALT']};
    border: 0;
    border-right: 1px solid {t['BORDER']};
    border-bottom: 1px solid {t['BORDER_STRONG']};
    padding: 4px 6px;
    font-weight: bold;
}}
QTableCornerButton::section {{ background: {t['SURFACE_ALT']}; border: 0; }}

QFrame#sectionBar {{
    background: {t['ACCENT']};
    border-radius: 1px;
}}
QLabel#sectionLabel {{
    color: {t['SECTION_TEXT']};
    font-weight: 600;
}}

QTabWidget::pane {{
    border: 0;
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    padding: 6px 12px;
    margin-right: 2px;
    border: 1px solid transparent;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}}
QTabBar::tab:hover {{ background: {t['HOVER_BG']}; }}
QTabBar::tab:selected {{
    background: {t['SURFACE']};
    border-color: {t['BORDER_STRONG']};
    color: {t['ACCENT_TEXT']};
    font-weight: bold;
}}

/* 中央工作区/分隔线（2026-12-18 阶段 1）：去掉硬实线；splitter 把手
   平时只是极淡的渐隐发丝线，悬停时亮成主题强调色；拖动区宽度保留。 */
QMdiArea {{ border: 0; }}
QMainWindow::separator {{
    background: transparent;
    width: 6px;
    height: 6px;
}}
QMainWindow::separator:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 transparent,
        stop:0.5 {css_rgba(t['ACCENT'], 0.42)},
        stop:1 transparent);
}}
QSplitter::handle:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 transparent,
        stop:0.45 transparent,
        stop:0.5 {css_rgba(t['BORDER_STRONG'], 0.55)},
        stop:0.55 transparent,
        stop:1 transparent);
}}
QSplitter::handle:vertical {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 transparent,
        stop:0.45 transparent,
        stop:0.5 {css_rgba(t['BORDER_STRONG'], 0.55)},
        stop:0.55 transparent,
        stop:1 transparent);
}}
QSplitter::handle:horizontal:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 transparent,
        stop:0.35 transparent,
        stop:0.5 {css_rgba(t['ACCENT'], 0.75)},
        stop:0.65 transparent,
        stop:1 transparent);
}}
QSplitter::handle:vertical:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 transparent,
        stop:0.35 transparent,
        stop:0.5 {css_rgba(t['ACCENT'], 0.75)},
        stop:0.65 transparent,
        stop:1 transparent);
}}
QToolTip {{
    background: {t['SURFACE']};
    color: {t['TEXT']};
    border: 1px solid {t['BORDER_STRONG']};
    padding: 3px 5px;
}}

/* 用户背景照片（2026-12-18）：主窗口底层是模糊照片；工具栏/侧栏/卡片
   用半透明玻璃色 + 模糊透出照片，文字区域保持可读（无照片时与底色相同）。 */
QStatusBar {{
    background: {css_rgba(t['BG'], 0.66)};
}}
QDockWidget#file_dock, QDockWidget#param_dock, QDockWidget#log_dock {{
    background: transparent;
    border: none;
}}
QDockWidget#file_dock::title, QDockWidget#param_dock::title,
QDockWidget#log_dock::title {{
    background: {css_rgba(t['BG'], 0.66)};
    padding: 3px 6px;
}}
/* 2026-12-18 方案 A：日志坞贴住左右侧栏。相接边改直角，玻璃透明度
   统一为 0.66（主窗口把 6px 分隔热区补画成同色玻璃，视觉无缝）。 */
/* 2026-12-18 用户反馈：靠窗口外侧的角露出底色很难看——外角保持
   直角（贴住窗口边缘），圆角只留在朝向工作区的内侧角。 */
/* 2026-12-18 阶段 2 轮廓统一：圆角只决定玻璃背景裁切形状；1px 外线+
   内高光线由 polish.CardRimOverlay 覆盖层画（支持焦点强调色）。 */
QDockWidget#file_dock::title {{
    border-top-left-radius: 0;
    border-top-right-radius: 8px;
}}
QDockWidget#param_dock::title {{
    border-top-left-radius: 8px;
    border-top-right-radius: 0;
}}
QDockWidget#log_dock::title {{ border-radius: 0; }}
QWidget#file_dock_content {{
    background: {css_rgba(t['BG'], 0.66)};
    border-bottom-left-radius: 0;
    border-bottom-right-radius: 0;
}}
QWidget#param_content {{
    background: {css_rgba(t['BG'], 0.66)};
    border-bottom-left-radius: 0;
    border-bottom-right-radius: 0;
}}
QWidget#log_dock_content {{
    background: {css_rgba(t['BG'], 0.66)};
    border-radius: 0;
}}
QPlainTextEdit#log_text {{
    background: transparent;
    border: none;
}}
QScrollArea#param_scroll, QScrollArea#calib_scroll {{
    background: transparent;
    border: none;
}}
QScrollArea#param_scroll > QWidget > QWidget,
QScrollArea#calib_scroll > QWidget > QWidget {{
    background: transparent;
}}
QStackedWidget#param_stack, QWidget#param_page,
QWidget#param_fields, QWidget#param_form_host, QWidget#calib_page {{
    background: transparent;
}}
"""


# 兼容旧测试/旧引用：日间全局表
_STYLE_SHEET = build_stylesheet("light")


# ── 控件样式的即时重刷 ─────────────────────────────────────────
def _render(template, t: dict) -> str:
    if callable(template):
        return template(t)
    try:
        return template.format(**t)
    except (KeyError, IndexError, ValueError):
        return str(template)


def style(widget, template) -> None:
    """给控件套样式并登记模板，换主题时自动重套。

    template 可以是 `"color: {MUTED}; ..."` 这样的占位符字符串（QSS
    字面花括号写双份），也可以是 `lambda t: f"..."`。
    """
    try:
        widget._xrd_theme_style = template
    except Exception:                                  # noqa: BLE001
        pass
    widget.setStyleSheet(_render(template, tokens()))


def hint(widget, size: str | None = None) -> None:
    """灰字说明（替代旧的 HINT_CSS；字号统一按 px 处理）。"""
    if size is None or str(size) == "9pt":
        style(widget, HINT_TEMPLATE)
    else:
        style(widget,
              f"color: {{MUTED}}; font-size: {_css_font_size(size)};")


_TONE_TOKENS = {
    "muted": "MUTED",
    "danger": "DANGER_TEXT",
    "warn": "WARN",
    "info": "INFO",
    "accent": "ACCENT_TEXT",
    "text": "TEXT",
    "section": "SECTION_TEXT",
    "disabled": "DISABLED",
}


def tone(widget, kind: str, extra: str = "") -> None:
    """语义文字色：danger / warn / info / accent / muted / text / section。"""
    token = _TONE_TOKENS.get(kind, "TEXT")
    tpl = f"color: {{{token}}};"
    if extra:
        tpl = tpl + " " + extra.strip()
    style(widget, tpl)


_ITEM_TONE_ROLE = int(Qt.ItemDataRole.UserRole) + 9091


def tone_item(item, kind: str) -> None:
    """表格/列表条目文字用语义色，并登记 token 以便换主题重刷。"""
    token = _TONE_TOKENS.get(kind, "TEXT")
    try:
        item.setData(_ITEM_TONE_ROLE, token)
    except Exception:                                  # noqa: BLE001
        return
    try:
        from PySide6.QtGui import QBrush
        item.setForeground(QBrush(QColor(tokens()[token])))
    except Exception:                                  # noqa: BLE001
        pass


def _refresh_item_tones(app) -> None:
    from PySide6.QtWidgets import (
        QListWidget, QTableWidget, QTreeWidget)
    t = tokens()
    try:
        from PySide6.QtGui import QBrush
        widgets = list(app.allWidgets())
    except Exception:                                  # noqa: BLE001
        return
    for w in widgets:
        try:
            if isinstance(w, QTableWidget):
                for i in range(w.rowCount()):
                    for j in range(w.columnCount()):
                        it = w.item(i, j)
                        if it is None:
                            continue
                        token = it.data(_ITEM_TONE_ROLE)
                        if token in t:
                            it.setForeground(QBrush(QColor(t[token])))
            elif isinstance(w, QListWidget):
                for i in range(w.count()):
                    it = w.item(i)
                    token = it.data(_ITEM_TONE_ROLE) if it is not None else None
                    if token in t:
                        it.setForeground(QBrush(QColor(t[token])))
            elif isinstance(w, QTreeWidget):
                stack = [w.topLevelItem(i) for i in range(w.topLevelItemCount())]
                while stack:
                    it = stack.pop()
                    if it is None:
                        continue
                    token = it.data(0, _ITEM_TONE_ROLE)
                    if token in t:
                        it.setForeground(0, QBrush(QColor(t[token])))
                    stack.extend(it.child(k) for k in range(it.childCount()))
        except RuntimeError:
            continue


def clear_style(widget) -> None:
    """清掉样式并注销模板（比如 disabled 状态回退为空样式时）。"""
    try:
        widget._xrd_theme_style = ""
    except Exception:                                  # noqa: BLE001
        pass
    widget.setStyleSheet("")


def refresh_widgets(app=None) -> None:
    """遍历所有控件，重套登记过的样式 + 更新 MDI 底色 + 重绘。"""
    app = app or QApplication.instance()
    if app is None:
        return
    t = tokens()
    try:
        widgets = list(app.allWidgets())
    except Exception:                                  # noqa: BLE001
        widgets = []
    for w in widgets:
        tpl = getattr(w, "_xrd_theme_style", None)
        if tpl:
            try:
                css = _render(tpl, t)
                if w.styleSheet() != css:
                    w.setStyleSheet(css)
            except RuntimeError:                       # 已销毁
                continue
        if isinstance(w, QMdiArea) and not getattr(
                w, "_backdrop_managed", False):
            try:
                from PySide6.QtGui import QBrush
                w.setBackground(QBrush(QColor(t["MDI_BG"])))
            except Exception:                          # noqa: BLE001
                pass
        hook = getattr(w, "_on_theme_changed", None)
        if callable(hook):
            try:
                hook()
            except Exception:                          # noqa: BLE001
                pass
        try:
            w.update()
        except RuntimeError:
            pass
    _refresh_item_tones(app)


def _apply_plot_mode(mode: str) -> None:
    try:
        from xrd_toolkit.simulation import plot_style
        plot_style.set_display_mode(mode)
    except Exception:                                  # noqa: BLE001
        pass


def apply_theme(app=None, mode: str | None = None) -> None:
    """套用主题（即时生效）：QPalette + 全局 QSS + 控件样式 + 原生标题栏。"""
    global _active_mode, _in_apply
    if _in_apply:
        return
    app = app or QApplication.instance()
    _in_apply = True
    try:
        # 先按当前照片/开关刷新派生令牌（缓存命中时几乎零开销）
        try:
            from xrd_toolkit.gui import backdrop
            backdrop.sync_photo_tokens()
        except Exception:                              # noqa: BLE001
            pass
        _active_mode = mode if mode in ("light", "dark") else resolve_mode(
            _preference, app)
        if app is not None:
            try:
                from xrd_toolkit.gui.polish import ensure_window_title_style
                ensure_window_title_style(app)
            except Exception:                          # noqa: BLE001
                pass
            # 先把原生标题栏外观对齐（日/夜强制、跟随系统放开），再套调色板
            _apply_native_color_scheme(app)
            app.setPalette(build_palette(_active_mode))
            app.setStyleSheet(build_stylesheet(_active_mode))
            try:
                from xrd_toolkit.gui.spin_widgets import (
                    install_combo_wheel_guard)
                install_combo_wheel_guard(app)
            except Exception:                      # noqa: BLE001
                pass
        refresh_widgets(app)
        _apply_plot_mode(_active_mode)
    finally:
        _in_apply = False


def _on_system_scheme_changed(app) -> None:
    if _ignore_scheme_signal or _in_apply:
        return
    if _preference == "system":
        apply_theme(app)


def _install_system_listener(app) -> None:
    global _listener_installed
    if _listener_installed or app is None:
        return
    try:
        hints = app.styleHints()
        signal = getattr(hints, "colorSchemeChanged", None)
        if signal is not None:
            signal.connect(lambda *_: _on_system_scheme_changed(app))
            _listener_installed = True
    except Exception:                                  # noqa: BLE001
        pass


def apply_app_theme(app: QApplication | None = None) -> QApplication | None:
    """在 QApplication 建好、窗口创建之前调用一次；读取已保存的主题偏好。"""
    global _preference
    app = app or QApplication.instance()
    if app is None:
        return None
    try:
        from xrd_toolkit.gui.polish import ensure_window_title_style
        ensure_window_title_style(app)
    except Exception:                                  # noqa: BLE001
        app.setStyle("Fusion")
    # 所有平台统一用同一套字体族与像素字号（见 ui_font 说明）
    app.setFont(ui_font())
    _preference = load_preference()
    _install_system_listener(app)
    mode = resolve_mode(_preference, app)
    apply_theme(app, mode)
    return app


def set_preference(pref: str, app=None, *, persist: bool = True) -> str:
    """改主题偏好并即时生效；返回生效的 light/dark。"""
    app = app or QApplication.instance()
    global _preference
    _preference = normalize_preference(pref)
    if persist:
        save_preference(_preference)
    mode = resolve_mode(_preference, app)
    apply_theme(app, mode)
    return mode


_TINTED_ICONS: dict = {}


def tinted_icon(path: str, color: str | None = None) -> QIcon:
    """把单色 PNG 图标按当前文字色着色（夜间模式下黑图标不能直接看不见）。"""
    color = color or tokens()["TEXT"]
    key = (str(path), str(color))
    cached = _TINTED_ICONS.get(key)
    if cached is not None:
        return QIcon(cached)
    src = QPixmap(str(path))
    if src.isNull():
        return QIcon(str(path))
    tinted = QPixmap(src.size())
    tinted.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tinted)
    painter.drawPixmap(0, 0, src)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(tinted.rect(), QColor(color))
    painter.end()
    _TINTED_ICONS[key] = tinted
    return QIcon(tinted)


def set_role(button: QPushButton, role: str) -> None:
    """按钮层级：primary（主操作）/ secondary（标准次操作）/ danger（删除类）
    / save（保存导出）/ subtle（卡片/工具条里的轻量次操作）。

    用动态属性而不是 objectName，避免影响现有测试/样式钩子。
    """
    button.setProperty("role", str(role))
    style_obj = button.style()
    if style_obj is not None:
        style_obj.unpolish(button)
        style_obj.polish(button)


def normalize_workbench_buttons(root) -> None:
    """统一工作台/绘图页里的次级按钮角色（2026-12-31 风格统一）。

    规矩：主操作 primary、保存 save、删除类 danger 保持原角色；其余
    未声明角色（或写了无效的 secondary）的普通按钮统一成轻量 subtle，
    和批处理页卡片、悬浮工具条一致；弹窗里的按钮归对话框规范管理，
    不在这里改。
    """
    for button in root.findChildren(QPushButton):
        try:
            if isinstance(button.window(), QDialog):
                continue
            role = str(button.property("role") or "").strip()
            if role in ("", "secondary"):
                text = str(button.text() or "")
                if "删除" in text or "移除" in text:
                    set_role(button, "danger")
                else:
                    set_role(button, "subtle")
        except RuntimeError:
            continue


_SAVE_ICON_CACHE: dict = {}


def save_icon() -> QIcon:
    """主题感知的「保存/写出」细线图标：托盘 + 向下箭头（按令牌色缓存）。"""
    t = tokens()
    key = (t["ACCENT_TEXT"], t["MUTED"])
    cached = _SAVE_ICON_CACHE.get(key)
    if cached is not None:
        return QIcon(cached)

    def _make(color: str) -> QPixmap:
        px = 32
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(color), 2.6, Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        m = px * 0.20
        bottom = px * 0.80
        p.drawPolyline(QPolygonF([
            QPointF(m, px * 0.57), QPointF(m, bottom),
            QPointF(px - m, bottom), QPointF(px - m, px * 0.57)]))
        cx = px * 0.5
        tip = px * 0.62
        p.drawLine(QPointF(cx, px * 0.18), QPointF(cx, tip))
        p.drawPolyline(QPolygonF([
            QPointF(cx - px * 0.18, tip - px * 0.17),
            QPointF(cx, tip),
            QPointF(cx + px * 0.18, tip - px * 0.17)]))
        p.end()
        return pm

    icon = QIcon()
    active = _make(t["ACCENT_TEXT"])
    disabled = _make(t["MUTED"])
    icon.addPixmap(active, QIcon.Mode.Normal, QIcon.State.On)
    icon.addPixmap(active, QIcon.Mode.Active, QIcon.State.On)
    icon.addPixmap(disabled, QIcon.Mode.Disabled, QIcon.State.Off)
    _SAVE_ICON_CACHE[key] = icon
    return icon


def style_save_button(button: QPushButton) -> None:
    """统一所有保存类按钮：次要 save 角色 + 14px 保存图标 + 统一下限高度。

    悬停/按下/禁用样式走 QSS role=\"save\"；换主题时自动换图标颜色。
    """
    button.setProperty("role", "save")
    button.setIcon(save_icon())
    button.setIconSize(QSize(14, 14))
    button.setMinimumHeight(28)
    previous = getattr(button, "_on_theme_changed", None)

    def _sync_icon():
        try:
            button.setIcon(save_icon())
        except RuntimeError:
            return
        if callable(previous) and previous is not _sync_icon:
            try:
                previous()
            except Exception:                          # noqa: BLE001
                pass

    button._on_theme_changed = _sync_icon
    style_obj = button.style()
    if style_obj is not None:
        style_obj.unpolish(button)
        style_obj.polish(button)


_NAV_ICON_CACHE: dict = {}
NAV_ICON_PX = 14          # 所有图的放大镜/复原统一小图标尺寸（px）


def nav_icon(kind: str) -> QIcon:
    """主题感知的细线导航图标：zoom / reset / draw（画图工作台）。

    与 save_icon() 同一套笔触（32 px 画布、2.4 线宽、圆头、随主题取色），
    所有图面板/工作台/校准/掩膜共用，避免 mpl 自带 PNG 与文字按钮混搭。
    """
    if kind not in ("zoom", "reset", "draw"):
        raise ValueError(f"未知导航图标：{kind!r}")
    t = tokens()
    key = (kind, t["TEXT"], t["MUTED"])
    cached = _NAV_ICON_CACHE.get(key)
    if cached is not None:
        return QIcon(cached)

    def _make(color: str) -> QPixmap:
        px = 32
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(color), 2.4, Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if kind == "zoom":
            p.drawEllipse(QPointF(13.3, 13.3), 7.0, 7.0)
            p.drawLine(QPointF(18.5, 18.5), QPointF(26.2, 26.2))
            p.drawLine(QPointF(10.1, 13.3), QPointF(16.5, 13.3))
            p.drawLine(QPointF(13.3, 10.1), QPointF(13.3, 16.5))
        elif kind == "draw":
            # 铅笔：画图 / 编辑外观（与放大镜、复原同一套细线笔触）
            p.drawLine(QPointF(7.5, 24.5), QPointF(9.0, 18.3))
            p.drawLine(QPointF(9.0, 18.3), QPointF(20.3, 7.0))
            p.drawLine(QPointF(20.3, 7.0), QPointF(25.0, 11.7))
            p.drawLine(QPointF(25.0, 11.7), QPointF(13.7, 23.0))
            p.drawLine(QPointF(13.7, 23.0), QPointF(7.5, 24.5))
            p.drawLine(QPointF(9.0, 18.3), QPointF(13.7, 23.0))
        else:
            # 环形箭头：左侧缺口 + 顶部箭头，语义等于“复原默认视野/视角”
            p.drawArc(QRectF(5.5, 5.5, 21.0, 21.0), 110 * 16, 290 * 16)
            ang = math.radians(105)
            cx = cy = 16.0
            r = 10.5
            ax = cx + r * math.cos(ang)
            ay = cy - r * math.sin(ang)
            p.drawPolyline(QPolygonF([
                QPointF(ax - 4.2, ay - 0.5), QPointF(ax, ay),
                QPointF(ax + 0.5, ay + 4.2)]))
        p.end()
        return pm

    icon = QIcon()
    active = _make(t["TEXT"])
    disabled = _make(t["MUTED"])
    icon.addPixmap(active, QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(active, QIcon.Mode.Active, QIcon.State.Off)
    icon.addPixmap(active, QIcon.Mode.Normal, QIcon.State.On)
    icon.addPixmap(active, QIcon.Mode.Active, QIcon.State.On)
    icon.addPixmap(disabled, QIcon.Mode.Disabled, QIcon.State.Off)
    icon.addPixmap(disabled, QIcon.Mode.Disabled, QIcon.State.On)
    _NAV_ICON_CACHE[key] = icon
    return icon


def style_nav_button(button, kind: str) -> None:
    """给放大镜/复原按钮套统一图标与主题刷新钩子（保留原按钮样式/文字）。"""
    button.setIcon(nav_icon(kind))
    button.setIconSize(QSize(NAV_ICON_PX, NAV_ICON_PX))
    if button.minimumHeight() <= 0:
        button.setMinimumHeight(28)
    previous = getattr(button, "_on_theme_changed", None)

    def _sync_icon():
        try:
            button.setIcon(nav_icon(kind))
        except RuntimeError:
            return
        if callable(previous) and previous is not _sync_icon:
            try:
                previous()
            except Exception:                          # noqa: BLE001
                pass

    button._on_theme_changed = _sync_icon


def section_header(text: str, *, first: bool = False) -> QWidget:
    """侧栏小节标题（2026-12-18）：留白 + 左侧 3px 强调短条 + 灰字标题。

    取代原来的整条 1px 横线；第一条上方少留一点空。
    """
    from PySide6.QtWidgets import QHBoxLayout
    box = QWidget()
    box.setObjectName("sectionHeader")
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 2 if first else 8, 0, 2)
    lay.setSpacing(6)
    bar = QFrame()
    bar.setObjectName("sectionBar")
    bar.setFixedSize(3, 12)
    lay.addWidget(bar, 0, Qt.AlignmentFlag.AlignVCenter)
    label = QLabel(text)
    label.setObjectName("sectionLabel")
    lay.addWidget(label, 1)
    return box


def brand_subwindow(sub: QMdiSubWindow) -> None:
    """MDI 子窗口标题栏保持纯文字（不画小图标）。

    2026-11-28 用户反馈：标题栏左侧的小图标会被认成 Qt 标志。空
    QIcon 会被 Fusion 回退成默认 Qt 图标，所以给一个 1×1 全透明
    pixmap；应用图标仍用于任务栏/主窗口。
    """
    blank = QPixmap(1, 1)
    blank.fill(Qt.GlobalColor.transparent)
    sub.setWindowIcon(QIcon(blank))
