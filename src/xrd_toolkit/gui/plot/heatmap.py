"""多文件热图：行/列组装、绘制、刷新、行点选。

2026-10-21 从 plot_compare.py 原样搬出（只改结构，不动逻辑）。
plot_compare 再导出，tests/scripts 照旧经 gui_plot_compare 取用。
"""
from pathlib import Path

import numpy as np
from matplotlib.colors import LogNorm, Normalize
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QMainWindow, QPushButton, QSizePolicy,
    QWidget)

from xrd_toolkit.gui import sources as gui_sources
from xrd_toolkit.gui import theme
from xrd_toolkit.gui.panel_state import (
    _apply_auto_heatlim, _AUX_GID_PREFIX, _auto_y_range, _content,
    _display_snapshot, _drop_pending_display, _heat_shown, _log,
    _panel_param, _param_box_set, _proc_curve, _refresh_pending_labels,
    _resolve_cmap, _set_focus, _stash_pending_display)
from xrd_toolkit.gui.plot.figure_style import apply_plot_style
from xrd_toolkit.simulation.plot_style import (
    polish_axes, polish_colorbar)
from xrd_toolkit.gui.plot.compare import (
    _aggregate_snapshot, _preview_names, _raw_not_ready, _redraw_compare,
    _short_labels, _sources_mix)
from xrd_toolkit.gui.plot_panels import (
    _apply_text_guards, _connect_axis_sync, _open_plot_panel, _refresh_home,
    _snapshot_canvas)
from xrd_toolkit.gui.plot_views import _apply_plain_view, _ready_curve


def _assemble_heatmap(results):
    """把 [(样品名, tth, intensity), ...] 对齐成强度矩阵（纯函数）。

    横轴 = 2θ、纵轴 = 样品（文件列表顺序）、颜色 = 强度。2θ 网格
    以第一个文件的网格为准；别的文件网格不一致（点数/区间不同）
    就 np.interp 重插值到第一网格（视图只求对齐，误差可忽略）——
    是否重插值由返回的 interp 标志报告，调用方记日志。结果空 / 网
    格空（0 点）返回 None。
    """
    if not results:
        return None
    x = np.asarray(results[0][1], dtype=float)
    if x.size < 2:
        return None   # 0/1 个点画不出 extent（imshow 至少要一段区间）
    rows = []
    interp = False
    for name, t, intensity in results:
        ti = np.asarray(t, dtype=float)
        vi = np.asarray(intensity, dtype=float)
        if ti.shape != x.shape or not np.allclose(ti, x, atol=1e-12):
            interp = True
            vi = np.interp(x, ti, vi)   # t 由引擎保证升序
        rows.append(vi)
    return x, np.vstack(rows), [r[0] for r in results], interp

def _heat_controls(dock):
    content = _content(dock)
    return getattr(content, "heat_controls", None)


def _heat_apply_layout(content, mode: str):
    """按热图显示模式重建坐标轴（清图后调用）。

    normal = 原来的单张全宽热图（1 个轴 + 普通 colorbar）；replay =
    左热图 + 独立颜色条列 + 右侧等宽伴随 1D 曲线（两图 2θ 对齐）。
    """
    fig = content.figure
    fig.clear()
    # 固定坐标轴几何：关闭 tight_layout 自动布局，否则回放/换行时伴随
    # 1D 的 y 刻度位数变化会触发 tight_layout 重算边距，坐标轴跟着左右
    # 浮动（2026-12-31 用户："热图动的时候 1d 的坐标轴不应该动"）。
    try:
        fig.set_layout_engine("none")
    except Exception:                                  # noqa: BLE001
        pass
    canvas = getattr(content, "canvas", None)
    if mode == "replay":
        gs = fig.add_gridspec(
            1, 5, width_ratios=(1.0, 0.035, 0.055, 0.30, 1.0), wspace=0.0)
        ax = fig.add_subplot(gs[0, 0])
        cax = fig.add_subplot(gs[0, 2])
        ax_curve = fig.add_subplot(gs[0, 4])
        ax_curve.set_xlabel("2θ (°)")
        ax_curve.set_ylabel("Intensity (counts)")
        polish_axes(ax_curve)
        fig.subplots_adjust(left=0.11, right=0.91, bottom=0.17,
                            top=0.86, wspace=0.0, hspace=0.0)
        attrs = {"axes_heat": ax, "axes_heat_cbar": cax,
                 "axes_heat_curve": ax_curve}
    else:
        ax = fig.add_subplot(111)
        fig.subplots_adjust(left=0.14, right=0.95, bottom=0.16,
                            top=0.86)
        attrs = {"axes_heat": ax}
    for obj in (content, canvas):
        if obj is None:
            continue
        for name in ("axes_heat", "axes_heat_cbar", "axes_heat_curve"):
            if name in attrs:
                setattr(obj, name, attrs[name])
            elif hasattr(obj, name):
                try:
                    delattr(obj, name)
                except AttributeError:
                    pass
    return ax


def _heat_timer(dock):
    ctrls = _heat_controls(dock)
    return getattr(ctrls, "_heat_timer", None) if ctrls is not None else None


def _heat_speed_ms(dock) -> int:
    ctrls = _heat_controls(dock)
    combo = getattr(ctrls, "heat_speed_combo", None) if ctrls else None
    try:
        return int(combo.currentData()) if combo is not None else 500
    except (TypeError, ValueError):
        return 500


