"""统一的 matplotlib 视觉参数 + 日/夜显示层（2026-11-27 / 2026-12-17）。

rcParams 永远保持「论文日间」基线（白底、深字、当前色环）：画出来的
图、保存的图片、HTML 报告都按白底生成，导出观感不随夜间主题变化。

夜间模式下不改数据、不重画：GUI 画布在每次绘制前套一层非破坏性的
显示变换（图底/轴底压暗、文字提亮、粉笔色曲线按夜间色环提亮），原始
颜色记在 artist 上；切回日间或导出时 `savefig_paper` 先还原原始色再
保存。这样「屏上跟随主题、导出始终白底」且换主题即时生效。
"""
from __future__ import annotations

import colorsys

import numpy as np
from cycler import cycler
from matplotlib import colors as mcolors
from matplotlib import rcParams

# 与 GUI 主题同一套冷色：深蓝、琥珀、青绿、紫、砖红、灰（论文/日间）
SERIES_COLORS = ("#1f5fa8", "#e08a1e", "#2a9d8f", "#8e5aa8",
                 "#c0392b", "#16a085", "#7f8c8d", "#d35400")
# 夜间配色（2026-12-18 柔和化，对齐 PyCharm 新 UI 深色）：
# 同色相、降饱和/提亮到炭灰底上清楚但不刺眼。
SERIES_COLORS_DARK = ("#6f9fd9", "#d6a060", "#63b3a8", "#b08fc6",
                      "#d98078", "#52ad99", "#98a2ab", "#d38a5a")

_DARK_BG_FIG = "#1e1f22"
_DARK_BG_AXES = "#2b2d30"
_DARK_AXIS_EDGE = "#5a5e66"
_DARK_GRID = "#3b3e43"
_DARK_TEXT = "#d8dbe0"
_DARK_MUTED = "#989ca4"
_DARK_ANNOT_BG = "#34373b"

# 已知颜色精确映射（大小写不敏感）
_EXACT_ANY = {
    "#1f5fa8": "#6f9fd9", "#e08a1e": "#d6a060", "#2a9d8f": "#63b3a8",
    "#8e5aa8": "#b08fc6", "#c0392b": "#d98078", "#16a085": "#52ad99",
    "#7f8c8d": "#98a2ab", "#d35400": "#d38a5a",
    "#2b6cb0": "#78a9de", "#d94b2b": "#d98478", "#d0544e": "#d9847e",
    "#0072b2": "#6b9fd4", "#d55e00": "#d68e58", "#009e73": "#5ab39e",
    "#e69f00": "#d6ad5f", "#56b4e9": "#86bde2", "#cc79a7": "#c18fb4",
    "#f0e442": "#d9d47f", "#b03030": "#d98078",
    "#5b6773": _DARK_AXIS_EDGE, "#d9e0e8": _DARK_GRID,
}
_EXACT_TEXT = {
    "#333333": _DARK_TEXT, "#1c2733": _DARK_TEXT,
    "#555555": _DARK_MUTED, "#666666": _DARK_MUTED,
    "#888888": _DARK_MUTED, "#999999": _DARK_MUTED,
    "#000000": _DARK_TEXT,
}
_EXACT_LINE = {
    "#333333": _DARK_TEXT, "#000000": "#cfd3d8",
    "#999999": _DARK_MUTED, "#5b6773": _DARK_AXIS_EDGE,
    "#d9e0e8": _DARK_GRID,
}
_EXACT_FACE = {
    "#ffffff": _DARK_ANNOT_BG, "#f4f6f9": _DARK_ANNOT_BG,
    "#f7f9fb": _DARK_ANNOT_BG, "#fefefe": _DARK_ANNOT_BG,
    "#fafafa": _DARK_ANNOT_BG,
}

_display_mode = "light"
_hooks_installed = False


