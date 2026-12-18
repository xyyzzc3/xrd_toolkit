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

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QColor, QFont, QIcon, QPainter, QPalette, QPixmap)
from PySide6.QtWidgets import (
    QApplication, QFrame, QLabel, QMdiArea, QMdiSubWindow, QPushButton,
    QVBoxLayout, QWidget)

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
    "SELECT": "#cfe0f5",
    "SELECT_TEXT": "#12365f",
    "DANGER": "#a93226",
    "DANGER_TEXT": "#c0392b",
    "DANGER_SOFT": "#fdf0ee",
    "DANGER_BORDER": "#e3b7b1",
    "WARN": "#b36b00",
    "INFO": "#1f5fa8",
    "DISABLED": "#9aa4ae",
    "MDI_BG": "#eef2f7",
    "HOVER_BG": "#e6edf6",
    "PRESS_BG": "#cfdff2",
    "BUTTON_BG": "#f7f9fc",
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

# 深灰蓝夜间主题：底色压暗但不纯黑，保留品牌蓝做提亮
DARK_TOKENS = {
    "BG": "#151b23",
    "SURFACE": "#1c2430",
    "SURFACE_ALT": "#232d3b",
    "CARD_BG": "#202a37",
    "BORDER": "#35465a",
    "BORDER_STRONG": "#465a72",
    "TEXT": "#e6edf5",
    "MUTED": "#98a6b6",
    "SECTION_TEXT": "#c4d1df",
    "ACCENT": "#3f7fca",
    "ACCENT_HOVER": "#5897dd",
    "ACCENT_SOFT": "#223a55",
    "SELECT": "#2d5684",
    "SELECT_TEXT": "#eef5fc",
    "DANGER": "#d9645a",
    "DANGER_TEXT": "#ff8f85",
    "DANGER_SOFT": "#3a2424",
    "DANGER_BORDER": "#6b3a38",
    "WARN": "#e3a857",
    "INFO": "#7fb5ff",
    "DISABLED": "#5b6878",
    "MDI_BG": "#1a222d",
    "HOVER_BG": "#2b3748",
    "PRESS_BG": "#34465c",
    "BUTTON_BG": "#222c3a",
    "ON_ACCENT": "#ffffff",
    "PRIMARY_DISABLED_BG": "#334355",
    "PRIMARY_DISABLED_TEXT": "#8b98a8",
    "PLACEHOLDER": "#7d8b9c",
    "CLOSE_HOVER": "#d64545",
    "SELECT_STRONG": "#3b78c9",
    "PERIODIC_SELECTED_BG": "#3b78c9",
    "PERIODIC_SELECTED_TEXT": "#ffffff",
    "PERIODIC_MATCH_BG": "#27405f",
    "PERIODIC_MATCH_TEXT": "#cfe2fb",
    "PERIODIC_MATCH_BORDER": "#4a7fbe",
    "PANEL_BAR_BG": "#232d3b",
    "PANEL_BAR_ACTIVE": "#223a55",
    "PANEL_BAR_LINE": "#465a72",
    "PANEL_BAR_TEXT": "#e6edf5",
    "PANEL_BAR_HOVER": "#2b3748",
    "PANEL_BAR_PRESS": "#34465c",
    "PANEL_BAR_CLOSE_HOVER": "#d64545",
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

# 灰色说明文字模板；`HINT_CSS` 是日间渲染结果（旧测试按它比对，保持字面一致）
HINT_TEMPLATE = "color: {MUTED}; font-size: 9pt;"
HINT_CSS = HINT_TEMPLATE.format(**LIGHT_TOKENS)

# 字号：只在系统默认偏小时抬一档，避免把 macOS/Windows 的布局全改掉
_MIN_POINT_SIZE = 9.5

_PREFS = ("system", "light", "dark")
_preference = "system"
_active_mode: str | None = None
_listener_installed = False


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


def resolve_mode(pref: str | None = None, app=None) -> str:
    pref = normalize_preference(pref if pref is not None else _preference)
    if pref == "dark":
        return "dark"
    if pref == "light":
        return "light"
    return "dark" if _system_is_dark(app) else "light"


def effective_mode(app=None) -> str:
    if _active_mode in ("light", "dark"):
        return _active_mode
    return resolve_mode(preference(), app)


def tokens(mode: str | None = None) -> dict:
    mode = mode or effective_mode()
    return DARK_TOKENS if mode == "dark" else LIGHT_TOKENS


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
    palette.setColor(role.Link, QColor(t["ACCENT"]))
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


def build_stylesheet(mode: str | None = None) -> str:
    """全局 QSS：全部从令牌拼，日/夜各自生成。"""
    t = tokens(mode)
    return f"""
QToolBar {{
    background: {t['BG']};
    border: 0;
    border-bottom: 1px solid {t['BORDER_STRONG']};
    padding: 5px 6px;
    spacing: 2px;
}}
QToolBar QPushButton {{
    padding: 5px 8px;
    border-radius: 6px;
    color: {t['TEXT']};
}}
QToolBar QPushButton:hover {{ background: {t['HOVER_BG']}; }}
QToolBar QPushButton:checked {{
    background: {t['ACCENT_SOFT']};
    color: {t['ACCENT_HOVER']};
    font-weight: bold;
}}
QToolBar QPushButton:pressed {{ background: {t['PRESS_BG']}; }}
QToolBar::separator {{
    background: {t['BORDER']};
    width: 1px;
    margin: 5px 4px;
}}

QPushButton[role="primary"] {{
    background: {t['ACCENT']};
    color: {t['ON_ACCENT']};
    border: 1px solid {t['ACCENT']};
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: bold;
}}
QPushButton[role="primary"]:hover {{
    background: {t['ACCENT_HOVER']};
    border-color: {t['ACCENT_HOVER']};
}}
QPushButton[role="primary"]:pressed {{ background: {t['ACCENT_HOVER']}; }}
QPushButton[role="primary"]:disabled {{
    background: {t['PRIMARY_DISABLED_BG']};
    border-color: {t['PRIMARY_DISABLED_BG']};
    color: {t['PRIMARY_DISABLED_TEXT']};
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

QHeaderView::section {{
    background: {t['SURFACE_ALT']};
    border: 0;
    border-right: 1px solid {t['BORDER']};
    border-bottom: 1px solid {t['BORDER_STRONG']};
    padding: 4px 6px;
    font-weight: bold;
}}
QTableCornerButton::section {{ background: {t['SURFACE_ALT']}; border: 0; }}

QFrame#sectionRule {{ background: {t['BORDER']}; border: 0; }}
QLabel#sectionLabel {{
    color: {t['MUTED']};
    font-weight: 600;
}}

QTabWidget::pane {{
    border: 1px solid {t['BORDER_STRONG']};
    border-radius: 6px;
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
    color: {t['ACCENT_HOVER']};
    font-weight: bold;
}}

/* 中央工作区框：一条线同时画出文件栏/参数栏/日志栏与工作台的分界。
   splitter 把手保留 4px 拖动区，只在朝左/朝上的边画 1px 线。 */
QMdiArea {{ border: 1px solid {t['BORDER_STRONG']}; }}
QSplitter::handle:horizontal {{
    background: {t['BG']};
    border-left: 1px solid {t['BORDER_STRONG']};
}}
QSplitter::handle:vertical {{
    background: {t['BG']};
    border-top: 1px solid {t['BORDER_STRONG']};
}}
QToolTip {{
    background: {t['SURFACE']};
    color: {t['TEXT']};
    border: 1px solid {t['BORDER_STRONG']};
    padding: 3px 5px;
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


def hint(widget, size: str = "9pt") -> None:
    """灰字说明（替代旧的 HINT_CSS）。"""
    if size == "9pt":
        style(widget, HINT_TEMPLATE)
    else:
        style(widget, f"color: {{MUTED}}; font-size: {size};")


_TONE_TOKENS = {
    "muted": "MUTED",
    "danger": "DANGER_TEXT",
    "warn": "WARN",
    "info": "INFO",
    "accent": "ACCENT",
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
    """套用主题（即时生效）：QPalette + 全局 QSS + 控件样式 + 图表显示层。"""
    app = app or QApplication.instance()
    global _active_mode
    _active_mode = mode if mode in ("light", "dark") else resolve_mode(
        _preference, app)
    if app is not None:
        app.setPalette(build_palette(_active_mode))
        app.setStyleSheet(build_stylesheet(_active_mode))
    refresh_widgets(app)
    _apply_plot_mode(_active_mode)


def _on_system_scheme_changed(app) -> None:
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
    app.setStyle("Fusion")
    font = QFont(app.font())
    if font.pointSizeF() < _MIN_POINT_SIZE:
        font.setPointSizeF(_MIN_POINT_SIZE)
    app.setFont(font)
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
    """按钮层级：primary（主操作）/ danger（删除类）。

    用动态属性而不是 objectName，避免影响现有测试/样式钩子。
    """
    button.setProperty("role", str(role))
    style_obj = button.style()
    if style_obj is not None:
        style_obj.unpolish(button)
        style_obj.polish(button)


def section_header(text: str, *, first: bool = False) -> QWidget:
    """侧栏小节标题：一条淡分隔线 + 灰字加粗标题（2026-11-28）。

    第一条不加线，免得标题上方顶着一条横线。分隔线用 1px 的
    QFrame 而不是 QLabel 边框：QLabel 的 border 会把文字和线
    挤在一起，滚动区里也更容易被裁。
    """
    box = QWidget()
    box.setObjectName("sectionHeader")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0 if first else 5, 0, 0)
    lay.setSpacing(5)
    if not first:
        rule = QFrame()
        rule.setObjectName("sectionRule")
        rule.setFixedHeight(1)
        lay.addWidget(rule)
    label = QLabel(text)
    label.setObjectName("sectionLabel")
    lay.addWidget(label)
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