def _sync_heat_controls(window: QMainWindow, dock) -> None:
    """同步播放条：行号、按钮可用性、播放/暂停文字。"""
    if dock is None:
        return
    ctrls = _heat_controls(dock)
    if ctrls is None:
        return
    rows = getattr(dock, "heat_rows", None) or []
    sel = getattr(dock, "heat_selected", None)
    n = len(rows)
    timer = getattr(ctrls, "_heat_timer", None)
    playing = bool(timer is not None and timer.isActive())
    play = getattr(ctrls, "heat_play_btn", None)
    prev = getattr(ctrls, "heat_prev_btn", None)
    nxt = getattr(ctrls, "heat_next_btn", None)
    lab = getattr(ctrls, "heat_counter_label", None)
    if play is not None:
        play.setEnabled(bool(n))
        play.setText("⏸ 暂停" if playing else "▶ 播放")
    if prev is not None:
        prev.setEnabled(bool(n) and sel is not None and sel > 0)
    if nxt is not None:
        nxt.setEnabled(bool(n) and (sel is None or sel < n - 1))
    if lab is not None:
        lab.setText(f"行 {sel + 1}/{n}" if (n and sel is not None)
                    else f"行 0/{n}")


def build_heat_controls(window: QMainWindow, key: str, content) -> QWidget:
    """热图面板的播放条（标题栏下方）：播放/暂停、上一行/下一行、速度、行号。"""
    controls = QWidget(content)
    controls.setObjectName("heatControls")
    controls.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    controls.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Fixed)
    lay = QHBoxLayout(controls)
    lay.setContentsMargins(6, 2, 6, 2)
    lay.setSpacing(4)
    play_btn = QPushButton("▶ 播放")
    play_btn.setObjectName("heat_play_btn")
    play_btn.setToolTip("从当前行开始逐行播放到末行；到末行后再点从第 0 行重播")
    prev_btn = QPushButton("◀ 上一行")
    prev_btn.setObjectName("heat_prev_btn")
    prev_btn.setToolTip("回到上一行")
    next_btn = QPushButton("下一行 ▶")
    next_btn.setObjectName("heat_next_btn")
    next_btn.setToolTip("前进到下一行")
    speed_label = QLabel("速度")
    theme.hint(speed_label)
    speed_combo = QComboBox()
    speed_combo.setObjectName("heat_speed_combo")
    speed_combo.addItem("慢", 1000)
    speed_combo.addItem("中", 500)
    speed_combo.addItem("快", 250)
    speed_combo.setCurrentIndex(1)
    speed_combo.setToolTip("每行停留时间：慢 1.0 秒 / 中 0.5 秒 / 快 0.25 秒")
    counter = QLabel("行 0/0")
    counter.setObjectName("heat_row_label")
    theme.hint(counter)
    lay.addWidget(play_btn)
    lay.addWidget(prev_btn)
    lay.addWidget(next_btn)
    lay.addSpacing(4)
    lay.addWidget(speed_label)
    lay.addWidget(speed_combo)
    lay.addStretch(1)
    lay.addWidget(counter)
    controls.heat_play_btn = play_btn
    controls.heat_prev_btn = prev_btn
    controls.heat_next_btn = next_btn
    controls.heat_speed_combo = speed_combo
    controls.heat_counter_label = counter
    for btn in (play_btn, prev_btn, next_btn):
        btn.setEnabled(False)
    timer = QTimer(controls)
    timer.timeout.connect(lambda: _heat_play_tick(window, key))
    controls._heat_timer = timer
    play_btn.clicked.connect(lambda: _heat_play_toggle(window, key))
    prev_btn.clicked.connect(lambda: _heat_step_row(window, key, -1))
    next_btn.clicked.connect(lambda: _heat_step_row(window, key, 1))
    speed_combo.currentIndexChanged.connect(
        lambda _i: _heat_speed_changed(window, key))
    content.heat_controls = controls
    theme.style(controls, lambda t: (
        "QWidget#heatControls { background: " + t["SURFACE"] + ";"
        " border-bottom: 1px solid " + t["BORDER"] + "; }"))
    return controls


def _heat_clear_selection_artists(dock) -> None:
    for art in getattr(dock, "_heat_sel_artists", ()) or ():
        try:
            art.remove()
        except Exception:                              # noqa: BLE001
            pass
    dock._heat_sel_artists = []


def _heat_update_selection_artists(dock, ax=None) -> None:
    """在热图上画选中行高亮（横带 + 亮线）。重画/选行都可调用。"""
    content = _content(dock)
    if ax is None:
        ax = getattr(content, "axes_heat", None)
    _heat_clear_selection_artists(dock)
    rows = getattr(dock, "heat_rows", None) or []
    sel = getattr(dock, "heat_selected", None)
    if ax is None or sel is None or not (0 <= sel < len(rows)):
        return
    try:
        band = ax.axhspan(sel - 0.5, sel + 0.5, facecolor="#38bdf8",
                          alpha=0.12, lw=0, zorder=5)
        line = ax.axhline(sel, color="#38bdf8", lw=1.4, alpha=0.95,
                          zorder=6)
        line.set_gid(_AUX_GID_PREFIX + "heat_selection")
        dock._heat_sel_artists = [band, line]
    except Exception:                                  # noqa: BLE001
        dock._heat_sel_artists = []


def _heat_sync_curve_xlim(window: QMainWindow, dock) -> None:
    """热图 x 范围变了 → 右侧伴随 1D 图同步同一段 2θ。"""
    content = _content(dock)
    cax = getattr(content, "axes_heat_curve", None)
    ax = getattr(content, "axes_heat", None)
    if cax is None or ax is None:
        return
    try:
        lo, hi = ax.get_xlim()
        clo, chi = cax.get_xlim()
        if abs(clo - lo) > 1e-12 or abs(chi - hi) > 1e-12:
            cax.set_xlim(lo, hi)
    except Exception:                                  # noqa: BLE001
        pass


