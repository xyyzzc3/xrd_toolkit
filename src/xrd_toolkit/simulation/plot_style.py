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
# 夜间提亮变体（2026-12-18 柔和化）：同色相、降饱和/提亮到炭灰底上
SERIES_COLORS_DARK = ("#6f9fd9", "#d6a060", "#63b3a8", "#b08fc6",
                      "#d98078", "#52ad99", "#98a2ab", "#d38a5a")

# 其它论文/静态图色（青绿/Okabe–Ito 等）在夜间的柔和映射；数据色不随照片变
_SERIES_MAP = {c.lower(): d for c, d in zip(SERIES_COLORS,
                                            SERIES_COLORS_DARK)}
_SERIES_MAP.update({
    "#2b6cb0": "#78a9de", "#d94b2b": "#d98478", "#d0544e": "#d9847e",
    "#0072b2": "#6b9fd4", "#d55e00": "#d68e58", "#009e73": "#5ab39e",
    "#e69f00": "#d6ad5f", "#56b4e9": "#86bde2", "#cc79a7": "#c18fb4",
    "#f0e442": "#d9d47f", "#b03030": "#d98078",
})
_TEXT_DARK_EXACT = {"#333333", "#1c2733", "#1f2933", "#111111",
                    "#222222", "#000000"}
_TEXT_MID_EXACT = {"#555555", "#666666", "#777777", "#888888",
                   "#999999", "#aaaaaa"}
_FACE_LIGHT_EXACT = {"#ffffff", "#fefefe", "#fafafa", "#f4f6f9",
                     "#f7f9fb"}

_display_mode = "light"
_hooks_installed = False


def apply_plot_style() -> None:
    """论文日间基线（rcParams）；主题显示由画布显示层叠加。"""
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


def _target_state(mode: str | None = None, *, paper: bool = False):
    """返回 (state, palette)。state: paper / dark / light_derived。

    paper = 论文白底（恢复原始颜色，不染色）；
    dark = 夜间（内置或照片派生）；light_derived = 照片派生的日间。
    """
    if paper:
        return "paper", None
    mode = mode or _display_mode
    if mode not in ("light", "dark"):
        mode = "light"
    try:
        from xrd_toolkit.gui import theme as gui_theme
        active = gui_theme.photo_theme_active()
        if mode == "dark":
            tokens = gui_theme.tokens("dark")
            palette = {
                "mode": "dark", "derived": bool(active),
                "fig": tokens["PLOT_FIG_BG"],
                "axes": tokens["PLOT_AXES_BG"],
                "edge": tokens["PLOT_AXIS_EDGE"],
                "grid": tokens["PLOT_GRID"],
                "text": tokens["PLOT_TEXT"],
                "muted": tokens["PLOT_MUTED"],
                "annot": tokens["PLOT_ANNOT_BG"],
            }
            return "dark", palette
        if active:
            tokens = gui_theme.tokens("light")
            palette = {
                "mode": "light", "derived": True,
                "fig": tokens["PLOT_FIG_BG"],
                "axes": tokens["PLOT_AXES_BG"],
                "edge": tokens["PLOT_AXIS_EDGE"],
                "grid": tokens["PLOT_GRID"],
                "text": tokens["PLOT_TEXT"],
                "muted": tokens["PLOT_MUTED"],
                "annot": tokens["PLOT_ANNOT_BG"],
            }
            return "light_derived", palette
    except Exception:                                  # noqa: BLE001
        pass
    return "paper", None