def apply_plot_style() -> None:
    """论文日间基线（rcParams）；夜间是画布显示层的叠加。"""
    rcParams.update({
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "savefig.edgecolor": "white",
        "axes.edgecolor": "#5b6773",
        "axes.linewidth": 0.8,
        "axes.titlesize": 10,
        "figure.titlesize": 11,
        "grid.color": "#d9e0e8",
        "grid.alpha": 0.7,
        "axes.prop_cycle": cycler(color=list(SERIES_COLORS)),
    })


def display_mode() -> str:
    return _display_mode


# ── 颜色小工具 ──────────────────────────────────────────────────
def _to_rgba(color):
    if color is None:
        return None
    try:
        if isinstance(color, np.ndarray):
            if color.ndim == 0:
                color = color.item()
            else:
                return None
        rgba = mcolors.to_rgba(color)
        return tuple(float(x) for x in rgba)
    except Exception:                                  # noqa: BLE001
        return None


def _norm(color):
    rgba = _to_rgba(color)
    if rgba is None:
        return None
    return tuple(round(x, 4) for x in rgba)


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is b
    try:
        return all(abs(x - y) < 1e-3 for x, y in zip(a, b))
    except TypeError:
        return a == b


def _rgb_to_hex(r, g, b) -> str:
    return "#" + "".join(f"{max(0, min(255, int(round(x * 255)))):02x}"
                        for x in (r, g, b))


def _hex_to_rgb(hexv: str):
    h = hexv.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _mix(rgb, other, t):
    return tuple(a + (b - a) * t for a, b in zip(rgb, other))


def _finish(rgba, orig):
    r, g, b, a = rgba
    if a >= 0.999:
        return _rgb_to_hex(r, g, b)
    return (r, g, b, a)


def _transform_rgba(rgba, kind: str, cache: dict | None = None):
    r, g, b, a = rgba
    if a <= 0.0:
        return rgba
    hexv = _rgb_to_hex(r, g, b)
    if kind == "bg_figure":
        return (*_hex_to_rgb(_DARK_BG_FIG), a)
    if kind == "bg_axes":
        return (*_hex_to_rgb(_DARK_BG_AXES), a)
    if kind == "grid":
        _, sat, val = colorsys.rgb_to_hsv(r, g, b)
        if val >= 0.30 and sat <= 0.45:
            return (*_hex_to_rgb(_DARK_GRID), a)
        return rgba
    if kind == "data_face":
        # 数据填充/色标色块：彩色原样保留；只有中性浅底（白/浅灰
        # 背景、高亮带）压成夜色底，避免深底上出现白块
        _, sat, _ = colorsys.rgb_to_hsv(r, g, b)
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        if sat <= 0.12 and lum >= 0.80:
            return (*_hex_to_rgb(_DARK_ANNOT_BG), a)
        if lum < 0.20:
            return (*_mix((r, g, b), (1.0, 1.0, 1.0), 0.18), a)
        return rgba
    # 精确映射
    mapped = None
    if kind == "text":
        mapped = _EXACT_TEXT.get(hexv) or _EXACT_ANY.get(hexv)
    elif kind == "line" or kind == "edge":
        mapped = _EXACT_LINE.get(hexv) or _EXACT_ANY.get(hexv)
    elif kind in ("face", "annot_face"):
        mapped = _EXACT_FACE.get(hexv)
    else:
        mapped = _EXACT_ANY.get(hexv)
    if mapped is not None:
        return (*_hex_to_rgb(mapped), a)

    lum = 0.299 * r + 0.587 * g + 0.114 * b
    _, sat, _ = colorsys.rgb_to_hsv(r, g, b)
    if kind in ("face", "annot_face"):
        if lum >= 0.80 and sat <= 0.25:
            return (*_hex_to_rgb(_DARK_ANNOT_BG), a)
        if lum >= 0.65 and sat <= 0.45:              # 浅色底纹/高亮带
            base = _hex_to_rgb(_DARK_BG_AXES)
            return (*_mix((r, g, b), base, 0.72), a)
        if lum < 0.28:                               # 过暗的填充略微提亮
            return (*_mix((r, g, b), (1.0, 1.0, 1.0), 0.22), a)
        return rgba
    # line / edge / text：亮的保持，深的往白提亮（保留色相）
    if kind == "text":
        if lum >= 0.70:
            return rgba
        return (*_mix((r, g, b), (1.0, 1.0, 1.0), 0.60), a)
    # 曲线/描边用固定混白比例，不把不同深浅的曲线压到同一个亮度：
    # 对比图的渐变系列（基色加深 ↔ 混白）夜间仍能分出一条比一条浅。
    if lum >= 0.62:
        return rgba
    t = 0.58 if lum < 0.10 else 0.42
    return (*_mix((r, g, b), (1.0, 1.0, 1.0), t), a)


