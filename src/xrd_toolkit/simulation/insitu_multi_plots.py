"""通用 N 相原位视图（2026-11-17）。

从 `insitu_plots` 的 LMFP 专用四视图抽出来的通用版：

  * draw_multi_trends   —— 样品相分数堆叠 + 每相 a/c 相对变化 + Rwp/Rp；
  * draw_multi_summary  —— 分数、每相 a/c、Rwp/Rp/状态汇总；
  * draw_multi_structure—— Δa/Δc/ΔV 相对变化 + 每化学式单位体积 V/Z；
  * draw_window_tracker —— 用户配置的 2θ 峰窗（质心/面积/峰高），
                           可与某个样品相的分数做相关（模型无关检查）。

行数据来自 `GenericBatch.rows`：`f_<label>`、`<label>_a`、`<label>_c`、
`win_<k>_centroid/area/height`、`rwp`、`status`。LMFP 预设只是把
PhaseSpec 的 display_name/颜色/分数对和 (200) 峰窗填好，不写死物理。
"""
import math

import numpy as np
from matplotlib.ticker import MaxNLocator

from xrd_toolkit.simulation import plot_style
from xrd_toolkit.simulation.insitu_plots import (
    MINORITY_FRACTION, _finite_pairs, _num, _placeholder, _status_markers,
    mark_cif_starts)

_PALETTE = ("#1f5fa8", "#e08a1e", "#2a9d8f", "#8e5aa8",
            "#c0392b", "#16a085", "#7f8c8d", "#d35400")

# 相存在条带阈值（分数量纲：0.20 = 20%；wt 模式自动换算成 20）。
# 2026-12-21 按真实 LMFP 81 帧定：5% 时两相全程都 ≥5%（条带一直满），
# 20% 时能看出贫锂相在起始几帧、富锂相在相变区低于显著占比的区间。
PRESENCE_THRESHOLD = 0.20


