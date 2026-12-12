"""通用 N 相原位视图（2026-11-17）。

从 `insitu_plots` 的 LMFP 专用四视图抽出来的通用版：

  * draw_multi_trends   —— 样品相分数堆叠 + 每相 a/c 相对变化 + Rwp；
  * draw_multi_summary  —— 分数、每相 a/c、Rwp/状态汇总；
  * draw_window_tracker —— 用户配置的 2θ 峰窗（质心/面积/峰高），
                           可与某个样品相的分数做相关（模型无关检查）。

行数据来自 `GenericBatch.rows`：`f_<label>`、`<label>_a`、`<label>_c`、
`win_<k>_centroid/area/height`、`rwp`、`status`。LMFP 预设只是把
PhaseSpec 的 display_name/颜色/分数对和 (200) 峰窗填好，不写死物理。
"""
import math

import numpy as np
from matplotlib.ticker import MaxNLocator

from xrd_toolkit.simulation.insitu_plots import (
    MINORITY_FRACTION, _finite_pairs, _num, _placeholder, _status_markers,
    mark_cif_starts)

_PALETTE = ("#1f5fa8", "#e08a1e", "#2a9d8f", "#8e5aa8",
            "#c0392b", "#16a085", "#7f8c8d", "#d35400")

# 相存在条带阈值（分数量纲：0.05 = 5%；wt 模式自动换算成 5）
PRESENCE_THRESHOLD = 0.05


def _color(phase, index):
    return getattr(phase, "color", None) or _PALETTE[index % len(_PALETTE)]


def _frame_int(row):
    try:
        return int(row.get("frame"))
    except (TypeError, ValueError):
        return None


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


def phase_presence_runs(rows, label, *, use_wt,
                        threshold=PRESENCE_THRESHOLD):
    """某相分数 ≥ threshold 的连续帧段 [(首帧, 末帧), …]（含首末）。

    threshold 是分数量纲（0.05 = 5%），wt 模式自动 ×100。趋势/汇总图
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
    """优先用户注释；否则按 ViewConfig.shade_phase 自动分充/放电段。

    自动口径与旧 LMFP 汇总图一致：该相分数最低的帧 = 转折帧，左侧蓝、
    右侧橙，虚线标转折。通用预设不设 shade_phase 就不画。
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


def _draw_presence(ax, rows, samples, use_wt, lo, hi):
    """相存在条带：每个样品相一行，分数 ≥5% 的帧涂色。"""
    ax.set_label("phase-presence")
    if not samples:
        ax.set_axis_off()
        return
    ax.set_xlim(lo, hi)
    ax.set_ylim(len(samples) - 0.5, -0.5)
    for i, phase in enumerate(samples):
        color = _color(phase, i)
        for start, end in phase_presence_runs(
                rows, phase.label, use_wt=use_wt):
            ax.broken_barh([(start, end - start + 1)], (i - 0.3, 0.6),
                           facecolors=color, alpha=0.8, edgecolors="none")
    ax.set_yticks(range(len(samples)))
    ax.set_yticklabels([phase.plot_label() for phase in samples],
                       fontsize=6.5)
    ax.tick_params(axis="y", length=0, pad=2)
    ax.tick_params(axis="x", labelsize=7)
    ax.set_xlabel("frame", fontsize=8)
    ax.grid(False)
    for spine in ("top", "right", "left"):
        ax.spines[spine].set_visible(False)
    ax.set_title("Phase presence (fraction ≥ 5%)", fontsize=7,
                 loc="left", color="0.4", pad=2)
    _frame_ticks(ax)