def _heat_sync_heat_xlim(window: QMainWindow, dock) -> None:
    """伴随 1D 图的 x 范围变了 → 热图同步同一段 2θ（两图横轴相同）。"""
    content = _content(dock)
    cax = getattr(content, "axes_heat_curve", None)
    ax = getattr(content, "axes_heat", None)
    if cax is None or ax is None:
        return
    try:
        lo, hi = cax.get_xlim()
        hlo, hhi = ax.get_xlim()
        if abs(hlo - lo) > 1e-12 or abs(hhi - hi) > 1e-12:
            ax.set_xlim(lo, hi)
    except Exception:                                  # noqa: BLE001
        pass


def heat_companion_figure(dock):
    """把热图回放模式右侧的伴随 1D 复制成一张独立 Figure（供画图工作台编辑）。

    不引用源坐标轴对象：只取当前选中行的 tth/强度、标题/轴标签/线样式与
    范围，生成全新 Figure，画图工作台改它不会回写/扰动热图面板。
    """
    content = _content(dock)
    src_ax = getattr(content, "axes_heat_curve", None)
    rows = getattr(dock, "heat_rows", None) or []
    sel = getattr(dock, "heat_selected", None)
    if src_ax is None or sel is None or not (0 <= sel < len(rows)):
        return None
    if not getattr(src_ax, "lines", None):
        return None
    try:
        from matplotlib.figure import Figure
        src_fig = getattr(content, "figure", None)
        size = (tuple(src_fig.get_size_inches())
                if src_fig is not None else (5.0, 3.0))
        fig = Figure(figsize=size,
                     dpi=float(getattr(src_fig, "dpi", 100.0) or 100.0))
        ax = fig.add_subplot(111)
        line = src_ax.lines[0]
        xd = np.asarray(line.get_xdata(), dtype=float)
        yd = np.asarray(line.get_ydata(), dtype=float)
        if xd.size < 2 or yd.size != xd.size:
            stem, tth, y = rows[sel]
            xd = np.asarray(tth, dtype=float)
            yd = np.asarray(y, dtype=float)
        ax.plot(xd, yd, "-",
                lw=float(line.get_linewidth() or 1.2),
                color=line.get_color() or "#2a78d6")
        stem = str(rows[sel][0]) if isinstance(rows[sel], (tuple, list)) else ""
        ax.set_title(src_ax.get_title() or f"{stem}  ·  {sel + 1}/{len(rows)}",
                     fontsize=9.5)
        ax.set_xlabel(src_ax.get_xlabel() or "2θ (°)")
        ax.set_ylabel(src_ax.get_ylabel() or "Intensity (counts)")
        try:
            ax.set_xlim(src_ax.get_xlim())
            ax.set_ylim(src_ax.get_ylim())
        except Exception:                              # noqa: BLE001
            pass
        polish_axes(ax)
        return fig
    except Exception:                                  # noqa: BLE001
        return None


def _heat_curve_ylim(dock):
    """伴随 1D 的固定 y 范围（整份热图所有行共用一个）。

    回放/换行时若每行各自 autoscale，强度高的帧刻度位数变、强度低的帧又
    缩回去，看起来就是"1D 的坐标轴一直在动"（2026-12-31 用户）。这里一次
    算好整份数据的全局范围并缓存，播放全程 y 轴数字/刻度保持不动。
    """
    cached = getattr(dock, "_heat_curve_ylim", None)
    if cached is not None:
        return cached
    rows = getattr(dock, "heat_rows", None) or []
    lo = float("inf")
    hi = float("-inf")
    for row in rows:
        try:
            arr = np.asarray(row[2], dtype=float)
        except (TypeError, ValueError, IndexError):
            continue
        finite = arr[np.isfinite(arr)]
        if finite.size:
            lo = min(lo, float(finite.min()))
            hi = max(hi, float(finite.max()))
    if not (np.isfinite(lo) and np.isfinite(hi)):
        return None
    if hi <= lo:
        hi = lo + 1.0
    pad = (hi - lo) * 0.06
    cached = (lo - pad, hi + pad)
    try:
        dock._heat_curve_ylim = cached
    except Exception:                                  # noqa: BLE001
        pass
    return cached


def _heat_draw_companion(window: QMainWindow, dock) -> None:
    """右侧伴随 1D 曲线：原地更新当前选中行（不清空坐标轴）。

    播放/换行只更新的 line 数据与标题，不 ax.clear()、不重算布局；
    y 刻度位数变化不会让坐标轴位置左右浮动（见 _heat_apply_layout 的
    固定布局）。
    """
    content = _content(dock)
    ax = getattr(content, "axes_heat_curve", None)
    if ax is None:
        return
    rows = getattr(dock, "heat_rows", None) or []
    sel = getattr(dock, "heat_selected", None)
    if not getattr(ax, "_heat_companion_ready", False):
        ax.clear()
        polish_axes(ax)
        ax.set_xlabel("2θ (°)")
        ax.set_ylabel("Intensity (counts)")
        try:
            ax.callbacks.connect(
                "xlim_changed",
                lambda _ax, w=window, d=dock: _heat_sync_heat_xlim(w, d))
        except Exception:                              # noqa: BLE001
            pass
        ax._heat_companion_ready = True
        ax._heat_profile_line = None
        ax._heat_placeholder = None
    line = getattr(ax, "_heat_profile_line", None)
    if sel is not None and 0 <= sel < len(rows):
        stem, tth, y = rows[sel]
        if line is None:
            text = getattr(ax, "_heat_placeholder", None)
            if text is not None:
                try:
                    text.remove()
                except Exception:                      # noqa: BLE001
                    pass
                ax._heat_placeholder = None
            line, = ax.plot(tth, y, "-", lw=1.2, color="#2a78d6")
            ax._heat_profile_line = line
        else:
            line.set_data(tth, y)
        ax.set_title(f"{stem}  ·  {sel + 1}/{len(rows)}", fontsize=9.5)
        ylim = _heat_curve_ylim(dock)
        if ylim is not None:
            ax.set_ylim(*ylim)
        heat_ax = getattr(content, "axes_heat", None)
        if heat_ax is not None:
            try:
                ax.set_xlim(heat_ax.get_xlim())
            except Exception:                          # noqa: BLE001
                pass
    else:
        if line is not None:
            line.set_data([], [])
        if getattr(ax, "_heat_placeholder", None) is None:
            ax._heat_placeholder = ax.text(
                0.5, 0.5, "Click a heatmap row\nto view its 1D curve",
                ha="center", va="center", transform=ax.transAxes,
                color="#6b7280", fontsize=9.0)
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title("1D profile", fontsize=9)