def _transform_color(orig, kind: str, cache: dict | None = None):
    rgba = _to_rgba(orig)
    if rgba is None or rgba[3] <= 0.0:
        return orig
    key = (kind, _rgb_to_hex(*rgba[:3]), round(rgba[3], 3))
    if cache is not None and key in cache:
        return cache[key]
    out_rgba = _transform_rgba(rgba, kind, cache)
    out = _finish(out_rgba, orig)
    if cache is not None:
        cache[key] = out
    return out


# ── artist 颜色同步（原始色存 artist）──────────────────────────
def _sync_color(obj, key, getter, setter, kind: str, mode: str, cache):
    try:
        cur = getter()
    except Exception:                                  # noqa: BLE001
        return
    cur_n = _norm(cur)
    if cur_n is None:
        return
    d = getattr(obj, "__dict__", None)
    if d is None:
        return
    store = d.setdefault("_xrd_theme_orig", {})
    applied = d.setdefault("_xrd_theme_applied", {})
    if key in store:
        prev = applied.get(key)
        if prev is not None and not _same(cur_n, prev):
            store[key] = cur             # 代码后来改了颜色 → 视为新原始色
    else:
        store[key] = cur
    orig = store[key]
    new = _transform_color(orig, kind, cache) if mode == "dark" else orig
    try:
        setter(new)
    except Exception:                                  # noqa: BLE001
        return
    try:
        applied[key] = _norm(getter())
    except Exception:                                  # noqa: BLE001
        pass


def _sync_fixed(obj, key, getter, setter, dark_color: str, mode: str):
    try:
        cur = getter()
    except Exception:                                  # noqa: BLE001
        return
    cur_n = _norm(cur)
    if cur_n is None:
        return
    d = getattr(obj, "__dict__", None)
    if d is None:
        return
    store = d.setdefault("_xrd_theme_orig", {})
    applied = d.setdefault("_xrd_theme_applied", {})
    if key in store:
        prev = applied.get(key)
        if prev is not None and not _same(cur_n, prev):
            store[key] = cur
    else:
        store[key] = cur
    orig = store[key]
    if mode == "dark":
        rgba = _to_rgba(dark_color)
        orig_rgba = _to_rgba(orig)
        a = orig_rgba[3] if orig_rgba is not None else 1.0
        new = _finish((*rgba[:3], a), orig)
    else:
        new = orig
    try:
        setter(new)
    except Exception:                                  # noqa: BLE001
        return
    try:
        applied[key] = _norm(getter())
    except Exception:                                  # noqa: BLE001
        pass