def draw_multi_trends(fig, rows, phase_set, *, title=None):
    """样品相分数堆叠 / 每相 a,c 相对变化 / Rwp / 相存在条带。

    分数面板按方案的 show_wt 选 f_相 或 wt_相；旧数据没有 wt 时整幅
    图退回 f（两个量纲不能共用一条轴）。
    """
    rows = _rows(rows)
    if not rows:
        return _placeholder(fig, "In-situ multi-phase batch",
                            "Choose a frame folder and press [Start]")
    samples = phase_set.sample_phases() if phase_set is not None else []
    use_wt = use_weight_fraction(rows, phase_set)
    scale = _fraction_scale(use_wt)
    frames = np.array([int(r["frame"]) for r in rows])
    lo, hi = frames.min() - 0.5, frames.max() + 0.5
    fig.clear()
    grid = fig.add_gridspec(3, 2, height_ratios=(1.0, 1.0, 0.28))
    axes = np.array([
        [fig.add_subplot(grid[0, 0]), fig.add_subplot(grid[0, 1])],
        [fig.add_subplot(grid[1, 0]), fig.add_subplot(grid[1, 1])]])
    strip_ax = fig.add_subplot(grid[2, :])

    ax = axes[0, 0]
    _shade(ax, phase_set, rows, lo, hi, use_wt)
    base = np.zeros(len(rows))
    suffix = "wt%" if use_wt else "f"
    for i, phase in enumerate(samples):
        vals = _fraction_values(rows, phase, use_wt, zero_fill=True)
        ax.fill_between(frames, base, base + vals, alpha=0.35,
                        color=_color(phase, i),
                        label=f"{phase.plot_label()} ({suffix})")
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
    if samples:
        ax.legend(fontsize=7, loc="best")

    for idx, axis in enumerate(("a", "c")):
        ax = axes[0, 1] if idx == 0 else axes[1, 0]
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
            ax.plot(frames, rel, "-", lw=0.9, color=_color(phase, i),
                    alpha=0.35,
                    label=f"{phase.plot_label()} ({axis}₀ {base_v:.3f} Å)")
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
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=7, loc="best")

    ax = axes[1, 1]
    _shade(ax, phase_set, rows, lo, hi, use_wt)
    rwp = np.array([_num(r.get("rwp")) for r in rows], dtype=float)
    ax.plot(frames, rwp, "o-", ms=2.5, color="#c0392b")
    _status_markers(ax, rows, "rwp")
    ax.set_xlim(lo, hi)
    ax.set_ylabel("Rwp (%)", fontsize=8)
    ax.set_title("(d) Rwp / anomaly status", fontsize=9)
    ax.grid(alpha=0.25, linestyle=":")

    _draw_presence(strip_ax, rows, samples, use_wt, lo, hi)
    marked = mark_cif_starts(axes.ravel(), rows)
    for ax in list(axes.ravel()) + [strip_ax]:
        ax.tick_params(labelsize=7)
        _frame_ticks(ax)
    fig.suptitle(title or f"In-situ multi-phase batch — {len(rows)} frames",
                 fontsize=11)
    # 一行放不下（会压到 x 轴标签、右端还会被画布裁掉），拆行并留白。
    lines = [
        ("phase fractions are Rietveld wt% (sample phases normalized)."
         if use_wt else
         "phase fractions are relative scattering intensity, not wt%."),
        "faded cell markers = minority-phase estimate (not reliable).",
        "bottom strip = phase present (fraction ≥ 5%).",
    ]
    if marked:
        lines.append("Purple dotted verticals = CIF start won.")
    fig.text(0.5, 0.008, "\n".join(lines), ha="center", va="bottom",
             fontsize=8, color="0.4", linespacing=1.25)
    # 三行网格 + 底部条带：固定边距比 tight_layout 稳（小画布上后者会
    # 因为条带的标题/x 标签放不下而放弃排版）。
    fig.subplots_adjust(left=0.065, right=0.985, top=0.92,
                        bottom=0.125 if marked else 0.115,
                        hspace=0.42, wspace=0.24)
    return fig