def _heat_select_row(window: QMainWindow, key: str, row: int,
                     *, log: bool = False) -> None:
    """选中热图一行：更新高亮 + 右侧 1D 曲线 + 播放条，不重算数据。"""
    dock = window.plot_docks.get(key)
    if dock is None:
        return
    rows = getattr(dock, "heat_rows", None) or []
    if not rows:
        return
    row = max(0, min(int(row), len(rows) - 1))
    dock.heat_selected = row
    if getattr(_content(dock), "_heat_layout_mode", "normal") == "replay":
        _heat_update_selection_artists(dock)
        _heat_draw_companion(window, dock)
    _sync_heat_controls(window, dock)
    canvas = getattr(_content(dock), "canvas", None)
    if canvas is not None:
        canvas.draw_idle()
    if log:
        _log(window, f"热图选中：第 {row + 1}/{len(rows)} 行 · {rows[row][0]}")


def _heat_pause_playback(window: QMainWindow, key: str) -> None:
    dock = window.plot_docks.get(key)
    if dock is None:
        return
    timer = _heat_timer(dock)
    if timer is not None and timer.isActive():
        timer.stop()
    _sync_heat_controls(window, dock)


def _heat_play_toggle(window: QMainWindow, key: str) -> None:
    dock = window.plot_docks.get(key)
    if dock is None:
        return
    rows = getattr(dock, "heat_rows", None) or []
    timer = _heat_timer(dock)
    if timer is None or not rows:
        return
    if getattr(_content(dock), "_heat_layout_mode", "normal") != "replay":
        return
    if timer.isActive():
        _heat_pause_playback(window, key)
        return
    sel = getattr(dock, "heat_selected", None)
    # 末行再点播放 → 从第 0 行重播；未选行也从 0 开始
    if sel is None or sel >= len(rows) - 1:
        _heat_select_row(window, key, 0, log=False)
    if len(rows) <= 1:
        _sync_heat_controls(window, dock)
        return
    timer.setInterval(_heat_speed_ms(dock))
    timer.start()
    _sync_heat_controls(window, dock)


def _heat_play_tick(window: QMainWindow, key: str) -> None:
    dock = window.plot_docks.get(key)
    if dock is None:
        return
    rows = getattr(dock, "heat_rows", None) or []
    if not rows:
        _heat_pause_playback(window, key)
        return
    sel = getattr(dock, "heat_selected", None)
    nxt = 0 if sel is None else sel + 1
    if nxt >= len(rows):
        _heat_pause_playback(window, key)
        return
    _heat_select_row(window, key, nxt, log=False)
    if nxt >= len(rows) - 1:
        _heat_pause_playback(window, key)


def _heat_step_row(window: QMainWindow, key: str, delta: int) -> None:
    dock = window.plot_docks.get(key)
    if dock is None:
        return
    rows = getattr(dock, "heat_rows", None) or []
    if not rows:
        return
    _heat_pause_playback(window, key)
    sel = getattr(dock, "heat_selected", None)
    if sel is None:
        new = 0
    else:
        new = max(0, min(len(rows) - 1, sel + delta))
    _heat_select_row(window, key, new, log=False)


def _heat_speed_changed(window: QMainWindow, key: str) -> None:
    dock = window.plot_docks.get(key)
    if dock is None:
        return
    timer = _heat_timer(dock)
    if timer is not None and timer.isActive():
        timer.setInterval(_heat_speed_ms(dock))


def _heat_row_press(window: QMainWindow, key: str, event) -> None:
    """热图按下：只在热图坐标轴内、记候选行（拖动 >5px 算平移）。"""
    if event.inaxes is None or event.button != 1:
        return
    dock = window.plot_docks.get(key)
    if dock is None:
        return
    heat_ax = getattr(_content(dock), "axes_heat", None)
    if heat_ax is None or event.inaxes is not heat_ax:
        return
    rows = getattr(dock, "heat_rows", None) or []
    n = len(rows)
    if not n:
        return
    y = event.ydata
    row = int(round(y))
    if not (0 <= row < n) or abs(y - row) > 0.5:
        return   # 点在行缝/图外：不算
    dock._heat_press = (event.x, event.y, row)


def _heat_row_release(window: QMainWindow, key: str, event) -> None:
    """热图松开：短按 = 选中该行并在右侧显示对应 1D 曲线；拖动 = 平移。"""
    dock = window.plot_docks.get(key)
    if dock is None:
        return
    info = getattr(dock, "_heat_press", None)
    dock._heat_press = None
    if info is None:
        return
    x0, y0, row = info
    if (event.x - x0) ** 2 + (event.y - y0) ** 2 > 5 ** 2:
        return   # 拖过了 = 平移手势，不是点击
    if getattr(_content(dock), "_heat_layout_mode", "normal") != "replay":
        return   # 普通热图保持原来的用法：点行不切换/不显示伴随曲线
    _heat_pause_playback(window, key)
    _heat_select_row(window, key, row, log=True)