def _transform_rgba(rgba, kind: str, state: str, palette: dict,
                    cache: dict | None = None):
    r, g, b, a = rgba
    if a <= 0.0:
        return rgba
    hexv = _rgb_to_hex(r, g, b).lower()
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    _, sat, _ = colorsys.rgb_to_hsv(r, g, b)

    if kind == "bg_figure":
        return (*_hex_to_rgb(palette["fig"]), a)
    if kind == "bg_axes":
        return (*_hex_to_rgb(palette["axes"]), a)

    if state == "light_derived":
        # 照片派生的日间：只染背景/坐标/网格/文字/注解底，数据色原样保留
        if kind in ("line", "edge", "data_face", "face"):
            return rgba
        if kind in ("spine", "tick_line"):
            if (hexv in ("#5b6773", "#000000", "#333333", "#1c2733")
                    or (sat <= 0.22 and lum < 0.58)):
                return (*_hex_to_rgb(palette["edge"]), a)
            return rgba
        if kind == "grid":
            if sat <= 0.28 and lum >= 0.45:
                return (*_hex_to_rgb(palette["grid"]), a)
            return rgba
        if kind == "text":
            if hexv in _TEXT_DARK_EXACT or (sat <= 0.20 and lum < 0.35):
                return (*_hex_to_rgb(palette["text"]), a)
            if hexv in _TEXT_MID_EXACT or (sat <= 0.16
                                           and 0.35 <= lum < 0.72):
                return (*_hex_to_rgb(palette["muted"]), a)
            return rgba
        if kind == "annot_face":
            if hexv in _FACE_LIGHT_EXACT or (lum >= 0.78 and sat <= 0.22):
                return (*_hex_to_rgb(palette["annot"]), a)
            return rgba
        if kind in ("annot_edge", "legend_edge"):
            if sat <= 0.20 and lum >= 0.55:
                return (*_hex_to_rgb(palette["grid"]), a)
            return rgba
        return rgba

    # ── 夜间（内置或照片派生）──────────────────────────────
    if kind == "grid":
        _, s2, v2 = colorsys.rgb_to_hsv(r, g, b)
        if v2 >= 0.30 and s2 <= 0.45:
            return (*_hex_to_rgb(palette["grid"]), a)
        return rgba
    if kind == "data_face":
        # 数据填充/色标色块：彩色原样保留；只有中性浅底压成夜色底
        if sat <= 0.12 and lum >= 0.80:
            return (*_hex_to_rgb(palette["annot"]), a)
        if lum < 0.20:
            return (*_mix((r, g, b), (1.0, 1.0, 1.0), 0.18), a)
        return rgba

    # 精确映射（动态取当前夜间调色板，照片派生时跟着柔和色走）
    mapped = None
    if kind == "text":
        if hexv in _TEXT_DARK_EXACT:
            mapped = palette["text"]
        elif hexv in _TEXT_MID_EXACT:
            mapped = palette["muted"]
        else:
            mapped = _SERIES_MAP.get(hexv)
    elif kind in ("line", "edge", "spine", "tick_line",
                  "annot_edge", "legend_edge"):
        if hexv in ("#333333", "#1c2733"):
            mapped = palette["text"]
        elif hexv == "#000000":
            mapped = palette["text"]
        elif hexv in ("#555555", "#666666", "#777777", "#888888",
                      "#999999", "#aaaaaa"):
            mapped = palette["muted"]
        elif hexv == "#5b6773":
            mapped = palette["edge"]
        elif hexv == "#d9e0e8":
            mapped = palette["grid"]
        else:
            mapped = _SERIES_MAP.get(hexv)
    elif kind in ("face", "annot_face"):
        if hexv in _FACE_LIGHT_EXACT:
            mapped = palette["annot"]
    else:
        mapped = _SERIES_MAP.get(hexv)
    if mapped is not None:
        return (*_hex_to_rgb(mapped), a)

    if kind in ("face", "annot_face"):
        if lum >= 0.80 and sat <= 0.25:
            return (*_hex_to_rgb(palette["annot"]), a)
        if lum >= 0.65 and sat <= 0.45:              # 浅色底纹/高亮带
            base = _hex_to_rgb(palette["axes"])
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


def _transform_color(orig, kind: str, state: str, palette: dict,
                     cache: dict | None = None):
    rgba = _to_rgba(orig)
    if rgba is None or rgba[3] <= 0.0:
        return orig
    key = (kind, state, _rgb_to_hex(*rgba[:3]), round(rgba[3], 3))
    if cache is not None and key in cache:
        return cache[key]
    out_rgba = _transform_rgba(rgba, kind, state, palette, cache)
    out = _finish(out_rgba, orig)
    if cache is not None:
        cache[key] = out
    return out


# ── artist 颜色同步（原始色存 artist）──────────────────────────
def _sync_color(obj, key, getter, setter, kind: str, state: str,
                palette, cache):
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
    new = (orig if state == "paper"
           else _transform_color(orig, kind, state, palette, cache))
    try:
        setter(new)
    except Exception:                                  # noqa: BLE001
        return
    try:
        applied[key] = _norm(getter())
    except Exception:                                  # noqa: BLE001
        pass


def _sync_fixed(obj, key, getter, setter, palette_color: str | None,
                state: str):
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
    if state != "paper" and palette_color:
        rgba = _to_rgba(palette_color)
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


def _sync_color_array(obj, key, getter, setter, kind, state, palette,
                      cache):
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
    if state != "paper":
        new = orig.copy()
        unique, inverse = np.unique(orig, axis=0, return_inverse=True)
        if len(unique) <= 2048:
            mapped = []
            for row in unique:
                out = _transform_rgba(tuple(float(x) for x in row), kind,
                                      state, palette, cache)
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


def _sync_text(text, state, palette, cache):
    if text is None:
        return
    _sync_color(text, "color", text.get_color, text.set_color, "text",
                state, palette, cache)
    try:
        patch = text.get_bbox_patch()
    except Exception:                                  # noqa: BLE001
        patch = None
    if patch is not None:
        _sync_color(patch, "face", patch.get_facecolor, patch.set_facecolor,
                    "annot_face", state, palette, cache)
        _sync_color(patch, "edge", patch.get_edgecolor, patch.set_edgecolor,
                    "annot_edge", state, palette, cache)