def safe_presence_threshold(value) -> float:
    """方案/快照里的阈值安全化：分数 0–1 内的有限值，否则退回默认 20%。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return PRESENCE_THRESHOLD
    if not math.isfinite(number) or number < 0.0 or number > 1.0:
        return PRESENCE_THRESHOLD
    return number


def presence_threshold_label(threshold=PRESENCE_THRESHOLD) -> str:
    """阈值（分数）→ 图/报告上的百分数文字，如 20% / 12.5%。"""
    pct = safe_presence_threshold(threshold) * 100.0
    return f"{pct:g}%"


def _presence_threshold(phase_set) -> float:
    views = getattr(phase_set, "views", None)
    return safe_presence_threshold(
        getattr(views, "presence_threshold", PRESENCE_THRESHOLD))


def _color(phase, index):
    return getattr(phase, "color", None) or _PALETTE[index % len(_PALETTE)]


def _frame_int(row):
    try:
        return int(row.get("frame"))
    except (TypeError, ValueError):
        return None


def _frame_runs(frames):
    """散帧号 → 连续段 [(首帧, 末帧), …]（去重排序）。"""
    runs, start, last = [], None, None
    for frame in sorted({int(value) for value in frames or ()}):
        if start is None:
            start = last = frame
        elif frame == last + 1:
            last = frame
        else:
            runs.append((start, last))
            start = last = frame
    if start is not None:
        runs.append((start, last))
    return runs


def _fraction_key(phase, use_wt):
    """相 → 行里的列名；phase 可以是 PhaseSpec，也可以直接是标签。"""
    label = getattr(phase, "label", phase)
    return f"wt_{label}" if use_wt else f"f_{label}"


def use_weight_fraction(rows, phase_set):
    """是否真的按 wt% 画：方案开了 show_wt，且每个样品相都有有限 wt。

    旧数据/测试行没有 wt_<相> 列时整幅图退回 f——0–1 的 f 和 0–100
    的 wt 不能混在同一条轴上（2026-12-12）。
    """
    getter = getattr(phase_set, "sample_phases", None)
    samples = getter() if callable(getter) else []
    samples = _visible_phases(phase_set, samples)
    views = getattr(phase_set, "views", None)
    if not samples or not getattr(views, "show_wt", False):
        return False
    for phase in samples:
        values = [_num(row.get(f"wt_{phase.label}")) for row in rows or ()]
        if not any(math.isfinite(value) for value in values):
            return False
    return True


def _fraction_values(rows, phase, use_wt, *, zero_fill=False):
    values = np.array([_num(row.get(_fraction_key(phase, use_wt)))
                       for row in rows], dtype=float)
    return np.nan_to_num(values, nan=0.0) if zero_fill else values


def _fraction_scale(use_wt):
    return 100.0 if use_wt else 1.0


def _view_flag(phase_set, name, default=True):
    """读 ViewConfig 的显示开关；老快照/轻量方案缺字段时给默认值。"""
    return bool(getattr(getattr(phase_set, "views", None), name, default))


def _is_qt_canvas(fig):
    """GUI 画布会被窗口拉成宽而矮：屏幕版不画脚注，给数据让位。"""
    return type(getattr(fig, "canvas", None)).__name__ == "FigureCanvasQTAgg"


def _left_margin(fig, base=0.09, needed_in=0.72):
    """左页边距：窄画布也留够固定英寸，条带相名/纵轴刻度不被裁。"""
    try:
        width_in = max(1.0, float(fig.get_figwidth()))
    except (TypeError, ValueError):
        width_in = 10.0
    return max(base, min(0.18, needed_in / width_in))


def _row_hspace(fig, base=0.42, compact=False):
    """矮画布加大行间距：避免上排刻度与下排面板标题叠字。"""
    if not compact:
        return base
    try:
        height_in = float(fig.get_figheight())
    except (TypeError, ValueError):
        return base
    if height_in >= 4.5:
        return base
    return min(0.95, base + (4.5 - height_in) * 0.53)


def _visible_phases(phase_set, phases):
    """按 ViewConfig.hidden_phases 过滤；空隐藏列表 = 全画。"""
    hidden = set(getattr(getattr(phase_set, "views", None),
                        "hidden_phases", ()) or ())
    return [phase for phase in phases if phase.label not in hidden]


def phase_presence_runs(rows, label, *, use_wt,
                        threshold=PRESENCE_THRESHOLD):
    """某相分数 ≥ threshold 的连续帧段 [(首帧, 末帧), …]（含首末）。

    threshold 是分数量纲（默认 0.20 = 20%），wt 模式自动 ×100。趋势/汇总图
    底部的存在条带与报告里的「瞬态相提示」共用这一份口径。
    """
    limit = float(threshold) * _fraction_scale(use_wt)
    key = _fraction_key(label, use_wt)
    ordered = []
    for row in rows or ():
        frame = _frame_int(row)
        if frame is not None:
            ordered.append((frame, _num(row.get(key))))
    ordered.sort(key=lambda item: item[0])
    runs, start, last = [], None, None
    for frame, value in ordered:
        present = math.isfinite(value) and value >= limit
        if present and start is None:
            start = frame
        elif not present and start is not None:
            runs.append((start, last))
            start = None
        last = frame
    if start is not None:
        runs.append((start, last))
    return runs


def _qc_bad_frames(rows):
    """帧体检异常（qc_flag 非空且不是 ok）的帧号列表。"""
    frames = []
    for row in rows or ():
        flag = str(row.get("qc_flag") or "").strip().lower()
        if flag in ("", "ok", "none", "nan"):
            continue
        frame = _frame_int(row)
        if frame is not None:
            frames.append(frame)
    return frames


def _phase_angles(phase):
    """相结构的晶胞角度；报告里的轻量相用快照带的 cell_angles。"""
    structure = getattr(phase, "structure", None)
    if structure is not None:
        try:
            return tuple(float(v) for v in structure.lattice.angles)
        except (AttributeError, TypeError, ValueError):
            pass
    angles = getattr(phase, "cell_angles", None)
    if angles:
        try:
            return tuple(float(v) for v in angles)
        except (TypeError, ValueError):
            pass
    return (90.0, 90.0, 90.0)


def phase_formula_units(phase_set, phase):
    """显示用 Z：方案覆盖值 → 快照/结构值；返回 (Z, 来源)。

    来源是 "override" / "cif" / ""（取不到）。只用于 V/Z 显示，
    不参与 wt% 或任何拟合计算（2026-12-12）。
    """
    overrides = getattr(getattr(phase_set, "views", None),
                        "formula_units", None) or {}
    try:
        override = float(overrides.get(phase.label))
    except (TypeError, ValueError):
        override = float("nan")
    if math.isfinite(override) and override > 0:
        return override, "override"
    try:
        attached = float(getattr(phase, "formula_units", None))
    except (TypeError, ValueError):
        attached = float("nan")
    if math.isfinite(attached) and attached > 0:
        return attached, "cif"
    structure = getattr(phase, "structure", None)
    if structure is not None:
        try:
            from xrd_toolkit.simulation.quantitative import phase_mass_factor
            z_value = float(phase_mass_factor(structure)[0])
        except Exception:                      # noqa: BLE001
            z_value = float("nan")
        if math.isfinite(z_value) and z_value > 0:
            return z_value, "cif"
    return float("nan"), ""


def phase_volume_series(rows, phase_set, phase):
    """某相逐帧晶胞体积与传播 esd（固定 CIF 角度）。

    批处理只精修 a/b/c，角度保持 CIF 值；V 用 cell_volume(a,b,c,角度)
    算，esd 用相对误差平方和传播。返回 dict：vol / vol_esd / z /
    z_source / angles。缺晶胞或 esd 的帧给 NaN。
    """
    from xrd_toolkit.simulation.quantitative import cell_volume
    angles = _phase_angles(phase)
    vol = np.full(len(rows), np.nan)
    vol_esd = np.full(len(rows), np.nan)
    for i, row in enumerate(rows):
        abc = [_num(row.get(f"{phase.label}_{axis}")) for axis in "abc"]
        if not all(math.isfinite(v) and v > 0 for v in abc):
            continue
        try:
            value = float(cell_volume(abc, angles))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(value) and value > 0):
            continue
        vol[i] = value
        rel = 0.0
        complete = True
        for key, axis_value in zip("abc", abc):
            sigma = _num(row.get(f"{phase.label}_{key}_esd"))
            if not math.isfinite(sigma) or sigma < 0:
                complete = False
                break
            rel += (sigma / axis_value) ** 2
        if complete:
            vol_esd[i] = value * math.sqrt(rel)
    z_value, source = phase_formula_units(phase_set, phase)
    return {"vol": vol, "vol_esd": vol_esd, "z": z_value,
            "z_source": source, "angles": angles}


def _frame_ticks(ax):
    """帧号轴最多 8 个整数刻度（2026-11-19：81 帧时标签挤成一排）。"""
    ax.xaxis.set_major_locator(MaxNLocator(nbins=8, integer=True))


def _phase_display(phase_set, label):
    """机器标签 → 图内名（峰窗图例用）；找不到就退回标签。"""
    for phase in getattr(phase_set, "phases", ()) or ():
        if getattr(phase, "label", None) != label:
            continue
        display = getattr(phase, "plot_label", None)
        if callable(display):
            try:
                return str(display())
            except Exception:                      # noqa: BLE001
                break
        return str(getattr(phase, "display_name", "") or label)
    return str(label)


def _rows(rows):
    out = []
    for row in rows or []:
        try:
            int(row.get("frame"))
        except (TypeError, ValueError):
            continue
        item = dict(row)
        status = str(item.get("status") or "ok")
        item.setdefault("group", status.split("(", 1)[0] or "ok")
        out.append(item)
    return sorted(out, key=lambda r: int(r["frame"]))


def _shade(ax, phase_set, rows, lo, hi, use_wt=False):
    """优先用户注释；否则按 ViewConfig.shade_phase 画转折分段。

    自动口径：该相分数最低的帧 = 转折帧，左侧蓝、右侧橙，虚线标
    转折。这是通用的「前后两段」标记，不绑定具体实验类型；方案不设
    shade_phase 就不画。
    """
    ann = getattr(getattr(phase_set, "views", None), "annotations", None)
    if ann:
        for item in ann:
            try:
                start, end, label = item
            except (TypeError, ValueError):
                continue
            ax.axvspan(float(start), float(end), color="0.92", alpha=0.6,
                       lw=0, zorder=0, label=label)
        return
    phase = getattr(getattr(phase_set, "views", None), "shade_phase", None)
    if not phase:
        return
    vals = [(int(r["frame"]), _num(r.get(_fraction_key(phase, use_wt))))
            for r in rows]
    vals = [(x, y) for x, y in vals if math.isfinite(y)]
    if not vals and use_wt:      # wt 列缺失时与整图回退同口径，用 f
        vals = [(int(r["frame"]), _num(r.get(_fraction_key(phase, False))))
                for r in rows]
        vals = [(x, y) for x, y in vals if math.isfinite(y)]
    if not vals:
        return
    trans = min(vals, key=lambda item: item[1])[0]
    ax.axvspan(lo, trans + 0.5, color="tab:blue", alpha=0.06, lw=0)
    ax.axvspan(trans + 0.5, hi, color="tab:orange", alpha=0.06, lw=0)
    ax.axvline(trans + 0.5, color="0.55", lw=0.8, ls="--")


def _crossing_frame(rows, pair, use_wt=False):
    """crossover 两相分数相等的位置（线性插值）；没有就 None。"""
    if not pair or len(pair) != 2:
        return None
    a, b = pair
    prev = None
    for row in rows:
        fa = _num(row.get(_fraction_key(a, use_wt)))
        fb = _num(row.get(_fraction_key(b, use_wt)))
        if not (math.isfinite(fa) and math.isfinite(fb)):
            continue
        d = fa - fb
        if prev is not None and prev[1] * d <= 0 and prev[1] != d:
            x0, d0 = prev
            x1 = int(row["frame"])
            return x0 + (x1 - x0) * (-d0) / (d - d0)
        prev = (int(row["frame"]), d)
    return None


def _draw_presence(ax, rows, samples, use_wt, lo, hi, show_qc=True,
                   threshold=PRESENCE_THRESHOLD):
    """相存在条带 + 帧体检：样品相各一行，qc 异常帧一行（有才画）。"""
    threshold = safe_presence_threshold(threshold)
    ax.set_label("phase-presence")
    qc_frames = _qc_bad_frames(rows) if show_qc else []
    qc_rows = 1 if qc_frames else 0
    if not samples and not qc_rows:
        ax.set_axis_off()
        return
    total = len(samples) + qc_rows
    ax.set_xlim(lo, hi)
    ax.set_ylim(total - 0.5, -0.5)
    if qc_rows:
        for start, end in _frame_runs(qc_frames):
            ax.broken_barh([(start, end - start + 1)], (-0.3, 0.6),
                           facecolors="#c0392b", alpha=0.7,
                           edgecolors="none")
    for i, phase in enumerate(samples):
        y = i + qc_rows
        color = _color(phase, i)
        for start, end in phase_presence_runs(
                rows, phase.label, use_wt=use_wt, threshold=threshold):
            ax.broken_barh([(start, end - start + 1)], (y - 0.3, 0.6),
                           facecolors=color, alpha=0.8, edgecolors="none")
    labels = (["qc"] if qc_rows else []) + [
        phase.plot_label() for phase in samples]
    ax.set_yticks(range(total))
    ax.set_yticklabels(labels, fontsize=6.5)
    ax.tick_params(axis="y", length=0, pad=2)
    ax.tick_params(axis="x", labelsize=7)
    ax.set_xlabel("frame", fontsize=8)
    ax.grid(False)
    for spine in ("top", "right", "left"):
        ax.spines[spine].set_visible(False)
    ax.set_title(
        f"Phase presence (fraction ≥ {presence_threshold_label(threshold)})",
        fontsize=7, loc="left", color="0.4", pad=2)
    _frame_ticks(ax)


def draw_multi_trends(fig, rows, phase_set, *, title=None):
    """样品相分数堆叠 / 每相 a,c 相对变化 / Rwp / 相存在条带。

    默认简洁（2026-12-12）：Rp、异常状态、转折分段底色、CIF 起点等
    图层由 ViewConfig 的显示开关控制；需要时可在「显示…」里打开顶部
    图例。分数按 show_wt 选 f 或 wt，旧数据缺 wt 时退回 f。
    """
    rows = _rows(rows)
    if not rows:
        return _placeholder(fig, "In-situ multi-phase batch",
                            "Choose a frame folder and press [Start]")
    samples = (_visible_phases(phase_set, phase_set.sample_phases())
               if phase_set is not None else [])
    if not samples:
        return _placeholder(
            fig, "In-situ multi-phase batch",
            "No sample phase selected — open [Display…] in the View panel")
    use_wt = use_weight_fraction(rows, phase_set)
    scale = _fraction_scale(use_wt)
    show_shade = _view_flag(phase_set, "show_shade")
    show_status = _view_flag(phase_set, "show_status", False)
    show_rp = _view_flag(phase_set, "show_rp", False)
    show_cif = _view_flag(phase_set, "show_cif_marks")
    show_presence = _view_flag(phase_set, "show_presence")
    show_qc = _view_flag(phase_set, "show_qc")
    show_legend = _view_flag(phase_set, "show_legend")
    presence_threshold = _presence_threshold(phase_set)
    qc_frames = _qc_bad_frames(rows) if show_qc else []
    compact = _is_qt_canvas(fig)
    frames = np.array([int(r["frame"]) for r in rows])
    lo, hi = frames.min() - 0.5, frames.max() + 0.5
    fig.clear()
    strip_on = bool(show_presence)
    if strip_on:
        grid = fig.add_gridspec(
            3, 2, height_ratios=(1.0, 1.0,
                                 0.28 + (0.08 if qc_frames else 0)))
    else:
        grid = fig.add_gridspec(2, 2)
    # 先建 4 个主面板，再建条带：fig.axes[0] 始终是分数面板，
    # 图外观的标题/轴标签仍然落在正确面板上（2026-12-12）。
    axes = np.array([
        [fig.add_subplot(grid[0, 0]), fig.add_subplot(grid[0, 1])],
        [fig.add_subplot(grid[1, 0]), fig.add_subplot(grid[1, 1])]])
    strip_ax = fig.add_subplot(grid[2, :]) if strip_on else None

    ax = axes[0, 0]
    if show_shade:
        _shade(ax, phase_set, rows, lo, hi, use_wt)
    base = np.zeros(len(rows))
    for i, phase in enumerate(samples):
        vals = _fraction_values(rows, phase, use_wt, zero_fill=True)
        color = _color(phase, i)
        ax.fill_between(frames, base, base + vals, alpha=0.22,
                        color=color, linewidth=0)
        ax.plot(frames, base + vals, "-", lw=1.05, color=color,
                label=phase.plot_label())
        base = base + vals
    views = getattr(phase_set, "views", None)
    pair = getattr(views, "crossover_pair", None)
    if pair:
        ax.axhline(50.0 if use_wt else 0.5, color="0.45", lw=0.8, ls="--")
        cross = _crossing_frame(rows, pair, use_wt)
        if cross is not None:
            ax.axvline(cross, color="0.55", lw=0.8, ls=":")
    ax.set_ylim(0.0, scale)
    ax.set_xlim(lo, hi)
    ax.set_ylabel("weight fraction (%)" if use_wt else "relative fraction",
                  fontsize=8)
    ax.set_title("(a) Sample phase fractions"
                 + (" (wt%)" if use_wt else ""), fontsize=9)
    ax.grid(alpha=0.25, linestyle=":")

    for idx, axis in enumerate(("a", "c")):
        ax = axes[0, 1] if idx == 0 else axes[1, 0]
        if show_shade:
            _shade(ax, phase_set, rows, lo, hi, use_wt)
        for i, phase in enumerate(samples):
            raw = np.array([_num(r.get(f"{phase.label}_{axis}"))
                            for r in rows], dtype=float)
            good = np.isfinite(raw) & (raw > 0)
            base_v = float(raw[good][0]) if np.any(good) else None
            if base_v is None:
                continue
            rel = np.where(np.isfinite(raw),
                           100.0 * (raw / base_v - 1.0), np.nan)
            ax.plot(frames, rel, "-", lw=1.0, color=_color(phase, i),
                    alpha=0.42)
            # 实心点 = 该相占多数（f >= 50%；wt 口径换算成 50%）
            solid = _fraction_values(rows, phase, use_wt) \
                >= MINORITY_FRACTION * scale
            if np.any(solid & np.isfinite(rel)):
                ax.plot(frames[solid & np.isfinite(rel)],
                        rel[solid & np.isfinite(rel)], "o", ms=2.2,
                        color=_color(phase, i), label="_nolegend_")
        ax.axhline(0.0, color="0.7", lw=0.6)
        ax.set_xlim(lo, hi)
        ax.set_ylabel(f"Δ{axis}/{axis}₀ (%)", fontsize=8)
        ax.set_title(f"({'b' if idx == 0 else 'c'}) Cell {axis} change",
                     fontsize=9)
        ax.grid(alpha=0.25, linestyle=":")

    ax = axes[1, 1]
    if show_shade:
        _shade(ax, phase_set, rows, lo, hi, use_wt)
    if show_rp:
        rp = np.array([_num(r.get("rp")) for r in rows], dtype=float)
        if np.any(np.isfinite(rp)):
            ax.plot(frames, rp, "o--", ms=1.8, lw=0.7, color="0.55",
                    label="Rp", zorder=2)
    rwp = np.array([_num(r.get("rwp")) for r in rows], dtype=float)
    ax.plot(frames, rwp, "o-", ms=2.5, color="#c0392b")
    if show_status:
        anomaly = [row for row in rows if row.get("group") != "ok"]
        if anomaly:
            _status_markers(ax, anomaly, "rwp")
    ax.set_xlim(lo, hi)
    ax.set_ylabel("Rwp / Rp (%)" if show_rp else "Rwp (%)", fontsize=8)
    d_title = "(d) Rwp"
    if show_rp:
        d_title += " / Rp"
    if show_status:
        d_title += " / status"
    ax.set_title(d_title, fontsize=9)
    ax.grid(alpha=0.25, linestyle=":")
    if show_status and ax.get_legend_handles_labels()[0]:
        ax.legend(fontsize=6.5, loc="upper left")

    if show_legend:
        handles, labels = axes[0, 0].get_legend_handles_labels()
        if handles:
            fig.legend(handles, labels, loc="upper center",
                       bbox_to_anchor=(0.5, 0.955),
                       ncol=min(len(labels), 4), frameon=False,
                       fontsize=8)
    if strip_ax is not None:
        _draw_presence(strip_ax, rows, samples, use_wt, lo, hi,
                       show_qc=show_qc, threshold=presence_threshold)
    marked = mark_cif_starts(axes.ravel(), rows) if show_cif else False
    tick_axes = list(axes.ravel()) + ([strip_ax] if strip_ax else [])
    for ax in tick_axes:
        ax.tick_params(labelsize=7)
        _frame_ticks(ax)
    fig.suptitle(title or f"In-situ multi-phase batch — {len(rows)} frames",
                 fontsize=11)
    lines = [
        ("phase fractions are Rietveld wt% (sample phases normalized)."
         if use_wt else
         "phase fractions are relative scattering intensity, not wt%."),
        "faded cell markers = minority-phase estimate (not reliable).",
    ]
    notes = []
    if strip_on:
        note = ("bottom strip = phase present "
                f"(≥{presence_threshold_label(presence_threshold)})")
        if qc_frames:
            note += "; red = QC flag"
        notes.append(note)
    if show_status:
        notes.append("markers = non-ok frame status")
    if marked:
        notes.append("purple dotted = CIF start won")
    if notes:
        lines.append("; ".join(notes) + ".")
    if not compact:
        fig.text(0.5, 0.008, "\n".join(lines), ha="center", va="bottom",
                 fontsize=8, color="0.4", linespacing=1.25)
    # 三行网格 + 底部条带：固定边距比 tight_layout 稳（小画布上后者会
    # 因为条带的标题/x 标签放不下而放弃排版）。屏幕版省略脚注，只留
    # 条带 x 标签；保存/报告仍带完整脚注。
    if compact:
        top = 0.86 if show_legend else 0.88
    else:
        top = 0.88 if show_legend else 0.91
    plot_style.polish_figure(
        fig, grid=False, title_size=9.8, label_size=9.0,
        tick_size=8.1, legend_size=7.8, suptitle_size=11.5)
    fig.subplots_adjust(left=_left_margin(fig), right=0.985, top=top,
                        bottom=(0.10 if compact else
                                (0.16 if (marked or len(lines) >= 3)
                                 else 0.14)),
                        hspace=_row_hspace(fig, compact=compact),
                        wspace=0.24)
    return fig


def draw_multi_summary(fig, rows, phase_set, *, title=None):
    """汇总：分数 / 每相 a / 每相 c / Rwp(/Rp)；底部条带 + 参考相。

    与趋势图一样默认简洁：全图一个相图例，放在标题下方；Rp、状态、
    参考相、存在条带等图层由 ViewConfig 的显示开关控制。
    """
    rows = _rows(rows)
    if not rows:
        return _placeholder(fig, "In-situ multi-phase batch",
                            "Choose a frame folder and press [Start]")
    samples = (_visible_phases(phase_set, phase_set.sample_phases())
               if phase_set is not None else [])
    getter = getattr(phase_set, "reference_phases", None)
    references = getter() if callable(getter) else []
    references = _visible_phases(phase_set, references)
    show_reference = _view_flag(phase_set, "show_reference")
    references = ([phase for phase in references
                   if any(math.isfinite(_num(r.get(f"wt_{phase.label}")))
                          for r in rows)]
                  if show_reference else [])
    if not samples and not references:
        return _placeholder(
            fig, "In-situ multi-phase summary",
            "No phase selected — open [Display…] in the View panel")
    use_wt = use_weight_fraction(rows, phase_set)
    scale = _fraction_scale(use_wt)
    show_shade = _view_flag(phase_set, "show_shade")
    show_status = _view_flag(phase_set, "show_status", False)
    show_rp = _view_flag(phase_set, "show_rp", False)
    show_cif = _view_flag(phase_set, "show_cif_marks")
    show_presence = _view_flag(phase_set, "show_presence")
    show_qc = _view_flag(phase_set, "show_qc")
    show_legend = _view_flag(phase_set, "show_legend")
    presence_threshold = _presence_threshold(phase_set)
    has_qc = bool(_qc_bad_frames(rows)) if show_qc else False
    strip_on = bool(show_presence and (samples or has_qc))
    compact = _is_qt_canvas(fig)
    frames = np.array([int(r["frame"]) for r in rows])
    lo, hi = frames.min() - 0.5, frames.max() + 0.5
    fig.clear()
    bottom_row = bool(strip_on or references)
    if bottom_row:
        ref_extra = 0.14 if (references and compact) else 0.08
        bottom = 0.28 + (ref_extra if references else 0) \
            + (0.08 if has_qc else 0)
        grid = fig.add_gridspec(3, 2, height_ratios=(1.0, 1.0, bottom))
    else:
        grid = fig.add_gridspec(2, 2)
    # 先建 4 个主面板，再建底行：fig.axes[0] 仍是分数面板。
    axes = np.array([
        [fig.add_subplot(grid[0, 0]), fig.add_subplot(grid[0, 1])],
        [fig.add_subplot(grid[1, 0]), fig.add_subplot(grid[1, 1])]])
    strip_ax = ref_ax = None
    if bottom_row:
        if references and strip_on:
            strip_ax = fig.add_subplot(grid[2, 0])
            ref_ax = fig.add_subplot(grid[2, 1])
        elif references:
            ref_ax = fig.add_subplot(grid[2, :])
        else:
            strip_ax = fig.add_subplot(grid[2, :])
    for ax in axes.ravel():
        if show_shade:
            _shade(ax, phase_set, rows, lo, hi, use_wt)
        ax.set_xlim(lo, hi)
        ax.grid(alpha=0.25, linestyle=":")
        ax.tick_params(labelsize=7)
        _frame_ticks(ax)
    ax = axes[0, 0]
    for i, phase in enumerate(samples):
        vals = _fraction_values(rows, phase, use_wt)
        ax.plot(frames, vals, "o-", ms=2.6, lw=1.0,
                color=_color(phase, i), label=phase.plot_label())
        # wt 没有 esd；误差带只在 f 口径下画
        if not use_wt:
            esd = np.array([_num(r.get(f"f_{phase.label}_esd"))
                            for r in rows], dtype=float)
            good = np.isfinite(vals) & np.isfinite(esd) & (esd > 0)
            if np.any(good):
                ax.fill_between(frames[good], (vals - esd)[good],
                                (vals + esd)[good], color=_color(phase, i),
                                alpha=0.18, lw=0)
    ax.set_ylim(-0.02 * scale, 1.02 * scale)
    ax.set_ylabel("weight fraction (%)" if use_wt else "relative fraction",
                  fontsize=8)
    ax.set_title("(a) Sample phase fractions"
                 + (" (wt%)" if use_wt else ""), fontsize=9)
    for ax, axis in ((axes[0, 1], "a"), (axes[1, 0], "c")):
        for i, phase in enumerate(samples):
            x, y, e = _finite_pairs(
                rows, f"{phase.label}_{axis}",
                esd=f"{phase.label}_{axis}_esd")
            if len(x):
                color = _color(phase, i)
                ax.errorbar(x, y, yerr=e, fmt="o-", ms=2.5, lw=0.95,
                            capsize=1.5, elinewidth=0.7, color=color,
                            alpha=0.42)
                # 实心点 = 该相占多数（f >= 50%；wt 口径换算成 50%）
                frac = {int(r["frame"]): value for r, value in zip(
                    rows, _fraction_values(rows, phase, use_wt))}
                solid = np.array([frac.get(int(xi), float("nan"))
                                  >= MINORITY_FRACTION * scale for xi in x])
                if np.any(solid):
                    ax.plot(np.asarray(x)[solid], np.asarray(y)[solid],
                            "o", ms=2.6, color=color, label="_nolegend_")
        ax.set_ylabel(f"{axis} (Å)", fontsize=8)
        ax.set_title(f"({'b' if axis == 'a' else 'c'}) Cell {axis}",
                     fontsize=9)
    ax = axes[1, 1]
    if show_rp:
        rp = np.array([_num(r.get("rp")) for r in rows], dtype=float)
        if np.any(np.isfinite(rp)):
            ax.plot(frames, rp, "o--", ms=1.8, lw=0.7, color="0.55",
                    label="Rp", zorder=2)
    ax.plot(frames, [_num(r.get("rwp")) for r in rows], "o-",
            ms=2.2, lw=0.8, color="#c0392b", label="Rwp")
    if show_status:
        anomaly = [row for row in rows if row.get("group") != "ok"]
        if anomaly:
            _status_markers(ax, anomaly, "rwp")
    ax.set_ylabel("%", fontsize=8)
    d_title = "(d) Rwp"
    if show_rp:
        d_title += " / Rp"
    if show_status:
        d_title += " / status"
    ax.set_title(d_title, fontsize=9)
    if (show_rp or show_status) and ax.get_legend_handles_labels()[0]:
        ax.legend(fontsize=6.5, loc="upper left")

    if show_legend:
        handles, labels = axes[0, 0].get_legend_handles_labels()
        if handles:
            fig.legend(handles, labels, loc="upper center",
                       bbox_to_anchor=(0.5, 0.955),
                       ncol=min(len(labels), 4), frameon=False,
                       fontsize=8)
    if strip_ax is not None:
        _draw_presence(strip_ax, rows, samples, use_wt, lo, hi,
                       show_qc=show_qc, threshold=presence_threshold)
    if ref_ax is not None:
        # 参考相 wt 与样品分数不同分母，单独一条轴（不混量纲）。
        for j, phase in enumerate(references):
            vals = np.array([_num(r.get(f"wt_{phase.label}")) for r in rows],
                            dtype=float)
            ref_ax.plot(frames, vals, "o--", ms=2.0, lw=0.8,
                        color=_color(phase, len(samples) + j),
                        label=phase.plot_label())
        ref_ax.set_label("reference-wt")
        ref_ax.set_xlim(lo, hi)
        if strip_ax is None:          # 与条带并排时共用条带的 frame 标签
            ref_ax.set_xlabel("frame", fontsize=8)
        ref_ax.set_ylabel("wt (%)", fontsize=8)
        if len(references) == 1:
            # 单条线直接在图题里点名，不另放图例
            ref_ax.set_title(
                f"(f) {references[0].plot_label()} wt% (excluded)",
                fontsize=8.5)
        else:
            ref_ax.set_title("(f) Reference phases wt% (excluded)",
                             fontsize=8.5)
            if show_legend:
                ref_ax.legend(fontsize=6.5, loc="best")
        ref_ax.grid(alpha=0.25, linestyle=":")
        ref_ax.tick_params(labelsize=7)
        _frame_ticks(ref_ax)

    marked = mark_cif_starts(axes.ravel(), rows) if show_cif else False
    n_ok = sum(1 for r in rows if str(r.get("status")) == "ok")
    fig.suptitle(title or (f"In-situ multi-phase summary — {len(rows)} "
                           f"frames, ok {n_ok}/{len(rows)}"), fontsize=11)
    lines = [
        ("sample fractions are Rietveld wt%." if use_wt else
         "sample fractions are relative scattering intensity (not wt%)."),
    ]
    strip_notes = []
    if strip_on:
        note = ("bottom strip = phase present "
                f"(≥{presence_threshold_label(presence_threshold)})")
        if has_qc:
            note += "; red = QC flag"
        strip_notes.append(note)
    if strip_notes:
        lines.append("; ".join(strip_notes) + ".")
    extra_notes = []
    if references:
        extra_notes.append("reference panel = wt%, excluded")
    if show_status:
        extra_notes.append("markers = non-ok frame status")
    if marked:
        extra_notes.append("purple dotted = CIF start won")
    if extra_notes:
        lines.append("; ".join(extra_notes) + ".")
    if not compact:
        fig.text(0.5, 0.008, "\n".join(lines), ha="center", va="bottom",
                 fontsize=8, color="0.4", linespacing=1.25)
    # 报告图只有 8.6×5.8 in：底部要同时放条带 x 轴标签和注，
    # 三行注时留 17%，两行 14%。屏幕版省略脚注，只留条带 x 标签。
    # 左侧要放下条带的相名（报告图只有 8.6 in 宽，7% 会裁字）。
    plot_style.polish_figure(
        fig, grid=False, title_size=9.8, label_size=9.0,
        tick_size=8.1, legend_size=7.8, suptitle_size=11.5)
    fig.subplots_adjust(left=_left_margin(fig), right=0.985,
                        top=(0.86 if (compact and show_legend) else
                             (0.88 if compact else
                              (0.87 if show_legend else 0.90))),
                        bottom=(0.10 if compact else
                                (0.17 if len(lines) >= 3 else 0.14)),
                        hspace=_row_hspace(fig, compact=compact),
                        wspace=0.24)
    return fig


def draw_multi_structure(fig, rows, phase_set, *, title=None):
    """结构演化：Δa / Δc / ΔV / V/Z 四个小面板（每个只有每相一条线）。

    V 用 a·b·c 与 CIF 角度（批处理只精修 a/b/c）；V/Z 的 Z 优先用
    方案里的显示覆盖值，否则用 CIF/组成。参考相固定晶胞，不参与。
    `ViewConfig.structure_panels` 可只保留其中几块（如只留体积）。
    """
    rows = _rows(rows)
    if not rows or phase_set is None:
        return _placeholder(fig, "Structure evolution",
                            "Run a batch to see cell-volume evolution")
    samples = _visible_phases(phase_set, phase_set.sample_phases())
    if not samples:
        return _placeholder(
            fig, "Structure evolution",
            "No sample phase selected — open [Display…] in the View panel")
    frames = np.array([int(r["frame"]) for r in rows])
    lo, hi = frames.min() - 0.5, frames.max() + 0.5
    metrics = []
    for i, phase in enumerate(samples):
        info = phase_volume_series(rows, phase_set, phase)
        finite = np.isfinite(info["vol"]) & (info["vol"] > 0)
        if not np.any(finite):
            continue
        v0 = float(info["vol"][finite][0])
        metrics.append((i, phase, info, v0))
    if not metrics:
        return _placeholder(fig, "Structure evolution",
                            "No refined cell volumes in this batch")
    allowed = ("a", "c", "vol", "vz")
    requested = [key for key in
                 (getattr(getattr(phase_set, "views", None),
                          "structure_panels", ()) or ())
                 if key in allowed]
    panels = requested or list(allowed)
    use_z = all(math.isfinite(info["z"]) and info["z"] > 0
                for _i, _phase, info, _v0 in metrics)
    show_shade = _view_flag(phase_set, "show_shade")
    compact = _is_qt_canvas(fig)

    fig.clear()
    cols = 2 if len(panels) >= 2 else 1
    nrows = (len(panels) + cols - 1) // cols
    axes = fig.subplots(nrows, cols, squeeze=False).ravel()
    for extra in axes[len(panels):]:
        extra.set_axis_off()
    for index, kind in enumerate(panels):
        ax = axes[index]
        ax.set_label(f"structure-{kind}")
        letter = "abcdefg"[index]
        if show_shade:
            _shade(ax, phase_set, rows, lo, hi, False)
        if kind in ("a", "c"):
            for i, phase, _info, _v0 in metrics:
                raw = np.array([_num(r.get(f"{phase.label}_{kind}"))
                                for r in rows], dtype=float)
                good = np.isfinite(raw) & (raw > 0)
                if not np.any(good):
                    continue
                base = float(raw[good][0])
                rel = np.where(good, 100.0 * (raw / base - 1.0), np.nan)
                ax.plot(frames, rel, "-", lw=1.0, color=_color(phase, i),
                        label=phase.plot_label())
            ax.axhline(0.0, color="0.7", lw=0.6)
            ax.set_ylabel(f"Δ{kind}/{kind}₀ (%)", fontsize=8)
            ax.set_title(f"({letter}) Cell {kind} change", fontsize=9)
        elif kind == "vol":
            for i, phase, info, v0 in metrics:
                rel = 100.0 * (info["vol"] / v0 - 1.0)
                ax.plot(frames, rel, "-", lw=1.0, color=_color(phase, i),
                        label=phase.plot_label())
            ax.axhline(0.0, color="0.7", lw=0.6)
            ax.set_ylabel("ΔV/V₀ (%)", fontsize=8)
            ax.set_title(f"({letter}) Cell volume change", fontsize=9)
        else:                                   # vz
            for i, phase, info, _v0 in metrics:
                if use_z:
                    y = info["vol"] / info["z"]
                    err = info["vol_esd"] / info["z"]
                    label = f"{phase.plot_label()} (Z={info['z']:g})"
                else:
                    y = info["vol"]
                    err = info["vol_esd"]
                    label = phase.plot_label()
                color = _color(phase, i)
                ax.plot(frames, y, "o-", ms=2.2, lw=0.9, color=color,
                        label=label)
                good = np.isfinite(y) & np.isfinite(err) & (err > 0)
                if np.any(good):
                    # 置信带 + 误差棒：单帧时 fill_between 宽度为 0，
                    # 小误差时色带也几乎看不见；误差棒保证两种入口
                    # （目录/勾选帧）与任意帧数都能读出不确定度
                    # （2026-12-21 用户反馈）。
                    ax.fill_between(frames[good], (y - err)[good],
                                    (y + err)[good], color=color,
                                    alpha=0.28, lw=0)
                    ax.errorbar(frames[good], y[good], yerr=err[good],
                                fmt="none", ecolor=color, elinewidth=1.0,
                                capsize=2.2, capthick=1.0, alpha=0.75,
                                zorder=3)
            ax.set_ylabel("V/Z (Å³ per formula unit)" if use_z
                          else "V (Å³ per cell)", fontsize=8)
            ax.set_title(f"({letter}) " +
                         ("Volume per formula unit" if use_z
                          else "Cell volume"), fontsize=9)
        ax.set_xlim(lo, hi)
        ax.set_xlabel("frame", fontsize=8)
        ax.grid(alpha=0.25, linestyle=":")
        ax.tick_params(labelsize=7)
        _frame_ticks(ax)
        # 结构页没有底部条带当图例：第一块和 V/Z 块各放一个小图例。
        if (ax.get_legend_handles_labels()[0]
                and (index == 0 or kind == "vz")):
            ax.legend(fontsize=6.5, loc="best")

    fig.suptitle(title or f"Structure evolution — {len(rows)} frames",
                 fontsize=11)
    lines = [
        "V = a·b·c with CIF cell angles (the batch refines a/b/c only).",
    ]
    if "vz" in panels:
        if use_z:
            lines.append("V/Z = V / Z; Z from the scheme override or CIF.")
        else:
            lines.append("Z unavailable for some phase: showing V per cell.")
        lines.append("Error bars/bands: propagated cell esd.")
    refs = getattr(phase_set, "reference_phases", None)
    if callable(refs) and refs():
        lines.append("reference phases (fixed cell) are not shown.")
    if not compact:
        fig.text(0.5, 0.008, "\n".join(lines), ha="center", va="bottom",
                 fontsize=7.8, color=plot_style.MUTED, linespacing=1.25)
    plot_style.polish_figure(
        fig, grid=False, title_size=9.8, label_size=9.0,
        tick_size=8.1, legend_size=7.8, suptitle_size=11.5)
    fig.subplots_adjust(left=_left_margin(fig, base=0.075, needed_in=0.62),
                        right=0.985,
                        top=0.89 if compact else 0.93,
                        bottom=(0.10 if compact else
                                (0.16 if len(lines) >= 3 else 0.14)),
                        hspace=0.45, wspace=0.24)
    return fig


def draw_window_tracker(fig, rows, phase_set, *, title=None):
    """峰窗跟踪：质心/面积/峰高 vs 帧，质心 vs 某样品相分数。"""
    rows = _rows(rows)
    if not rows or phase_set is None:
        return _placeholder(
            fig, "Peak-window tracker",
            "Add a 2θ window in the preset to track a peak model-independently")
    windows = list(getattr(phase_set.views, "peak_windows", []) or [])
    if not windows:
        return _placeholder(
            fig, "Peak-window tracker",
            "Add a 2θ window in the preset to track a peak model-independently")
    frames = np.array([int(r["frame"]) for r in rows])
    fig.clear()
    axes = fig.subplots(2, 2)
    ax = axes[0, 0]
    for k, window in enumerate(windows):
        vals = [_num(r.get(f"win_{k}_centroid")) for r in rows]
        ax.plot(frames, vals, "o-", ms=2.0, lw=0.8,
                color=_PALETTE[k % len(_PALETTE)], label=window.name)
    ax.set_xlabel("frame", fontsize=8)
    ax.set_ylabel("centroid 2θ (°)", fontsize=8)
    ax.set_title("(a) Window centroid", fontsize=9)
    ax.grid(alpha=0.25, linestyle=":")
    if len(windows):
        ax.legend(fontsize=7, loc="best")
    ax = axes[0, 1]
    for k, window in enumerate(windows):
        vals = [_num(r.get(f"win_{k}_area")) for r in rows]
        ax.plot(frames, vals, "o-", ms=2.0, lw=0.8,
                color=_PALETTE[k % len(_PALETTE)], label=window.name)
    ax.set_xlabel("frame", fontsize=8)
    ax.set_ylabel("area", fontsize=8)
    ax.set_title("(b) Window area", fontsize=9)
    ax.grid(alpha=0.25, linestyle=":")
    if len(windows):
        ax.legend(fontsize=7, loc="best")
    ax = axes[1, 0]
    for k, window in enumerate(windows):
        vals = [_num(r.get(f"win_{k}_height")) for r in rows]
        ax.plot(frames, vals, "o-", ms=2.0, lw=0.8,
                color=_PALETTE[k % len(_PALETTE)], label=window.name)
    ax.set_xlabel("frame", fontsize=8)
    ax.set_ylabel("peak height", fontsize=8)
    ax.set_title("(c) Window height", fontsize=9)
    ax.grid(alpha=0.25, linestyle=":")
    ax = axes[1, 1]
    drawn = False
    for k, window in enumerate(windows):
        if not window.vs_phase:
            continue
        xs = np.array([_num(r.get(f"f_{window.vs_phase}"))
                       for r in rows], dtype=float)
        ys = np.array([_num(r.get(f"win_{k}_centroid"))
                       for r in rows], dtype=float)
        ok = np.isfinite(xs) & np.isfinite(ys)
        if np.count_nonzero(ok) < 2:
            continue
        color = _PALETTE[k % len(_PALETTE)]
        ax.plot(xs[ok], ys[ok], "o", ms=2.5, color=color,
                label=(f"{window.name} vs "
                       f"{_phase_display(phase_set, window.vs_phase)}"))
        if np.count_nonzero(ok) >= 3:
            try:
                coef = np.polyfit(xs[ok], ys[ok], 1)
                yy = np.polyval(coef, xs[ok])
                ss_res = float(np.sum((ys[ok] - yy) ** 2))
                ss_tot = float(np.sum((ys[ok] - np.mean(ys[ok])) ** 2))
                r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")
                if math.isfinite(r2):
                    ax.text(0.04, 0.94, f"R² = {r2:.3f}",
                            transform=ax.transAxes, fontsize=7, va="top",
                            color="0.3")
            except (ValueError, TypeError):
                pass
        drawn = True
    ax.set_xlabel("sample phase fraction", fontsize=8)
    ax.set_ylabel("centroid 2θ (°)", fontsize=8)
    ax.set_title("(d) Centroid vs fraction (model-independent)",
                 fontsize=9)
    ax.grid(alpha=0.25, linestyle=":")
    if drawn:
        ax.legend(fontsize=7, loc="best")
    for ax in axes.ravel()[:3]:
        _frame_ticks(ax)
    fig.suptitle(title or f"Peak-window tracker — {len(rows)} frames",
                 fontsize=11.5)
    plot_style.polish_figure(
        fig, grid=False, title_size=9.8, label_size=9.0,
        tick_size=8.1, legend_size=7.8, suptitle_size=11.5)
    fig.tight_layout(rect=(0, 0.02, 1, 0.95))
    return fig