def _draw_heatmap(window: QMainWindow, dock, tth, matrix, stems) -> None:
    """在热图面板画出强度热图（只允许主线程调用）。

    样式：imshow 行 = 样品（origin=lower，列表第一个文件在最下）、
    列 = 2θ，颜色 = 强度，右侧颜色条。显示参数读该面板自己的快照
    （_panel_param）：热图色图 / 热图归一化（_heat_shown 三模式，
    只动显示数据）/ 热图对数（LogNorm，弱峰抬起来）/ 热图自动范围
    （自动 = 显示矩阵 1%/99.9% 分位，置灰框只读展示，同 2D 对比度
    套路；手动 = 手填上下限）。颜色条同 2D：重画先拆旧的（ax.clear
    不清 colorbar）。
    """
    content = _content(dock)
    heat_mode = str(_panel_param(window, dock, "热图模式", "normal") or "normal")
    if heat_mode not in ("normal", "replay"):
        heat_mode = "normal"
    old_ax = getattr(content, "axes_heat", None)
    layout_changed = (getattr(content, "_heat_layout_mode", None) != heat_mode
                      or old_ax is None)
    old_texts = None
    if layout_changed:
        if old_ax is not None:
            old_texts = (old_ax.get_title(), old_ax.get_xlabel(),
                         old_ax.get_ylabel())
        _heat_clear_selection_artists(dock)
        _heat_apply_layout(content, heat_mode)
        dock._heat_colorbar = None
        content._heat_layout_mode = heat_mode
    controls = getattr(content, "heat_controls", None)
    if controls is not None:
        controls.setVisible(heat_mode == "replay")
    if heat_mode == "normal":
        timer = _heat_timer(dock)
        if timer is not None and timer.isActive():
            timer.stop()
    ax = content.axes_heat
    keep_title, keep_xlabel, keep_ylabel, keep_scale, old_lines = \
        _snapshot_canvas(ax)
    if old_texts is not None:
        keep_title, keep_xlabel, keep_ylabel = old_texts
    prev_limits = getattr(window, "_setting_limits", False)   # save/restore（同 _draw_1d）
    window._setting_limits = True
    try:
        _heat_clear_selection_artists(dock)
        ax.clear()
        cmap = _panel_param(window, dock, "热图色图", "magma")
        mode = _panel_param(window, dock, "热图归一化", "off")
        log_c = _panel_param(window, dock, "热图对数", False)
        shown = _heat_shown(matrix, mode)
        auto = _panel_param(window, dock, "热图自动范围", True)
        if auto:
            vmin, vmax = _auto_y_range(shown, log_c)
            if window.plot_docks.get(window.focus_panel) is dock:
                # 回填挂旗标（_refresh_heat 就接在这几个框上）：裸 setValue
                # 会触发即改即画钩子重入本函数（同 _draw_1d 的那条病）
                _param_box_set(window, "热图下限", vmin)
                _param_box_set(window, "热图上限", vmax)
        else:
            vmin = _panel_param(window, dock, "热图下限", 1.0)
            vmax = _panel_param(window, dock, "热图上限", 100000.0)
            if vmax <= vmin:
                vmax = vmin * 10.0   # 手填区间不合法时兜底
        if log_c:
            vmin = max(vmin, 1e-12)   # LogNorm 画不出 ≤0
            vmax = max(vmax, vmin * 10.0)
        norm = LogNorm(vmin=vmin, vmax=vmax) if log_c \
            else Normalize(vmin=vmin, vmax=vmax)
        n = matrix.shape[0]
        im = ax.imshow(shown, aspect="auto", origin="lower",
                       cmap=_resolve_cmap(cmap), norm=norm,
                       extent=[float(tth[0]), float(tth[-1]),
                               -0.5, n - 0.5])
        if _panel_param(window, dock, "热图显示数据名", False):
            ax.set_yticks(range(n))
            ax.set_yticklabels(_short_labels(stems, ax),
                               fontsize=(8 if n <= 20 else 6.5))
        else:
            # 行名默认关、由「热图显示」小节自己的 [显示数据名] 管
            # （2026-10-12 "甲，拆开"：原先是「对比显示」小节那把四处
            # 一起管，看热图参数够不着它）；行照样认得出——悬停读数读的
            # 是行名，与刻度无关
            ax.set_yticks([])
        # 视图窗口：与 1D/对比同一套口径（缩放/平移写回快照，重画按它摆回去）
        #
        # 用户 2026-09-28："热图和对比图的画框放大还是有bug"——热图这里原本
        # **从不设坐标范围**，只 imshow 一把；而 imshow 会自己 autoscale，
        # 于是任何一次重画（[应用]、改色图/归一化、重出图）都把缩放顶掉 ✗。
        # 热图 2026-10-08 晚起走**自己的一对键**（用户："对比与热图分开
        # 管理"）：热图的缩放/平移只写「热图视图 2θ」，不再顺带动对比
        xlo = _panel_param(window, dock, "热图视图 2θ 下限 (°)", None)
        xhi = _panel_param(window, dock, "热图视图 2θ 上限 (°)", None)
        zoomed = xlo is not None and xhi is not None and xlo < xhi
        if not zoomed:
            xlo, xhi = float(tth[0]), float(tth[-1])
        ax.set_xlim(xlo, xhi)
        if window.plot_docks.get(window.focus_panel) is dock:
            # 焦点面板 → 「热图显示」小节那对视图窗口框同步显示（同
            # _redraw_compare；程序写控件挂 _param_box_sync 旗标，
            # 不会被即改即画那条路当成用户输入）
            _param_box_set(window, "热图视图 2θ 下限 (°)", xlo)
            _param_box_set(window, "热图视图 2θ 上限 (°)", xhi)
        # y 是**样品行号**，没有强度语义 → 走通用键"视图 y 范围"
        # （见 plot_panels._INTENSITY_Y_VIEWS 的说明）；x 是 2θ，走语义键
        zoomed = _apply_plain_view(window, dock, ax) or zoomed
        # 颜色条同 2D：只建一次、之后 update_normal 复用（remove+
        # 重建会让坐标轴每次再让 20% 宽度，教训 13）。2026-12-27：
        # 热图右侧伴随 1D 图与热图等宽，颜色条用独立网格列 cax，
        # 不再从热图轴上偷宽度。
        cb = getattr(dock, "_heat_colorbar", None)
        cax = getattr(_content(dock), "axes_heat_cbar", None)
        if cb is None:
            if cax is not None:
                dock._heat_colorbar = ax.figure.colorbar(im, cax=cax)
            else:
                dock._heat_colorbar = ax.figure.colorbar(im, ax=ax)
        else:
            cb.update_normal(im)
        polish_colorbar(dock._heat_colorbar)
        _apply_text_guards(dock, ax, keep_title, keep_xlabel, keep_ylabel)
        polish_axes(ax, spine_width=0.7)
        rows = getattr(dock, "heat_rows", None) or []
        sel = getattr(dock, "heat_selected", None)
        if sel is not None and not (0 <= sel < len(rows)):
            dock.heat_selected = None
        if heat_mode == "replay":
            _heat_update_selection_artists(dock, ax)
            _heat_draw_companion(window, dock)
        else:
            _heat_clear_selection_artists(dock)
        _sync_heat_controls(window, dock)
        apply_plot_style(window, dock, ax)
        content.draw()
    finally:
        window._setting_limits = prev_limits
    # ax.clear() 会把坐标轴的回调注册表整个清空（mpl 3.11 起）→ 画完必须
    # 重连"范围 → 快照"的写回，否则热图上的缩放/平移**永远写不进快照**，
    # 任何一次重画都按数据自动缩放把它顶掉（1D/对比都重连了，热图漏了）
    _connect_axis_sync(window, dock.panel_key, ax)
    if heat_mode == "replay":
        try:
            ax.callbacks.connect(
                "xlim_changed",
                lambda _ax, w=window, d=dock: _heat_sync_curve_xlim(w, d))
        except Exception:                              # noqa: BLE001
            pass
    if zoomed:
        dock._view_from_gesture = True   # 缩放的窗口不是"家"（同 _draw_1d）
    _refresh_home(dock, ax)
    dock.figure_saved = False