def _sync_color_array(obj, key, getter, setter, kind, mode, cache):
    try:
        cur = np.asarray(getter(), dtype=float)
    except Exception:                                  # noqa: BLE001
        return
    if cur.ndim != 2 or cur.shape[-1] != 4:
        return
    d = getattr(obj, "__dict__", None)
    if d is None:
        return
    store = d.setdefault("_xrd_theme_orig", {})
    applied = d.setdefault("_xrd_theme_applied", {})
    if key in store:
        prev = applied.get(key)
        if prev is not None and prev.shape == cur.shape and not np.allclose(
                cur, prev, atol=1e-3):
            store[key] = cur.copy()
    else:
        store[key] = cur.copy()
    orig = store[key]
    if mode == "dark":
        new = orig.copy()
        unique, inverse = np.unique(orig, axis=0, return_inverse=True)
        if len(unique) <= 2048:
            mapped = []
            for row in unique:
                out = _transform_rgba(tuple(float(x) for x in row), kind,
                                      cache)
                mapped.append(out)
            arr = np.asarray(mapped, dtype=float)
            new = arr[inverse.ravel()]
    else:
        new = orig
    try:
        setter(new)
    except Exception:                                  # noqa: BLE001
        return
    try:
        applied[key] = np.asarray(getter(), dtype=float)
    except Exception:                                  # noqa: BLE001
        pass


def _sync_text(text, mode, cache):
    if text is None:
        return
    _sync_color(text, "color", text.get_color, text.set_color, "text",
                mode, cache)
    try:
        patch = text.get_bbox_patch()
    except Exception:                                  # noqa: BLE001
        patch = None
    if patch is not None:
        _sync_color(patch, "face", patch.get_facecolor, patch.set_facecolor,
                    "annot_face", mode, cache)
        _sync_color(patch, "edge", patch.get_edgecolor, patch.set_edgecolor,
                    "edge", mode, cache)


def _sync_line(line, mode, cache):
    _sync_color(line, "color", line.get_color, line.set_color, "line",
                mode, cache)
    _sync_color(line, "mfc", line.get_markerfacecolor,
                line.set_markerfacecolor, "line", mode, cache)
    _sync_color(line, "mec", line.get_markeredgecolor,
                line.set_markeredgecolor, "line", mode, cache)


def _sync_patch(patch, mode, cache, face_kind: str = "data_face"):
    _sync_color(patch, "face", patch.get_facecolor, patch.set_facecolor,
                face_kind, mode, cache)
    _sync_color(patch, "edge", patch.get_edgecolor, patch.set_edgecolor,
                "edge", mode, cache)


def _sync_collection(coll, mode, cache):
    _sync_color_array(coll, "face", coll.get_facecolor, coll.set_facecolor,
                      "data_face", mode, cache)
    _sync_color_array(coll, "edge", coll.get_edgecolor, coll.set_edgecolor,
                      "edge", mode, cache)


def _sync_axes(ax, mode, cache):
    _sync_fixed(ax, "face", ax.get_facecolor, ax.set_facecolor,
                _DARK_BG_AXES, mode)
    for spine in ax.spines.values():
        if not spine.get_visible():
            continue
        _sync_color(spine, "edge", spine.get_edgecolor,
                    spine.set_edgecolor, "edge", mode, cache)
    for axis in (ax.xaxis, ax.yaxis):
        if hasattr(axis, "label"):
            _sync_text(axis.label, mode, cache)
        if hasattr(axis, "offsetText"):
            _sync_text(axis.offsetText, mode, cache)
        for tick in list(axis.get_major_ticks()) + list(
                axis.get_minor_ticks()):
            for lab in (tick.label1, tick.label2):
                if lab is not None and lab.get_visible():
                    _sync_text(lab, mode, cache)
            for line in (tick.tick1line, tick.tick2line):
                if line is not None and line.get_visible():
                    _sync_color(line, "color", line.get_color,
                                line.set_color, "line", mode, cache)
        for gl in axis.get_gridlines():
            _sync_color(gl, "color", gl.get_color, gl.set_color, "grid",
                        mode, cache)
    for title in (ax.title, ax._left_title, ax._right_title):
        _sync_text(title, mode, cache)
    for text in ax.texts:
        _sync_text(text, mode, cache)
    for line in ax.lines:
        _sync_line(line, mode, cache)
    for patch in ax.patches:
        _sync_patch(patch, mode, cache)
    for coll in ax.collections:
        _sync_collection(coll, mode, cache)
    legend = ax.get_legend()
    if legend is not None:
        for text in legend.get_texts():
            _sync_text(text, mode, cache)
        title = legend.get_title()
        if title is not None:
            _sync_text(title, mode, cache)
        frame = legend.get_frame()
        if frame is not None:
            _sync_patch(frame, mode, cache, face_kind="annot_face")