def _sync_line(line, state, palette, cache):
    _sync_color(line, "color", line.get_color, line.set_color, "line",
                state, palette, cache)
    _sync_color(line, "mfc", line.get_markerfacecolor,
                line.set_markerfacecolor, "line", state, palette, cache)
    _sync_color(line, "mec", line.get_markeredgecolor,
                line.set_markeredgecolor, "line", state, palette, cache)


def _sync_patch(patch, state, palette, cache,
                face_kind: str = "data_face", edge_kind: str = "edge"):
    _sync_color(patch, "face", patch.get_facecolor, patch.set_facecolor,
                face_kind, state, palette, cache)
    _sync_color(patch, "edge", patch.get_edgecolor, patch.set_edgecolor,
                edge_kind, state, palette, cache)


def _sync_collection(coll, state, palette, cache):
    _sync_color_array(coll, "face", coll.get_facecolor, coll.set_facecolor,
                      "data_face", state, palette, cache)
    _sync_color_array(coll, "edge", coll.get_edgecolor, coll.set_edgecolor,
                      "edge", state, palette, cache)


def _sync_axes(ax, state, palette, cache):
    _sync_fixed(ax, "face", ax.get_facecolor, ax.set_facecolor,
                palette["axes"] if palette is not None else None, state)
    for spine in ax.spines.values():
        if not spine.get_visible():
            continue
        _sync_color(spine, "edge", spine.get_edgecolor,
                    spine.set_edgecolor, "spine", state, palette, cache)
    for axis in (ax.xaxis, ax.yaxis):
        if hasattr(axis, "label"):
            _sync_text(axis.label, state, palette, cache)
        if hasattr(axis, "offsetText"):
            _sync_text(axis.offsetText, state, palette, cache)
        for tick in list(axis.get_major_ticks()) + list(
                axis.get_minor_ticks()):
            for lab in (tick.label1, tick.label2):
                if lab is not None and lab.get_visible():
                    _sync_text(lab, state, palette, cache)
            for line in (tick.tick1line, tick.tick2line):
                if line is not None and line.get_visible():
                    _sync_color(line, "color", line.get_color,
                                line.set_color, "tick_line", state, palette,
                                cache)
        for gl in axis.get_gridlines():
            _sync_color(gl, "color", gl.get_color, gl.set_color, "grid",
                        state, palette, cache)
    for title in (ax.title, ax._left_title, ax._right_title):
        _sync_text(title, state, palette, cache)
    for text in ax.texts:
        _sync_text(text, state, palette, cache)
    for line in ax.lines:
        _sync_line(line, state, palette, cache)
    for patch in ax.patches:
        _sync_patch(patch, state, palette, cache)
    for coll in ax.collections:
        _sync_collection(coll, state, palette, cache)
    legend = ax.get_legend()
    if legend is not None:
        for text in legend.get_texts():
            _sync_text(text, state, palette, cache)
        title = legend.get_title()
        if title is not None:
            _sync_text(title, state, palette, cache)
        frame = legend.get_frame()
        if frame is not None:
            _sync_patch(frame, state, palette, cache,
                        face_kind="annot_face", edge_kind="legend_edge")


def _sync_figure(fig, state, palette, cache):
    _sync_fixed(fig, "face", fig.get_facecolor, fig.set_facecolor,
                palette["fig"] if palette is not None else None, state)
    for text in getattr(fig, "texts", []):
        _sync_text(text, state, palette, cache)
    for legend in getattr(fig, "legends", []) or []:
        for text in legend.get_texts():
            _sync_text(text, state, palette, cache)
        frame = legend.get_frame()
        if frame is not None:
            _sync_patch(frame, state, palette, cache,
                        face_kind="annot_face", edge_kind="legend_edge")
    for ax in fig.axes:
        _sync_axes(ax, state, palette, cache)


def apply_display_theme(fig, mode: str | None = None, *,
                        paper: bool = False) -> None:
    """把 figure 的显示颜色套成当前模式/论文白底（原始色存 artist 上）。"""
    if fig is None:
        return
    state, palette = _target_state(mode, paper=paper)
    if state == "paper":
        if not getattr(fig, "_xrd_theme_touched", False):
            return
        try:
            _sync_figure(fig, "paper", None, {})
        except Exception:                              # noqa: BLE001
            return
        fig._xrd_theme_touched = False
        return
    cache: dict = {}
    try:
        _sync_figure(fig, state, palette, cache)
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
    """导出用：强制还原论文白底，保存完再恢复当前显示主题。"""
    apply_display_theme(fig, paper=True)
    try:
        return fig.savefig(*args, **kwargs)
    finally:
        apply_display_theme(fig, _display_mode)