def _heat_row_curves(window: QMainWindow, dock):
    """按热图绘制行顺序返回 [(stem, tth, processed_intensity), ...]。"""
    rows = []
    files = getattr(dock, "heat_files", ()) or ()
    for i, r in enumerate(getattr(dock, "heat_results", ()) or ()):
        if r is None:
            continue
        stem, tth, intensity = r
        src = files[i] if i < len(files) else None
        if src is not None and not gui_sources.is_rawlike(src.kind):
            rows.append((stem, tth, intensity))   # 产物本身就是扣完的
            continue
        _, sub, _ = _proc_curve(window, dock, src.path, tth, intensity)
        rows.append((stem, tth, sub))
    return rows


def _heat_data(window: QMainWindow, dock):
    """热图面板的 (tth, matrix, stems, interp)——逐行按各文件自己的参数
    扣背景后再对齐成矩阵；同时把与绘制行对齐的曲线存到 dock.heat_rows，
    供点击行/回放的右侧 1D 图直接取用（不重算）。

    顺序对齐：dock.heat_results 与 dock.heat_files 同序（失败项是 None
    占位），所以用**原始下标**取路径，压缩掉 None 之后再取会错位。
    空扫/锚点都按文件走，所以同一张热图里每个样品用的是它自己的基线。
    """
    rows = _heat_row_curves(window, dock)
    data = _assemble_heatmap(rows)
    if data is None:
        dock.heat_rows = []
        return None
    dock.heat_rows = rows
    dock._heat_curve_ylim = None      # 数据换了，固定 y 范围重新算
    return data

def _finish_heatmap(window: QMainWindow, key: str) -> None:
    """热图全部数据到齐（含失败）：对齐成矩阵 → 整图画出 → 成为编辑
    对象 → 记日志。全部失败 = 面板留空。"""
    dock = window.plot_docks.get(key)
    if dock is None:
        return   # 面板已关：静默丢弃
    data = _heat_data(window, dock)
    dock.heat_data = data
    if data is None:
        dock.heat_selected = None
        _heat_pause_playback(window, key)
        _log(window, "热图失败：没有一条曲线画得出来，面板留空")
        return
    rows = getattr(dock, "heat_rows", None) or []
    dock.heat_selected = 0 if rows else None
    tth, matrix, stems, interp = data
    n_blank = int((~np.isfinite(np.asarray(matrix, dtype=float))).sum())
    if n_blank:
        _log(window, f"热图提示：{n_blank} 个数据点为空（对应区段已被裁剪）"
                     f"——显示为该行的一段空白带")
    if interp:
        _log(window, "热图提示：各文件 2θ 网格不一致，已统一到"
                     "第一个文件的 2θ 网格")
    _draw_heatmap(window, dock, tth, matrix, stems)
    _set_focus(window, key, dock.panel_display)
    _log(window, f"热图完成：{len(stems)} 个文件 × {len(tth)} 点")