def _sync_figure(fig, mode, cache):
    _sync_fixed(fig, "face", fig.get_facecolor, fig.set_facecolor,
                _DARK_BG_FIG, mode)
    for text in getattr(fig, "texts", []):
        _sync_text(text, mode, cache)
    for legend in getattr(fig, "legends", []) or []:
        for text in legend.get_texts():
            _sync_text(text, mode, cache)
        frame = legend.get_frame()
        if frame is not None:
            _sync_patch(frame, mode, cache, face_kind="annot_face")
    for ax in fig.axes:
        _sync_axes(ax, mode, cache)


def apply_display_theme(fig, mode: str | None = None) -> None:
    """把 figure 的显示颜色套成当前模式（原始论文色保存在 artist 上）。"""
    if fig is None:
        return
    mode = mode or _display_mode
    if mode not in ("light", "dark"):
        mode = "light"
    if mode == "light":
        if not getattr(fig, "_xrd_theme_touched", False):
            return
    cache: dict = {}
    try:
        _sync_figure(fig, mode, cache)
    except Exception:                                  # noqa: BLE001
        # 主题染色绝不能把绘制流程弄崩：失败就保持原样
        return
    fig._xrd_theme_touched = True


def install_display_hooks() -> None:
    """包装 Qt 画布的 draw/draw_idle：每次绘制前按当前主题染色。"""
    global _hooks_installed
    if _hooks_installed:
        return
    try:
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    except Exception:                                  # noqa: BLE001
        return
    if getattr(FigureCanvasQTAgg.draw, "_xrd_theme_wrapped", False):
        _hooks_installed = True
        return
    orig_draw = FigureCanvasQTAgg.draw
    orig_draw_idle = FigureCanvasQTAgg.draw_idle

    def draw(self, *args, **kwargs):
        try:
            apply_display_theme(getattr(self, "figure", None), _display_mode)
        except Exception:                              # noqa: BLE001
            pass
        return orig_draw(self, *args, **kwargs)

    def draw_idle(self, *args, **kwargs):
        try:
            apply_display_theme(getattr(self, "figure", None), _display_mode)
        except Exception:                              # noqa: BLE001
            pass
        return orig_draw_idle(self, *args, **kwargs)

    draw._xrd_theme_wrapped = True
    draw_idle._xrd_theme_wrapped = True
    FigureCanvasQTAgg.draw = draw
    FigureCanvasQTAgg.draw_idle = draw_idle
    _hooks_installed = True


def set_display_mode(mode: str | None) -> None:
    """切换显示层模式并即时重染所有打开的画布。"""
    global _display_mode
    _display_mode = "dark" if mode == "dark" else "light"
    install_display_hooks()
    try:
        from PySide6.QtWidgets import QApplication
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        app = QApplication.instance()
        if app is None:
            return
        seen = set()
        for w in app.allWidgets():
            if not isinstance(w, FigureCanvasQTAgg):
                continue
            fig = getattr(w, "figure", None)
            if fig is None or id(fig) in seen:
                continue
            seen.add(id(fig))
            apply_display_theme(fig, _display_mode)
            try:
                w.draw_idle()
            except Exception:                          # noqa: BLE001
                pass
    except Exception:                                  # noqa: BLE001
        pass


def savefig_paper(fig, *args, **kwargs):
    """导出用：先还原论文白底色，保存完再恢复当前显示主题。"""
    apply_display_theme(fig, "light")
    try:
        return fig.savefig(*args, **kwargs)
    finally:
        if _display_mode == "dark":
            apply_display_theme(fig, "dark")