def draw_multi_summary(fig, rows, phase_set, *, title=None):
    """汇总：分数 / 每相 a / 每相 c / Rwp+状态；底部条带 + 参考相 wt%。"""
    rows = _rows(rows)
    if not rows:
        return _placeholder(fig, "In-situ multi-phase batch",
                            "Choose a frame folder and press [Start]")
    samples = phase_set.sample_phases() if phase_set is not None else []
    getter = getattr(phase_set, "reference_phases", None)
    references = getter() if callable(getter) else []
    references = [phase for phase in references
                  if any(math.isfinite(_num(r.get(f"wt_{phase.label}")))
                         for r in rows)]
    use_wt = use_weight_fraction(rows, phase_set)
    scale = _fraction_scale(use_wt)
    frames = np.array([int(r["frame"]) for r in rows])
    lo, hi = frames.min() - 0.5, frames.max() + 0.5
    fig.clear()
    bottom = 0.36 if references else 0.28
    grid = fig.add_gridspec(3, 2, height_ratios=(1.0, 1.0, bottom))
    axes = np.array([
        [fig.add_subplot(grid[0, 0]), fig.add_subplot(grid[0, 1])],
        [fig.add_subplot(grid[1, 0]), fig.add_subplot(grid[1, 1])]])
    strip_ax = fig.add_subplot(grid[2, 0] if references else grid[2, :])
    ref_ax = fig.add_subplot(grid[2, 1]) if references else None
    for ax, _kind in ((axes[0, 0], "f"), (axes[0, 1], "a"),
                      (axes[1, 0], "c"), (axes[1, 1], "rwp")):
        _shade(ax, phase_set, rows, lo, hi, use_wt)
        ax.set_xlim(lo, hi)
        ax.grid(alpha=0.25, linestyle=":")
        ax.tick_params(labelsize=7)
        _frame_ticks(ax)
    ax = axes[0, 0]
    for i, phase in enumerate(samples):
        vals = _fraction_values(rows, phase, use_wt)
        ax.plot(frames, vals, "o-", ms=2.2, lw=0.8,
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
    if samples:
        ax.legend(fontsize=7, loc="best")
    for ax, axis in ((axes[0, 1], "a"), (axes[1, 0], "c")):
        for i, phase in enumerate(samples):
            x, y, e = _finite_pairs(
                rows, f"{phase.label}_{axis}",
                esd=f"{phase.label}_{axis}_esd")
            if len(x):
                color = _color(phase, i)
                ax.errorbar(x, y, yerr=e, fmt="o-", ms=2.2, lw=0.8,
                            capsize=1.5, elinewidth=0.6, color=color,
                            alpha=0.35, label=phase.plot_label())
                # 实心点 = 该相占多数（f >= 50%；wt 口径换算成 50%）
                frac = {int(r["frame"]): value for r, value in zip(
                    rows, _fraction_values(rows, phase, use_wt))}
                solid = np.array([frac.get(int(xi), float("nan"))
                                  >= MINORITY_FRACTION * scale for xi in x])
                if np.any(solid):
                    ax.plot(np.asarray(x)[solid], np.asarray(y)[solid],
                            "o", ms=2.2, color=color, label="_nolegend_")
        ax.set_ylabel(f"{axis} (Å)", fontsize=8)
        ax.set_title(f"({'b' if axis == 'a' else 'c'}) Cell {axis}",
                     fontsize=9)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=7, loc="best")
    ax = axes[1, 1]
    ax.plot(frames, [_num(r.get("rwp")) for r in rows], "o-",
            ms=2.2, lw=0.8, color="#c0392b", label="Rwp")
    _status_markers(ax, rows, "rwp")
    ax.set_ylabel("%", fontsize=8)
    ax.set_title("(d) Rwp / anomaly status", fontsize=9)
    if ax.get_legend_handles_labels()[0]:
        ax.legend(fontsize=7, loc="lower left")

    _draw_presence(strip_ax, rows, samples, use_wt, lo, hi)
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
        ref_ax.set_xlabel("frame", fontsize=8)
        ref_ax.set_ylabel("wt (%)", fontsize=8)
        if len(references) == 1:
            # 单条线直接在图题里点名，不另放图例
            ref_ax.set_title(
                f"(f) {references[0].plot_label()} wt% — "
                "reference (excluded)", fontsize=9)
        else:
            ref_ax.set_title("(f) Reference phases wt% (excluded)",
                             fontsize=9)
            ref_ax.legend(fontsize=6.5, loc="best")
        ref_ax.grid(alpha=0.25, linestyle=":")
        ref_ax.tick_params(labelsize=7)
        _frame_ticks(ref_ax)

    n_ok = sum(1 for r in rows if str(r.get("status")) == "ok")
    fig.suptitle(title or (f"In-situ multi-phase summary — {len(rows)} "
                           f"frames, ok {n_ok}/{len(rows)}"), fontsize=11)
    lines = [
        ("sample fractions are Rietveld wt%." if use_wt else
         "sample fractions are relative scattering intensity (not wt%)."),
        "faded cell points = minority-phase estimate (not reliable); "
        "bottom strip = phase present (fraction ≥ 5%).",
    ]
    fig.text(0.5, 0.008, "\n".join(lines), ha="center", va="bottom",
             fontsize=8, color="0.4", linespacing=1.25)
    # 报告图只有 8.6×5.8 in：底部要同时放条带 x 轴标签和两行注，
    # 留 14%（参考相小面板多一行标题也不挤）。
    # 左侧要放下条带的相名（报告图只有 8.6 in 宽，7% 会裁字）。
    fig.subplots_adjust(left=0.09, right=0.985, top=0.92, bottom=0.14,
                        hspace=0.42, wspace=0.24)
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
    for ax in axes.ravel():
        ax.tick_params(labelsize=7)
    for ax in axes.ravel()[:3]:
        _frame_ticks(ax)
    fig.suptitle(title or f"Peak-window tracker — {len(rows)} frames",
                 fontsize=11)
    fig.tight_layout(rect=(0, 0.02, 1, 0.95))
    return fig