def _run_heatmap(window: QMainWindow, key: str) -> None:
    """把面板绑定的每个文件的曲线**读出来**拼成强度矩阵（只读已经算好的）。

    用户 2026-10-16："原始数据不允许直接进行对比，必须先去 1d 积分，日志
    里记得写"——现场积分那条路退休（force 参数随退休，见 plot_views.
    _apply_params 的注释）：按钮那头对没算过的原始数据整批拦下
    （_plot_heatmap），这里对取不到的逐条跳过并写明（数据 [应用] 等直进
    路径的兜底）。全是读盘 / 读面板，完全同步：循环走完即收尾。结果按
    文件列表顺序收进 dock.heat_results（跳过的是 None 占位，见
    _heat_data）。
    """
    dock = window.plot_docks.get(key)
    if dock is None:
        return   # 面板已关：迟到点击/重算不落地
    # 数据参数不进快照（同 _run_compare：每个文件按自己上次的范围取数）
    dock.params_snapshot = _aggregate_snapshot(window, dock.params_snapshot)
    # 显示参数刚被用掉，灰字立即刷新（重按 [热图] 时编辑对象没变、
    # _set_focus 直接 return，没人刷新就会留着陈旧的"未应用"）
    _refresh_pending_labels(window)
    results = [None] * len(dock.heat_files)   # 文件顺序占位
    # 总结行永远打：日志一眼看出这次热图拼了几个文件（栅栏后没有"新算"）
    _log(window, f"开始热图：{len(dock.heat_files)} 个文件"
                 "（只拼已经算好的曲线）")
    for i, source in enumerate(dock.heat_files):
        path, display = source.path, source.display
        if not gui_sources.is_rawlike(source.kind):
            # 产物条目：直接读盘（不重算、不再扣背景），读不到当失败
            got = gui_sources.load_product(source)
            if got is None:
                _log(window, f"热图：{display} 的产物不存在（可能已被删除）"
                             f"——跳过，请重新计算")
                continue
            results[i] = (Path(path).stem, got[0], got[1])
            continue
        got = _ready_curve(window, str(path), display)
        if got is None:
            _log(window, f"热图：{display} 还没有 1D 曲线（先点 [1D] 出图）"
                         f"——跳过")
            continue
        results[i] = (Path(path).stem, got[0], got[1])
    dock.heat_results = results
    _finish_heatmap(window, key)

def _refresh_heat(window: QMainWindow) -> None:
    """热图显示参数（模式/色图/归一化/对数/范围）改了 → **所有**热图面板就地重画。

    用户 2026-09-27："热图一画出来就改不了颜色什么的，没法调整"——原先
    这几个控件谁都没接：改完只有再点一次 [出热图] 才可能生效，而那个按钮
    走的是"复用已有面板"的路，快照没刷新就还是旧颜色。
    做法与背景扣除的实时预览同源：先把控件里的**显示参数**写进各面板快照
    （_display_snapshot：数据参数沿用各自的旧值），再用已有数据重画。
    热图通常只有一张，直接作用于所有热图面板最符合"改的是一张图的颜色"
    这个直觉；数据不受影响（重画不重算）。
    2026-10-08：热图范围那两个手填框也接上这条路（原先它们在「未应用」
    名单里、应用键在「原图」页，改完够不着）；回放快照与程序回填
    （_apply_auto_heatlim / _param_box_set）都要挡在门外，否则会把
    别的面板的中间态写进所有热图快照（串台）。
    """
    if getattr(window, "_param_replaying", False) \
            or getattr(window, "_param_box_sync", False):
        return   # 回放 / 程序回填不是用户改动
    keys = ("热图模式", "热图色图", "热图归一化", "热图对数", "热图自动范围",
            "热图下限", "热图上限")
    touched = 0
    handled = 0
    for key, dock in list(window.plot_docks.items()):
        if not key.startswith("热图"):
            continue
        dock.params_snapshot = _display_snapshot(window, dock.params_snapshot)
        handled += 1     # 快照已收下改动（含还在算的：算完自己按新值画）
        data = _heat_data(window, dock)
        if data is None:
            continue
        dock.heat_data = data            # 与画的同源（画热图也从这里取）
        _draw_heatmap(window, dock, data[0], data[1], data[2])
        touched += 1
    if handled:
        _drop_pending_display(window, keys)   # 有面板接住：账本里这几个键作废
    else:
        # 一张热图面板都没有：记进"待应用"账本（用户 2026-10-13："在出图
        # 之前调整参数会无效"——此前这几项改了直接丢）
        _stash_pending_display(window, keys)
    if touched:
        _apply_auto_heatlim(window)      # 对数/自动范围改了 → 置灰框跟着更新

def _apply_view_boxes(window: QMainWindow, lo_name: str, hi_name: str,
                      views) -> None:
    """把一对「视图 2θ」框的值写进指定视图面板的快照并就地裁剪重画。

    用户 2026-10-05："热图添加回 2theta 改变视图的功能，就是重看，
    不是重算"——框与缩放/平移写回是同一对键（见
    plot_panels._on_xlim_changed），这里走反方向：换的只是 xlim，
    数据一份都不碰，谁也不用重新积分。超过某个文件自己算过的范围的
    那一段就是空白：画不出来也不重算，正是"重看"的含义。

    2026-10-08 晚拆键（用户："对比与热图分开管理"）：对比用老键
    （_refresh_heat_view）、热图用「热图视图 2θ」新键
    （_refresh_heatmap_view）——改一边不再动两边。

    只动这一对窗口键，**不整包套用别的显示参数**（_refresh_heat 那套
    的写法在这里是错的）：这些控件是所有面板共用的一份，控件值可能
    正显示着别的图（编辑对象）的设置，整包写过去会串台。
    """
    if getattr(window, "_param_replaying", False) \
            or getattr(window, "_param_box_sync", False) \
            or getattr(window, "_setting_limits", False):
        return   # 程序在写控件（回放/缩放同步/[恢复默认]）或正在画图
    lo_w = window.params.get(lo_name)
    hi_w = window.params.get(hi_name)
    if lo_w is None or hi_w is None:
        return   # 裸窗口（测试里没建这对框）：无框可读
    lo, hi = float(lo_w.value()), float(hi_w.value())
    if lo >= hi:
        return   # 还没填好（如先改了上限）：画个空窗口不如不动
    handled = 0
    for key, dock in list(window.plot_docks.items()):
        view = key.split("|", 1)[0]
        if view not in views:
            continue
        snap = getattr(dock, "params_snapshot", None)
        if not snap:
            continue
        # 先写快照再查数据（2026-10-13，同 _refresh_compare）：算图期间改
        # 的窗口算数，算完那一下自己按新窗口画
        snap[lo_name] = lo
        snap[hi_name] = hi
        handled += 1
        if view == "热图":
            data = _heat_data(window, dock)
            if data is None:
                continue         # 还没算完：等它自己画
            dock.heat_data = data   # 与画的同源（同 _refresh_heat）
            _draw_heatmap(window, dock, data[0], data[1], data[2])
        else:
            if not getattr(dock, "compare_data", None):
                continue
            _redraw_compare(window, key)
    if handled:
        _drop_pending_display(window, (lo_name, hi_name))
    else:
        # 一张对得上号的面板都没有：这本窗口记进账本（2026-10-13，
        # "出图前调参数无效"）
        _stash_pending_display(window, (lo_name, hi_name))

def _refresh_heat_view(window: QMainWindow) -> None:
    """「视图 2θ」框（**对比小节那对**，老键）改了 → 各对比面板裁剪重画。"""
    _apply_view_boxes(window, "视图 2θ 下限 (°)", "视图 2θ 上限 (°)",
                      ("对比",))

def _refresh_heatmap_view(window: QMainWindow) -> None:
    """「热图显示」小节那对框（新键）改了 → 各**热图**面板裁剪重画。

    2026-10-08 晚拆键（用户："对比与热图分开管理"）：热图专用键 =
    "热图视图 2θ 下限/上限 (°)"，改热图的窗口不再顺带改对比的。
    """
    _apply_view_boxes(window, "热图视图 2θ 下限 (°)", "热图视图 2θ 上限 (°)",
                      ("热图",))

def _plot_heatmap(window: QMainWindow) -> None:
    """[热图] 按钮：把勾选文件的 1D 曲线拼成一张 2θ×样品 强度热图。

    多文件 → 一张面板（同 [对比] 的流程形态）：横轴 2θ、纵轴样品
    （文件列表顺序，行标签 = 文件名）、颜色 = 强度——原位实验看
    峰位/强度/峰形随样品（时间/外部条件）的变化。勾选 ≥2 个文件；
    只拼已经算好的 1D 曲线（见 _run_heatmap）。

    **栅栏**（同 [对比]，用户 2026-10-16："原始数据不允许直接进行对比，
    必须先去 1d 积分，日志里记得写"）：勾选里有还没出过 1D 的原始数据
    → 整批不出图，日志点名 + 指路（拒绝在开/重绑面板之前）。

    **与 [对比] 一样是"单槽"**：永远只有一张，每次按 [热图] = 按**当前**
    勾选重建（用户 2026-09-28："无论什么时候，都是执行当前勾选，不存在
    以前勾选影响现在的情况。如果别的地方也有这个问题一并改掉"）。
    """
    checked = gui_sources.checked_sources(window)
    if len(checked) < 2:
        _log(window, "热图至少勾选两个文件（多条 1D 曲线拼成一张强度图）")
        return
    files = list(checked)   # 来源条目：原始文件 + 各组产物混着也行
    # 栅栏（见 docstring）：判据与取数同一把尺（_ready_curve），拒绝发生在
    # 开/重绑面板**之前**，旧图才原样留着
    missing = _raw_not_ready(window, files)
    if missing:
        _log(window, f"热图只拼已经算好的曲线：勾选里 {len(missing)} 个原始"
                     f"数据还没有 1D 曲线（{_preview_names(missing)}）"
                     "——先点 [1D] 出图，再来出热图")
        return
    key = "热图"            # 单槽（见 docstring）：不随勾选集合变
    dock = window.plot_docks.get(key)
    if dock is None:
        title = f"热图_{len(files)} 个文件"
        dock = _open_plot_panel(window, "热图", key, title)
        dock.panel_display = title   # 标题/日志/默认存盘名用
        dock.figure_saved = False
        dock.heat_files = files   # 面板绑定这组文件（重算用）
        dock.heat_results = []
        dock.heat_data = None
        dock.heat_rows = []
        dock.heat_selected = None
        # 新面板：显示参数从默认起步；数据参数不进快照（见 _aggregate_snapshot）
        dock.params_snapshot = _aggregate_snapshot(window, None)
        _log(window, f"打开热图面板：{len(files)} 个文件拼一张强度图"
                     f"（{_sources_mix(files)}）")
    else:
        # 复用面板：按当前勾选重绑（旧的 heat_data 由 _run_heatmap 清掉重画）
        _heat_pause_playback(window, key)
        dock.heat_files = files
        dock.heat_data = None
        dock.heat_rows = []
        dock.heat_selected = None
        _log(window, f"热图面板按当前勾选重建：{len(files)} 个文件"
                     f"（{_sources_mix(files)}）")
    dock.setVisible(True)
    _run_heatmap(window, key)

