"""精修历次记录与对比（方案 A，2026-12-20）。

每次精修完成后保存一条**轻量快照**（不存曲线数组）：
  时间、输入上下文（曲线/CIF/几何/波长/2θ 范围/选项/背景）、
  拟合指标（Rwp/Rp/χ²/GoF/点数/参数数）、参数值与 esd、
  派生量（晶胞参数/体积、多相 wt% 相分数）。
内存里最多保留最近 10 条，并随工作区 session 恢复；重启不重算。

对比任意两条记录：
  * 输入/几何不同 → 明确警告 Rwp/Rp/χ²/esd 不可直接横向比较；
  * 选项/背景不同 → 提示指标变化可能只是设置不同；
  * 参数对比列出共同参数 + 新增（仅 B）+ 移除（仅 A），带两边 esd 与 Δ；
  * 派生量单列对比（晶胞 a/b/c/α/β/γ、体积、wt% 相分数）。

本模块只读；不改当前精修结果、不改拟合求解器（阶段级轨迹是后续方案 B）。
"""
from __future__ import annotations

import math
import os
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget)

from xrd_toolkit.gui import dialog_style, theme

HISTORY_LIMIT = 10

_CELL_NAMES = ("a", "b", "c", "alpha", "beta", "gamma")
_CELL_DISPLAY = {"a": "a", "b": "b", "c": "c",
                 "alpha": "α", "beta": "β", "gamma": "γ"}
_CELL_UNITS = {"a": "Å", "b": "Å", "c": "Å",
               "alpha": "°", "beta": "°", "gamma": "°"}
_HIDDEN_PARAMS = {"scale", "size_mix", "strain_mix"}
_BG_LABELS = {"auto": "自动基线", "auto_flat": "自动基线（仅基线）",
              "none": "无", "": "未记录"}
_METRIC_DEFS = (
    ("rwp", "Rwp (%)", True),
    ("rp", "Rp (%)", True),
    ("reduced_chi2", "reduced χ²（GoF）", True),
    ("chi2", "χ²（加权残差平方和）", True),
    ("n_obs", "数据点数", False),
    ("n_params", "参数个数", False),
)
_STATUS_TEXT = {"common": "共同", "added": "新增（仅 B）",
                "removed": "移除（仅 A）"}
_STATUS_RANK = {"common": 0, "added": 1, "removed": 2}


def _num(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _int_or_none(value):
    number = _num(value)
    return int(round(number)) if number is not None else None


def _is_cell_param(name: str) -> bool:
    """主相 a/b/c/α/β/γ 与额外相 label:a 等归入派生量，不重复进参数表。"""
    text = str(name or "")
    if text in _CELL_NAMES:
        return True
    if ":" in text:
        return text.split(":", 1)[1] in _CELL_NAMES
    return False


def _cell_volume_abc(abc, angles_deg) -> float:
    a, b, c = (float(v) for v in abc)
    al, be, ga = (math.radians(float(v)) for v in angles_deg)
    ca, cb, cg = math.cos(al), math.cos(be), math.cos(ga)
    inside = 1.0 - ca * ca - cb * cb - cg * cg + 2.0 * ca * cb * cg
    return a * b * c * math.sqrt(max(inside, 0.0))


def _derived_snapshot(result) -> dict:
    """从 FitResult 提取派生量：晶胞（含固定初值）、体积、wt% 相分数。"""
    params_raw = getattr(result, "params", None) or {}
    initial = getattr(result, "initial", None) or {}
    stderr = getattr(result, "stderr", None) or {}
    cell = {}
    # 主相：精修了就用拟合值 + esd，只列真正放开的晶胞参数（立方只列 a，
    # 避免把初值 b/c 当最终晶胞与精修后的 a 混在一起）；整组没放开时
    # 列 CIF 初值（无 esd），便于对比“晶胞固定 vs 放开”的两次记录。
    main_refined = [name for name in _CELL_NAMES
                    if _num(params_raw.get(name)) is not None]
    if main_refined:
        for name in main_refined:
            cell[name] = {
                "value": float(_num(params_raw.get(name))),
                "esd": _num(stderr.get(name)),
                "refined": True,
            }
    else:
        for name in _CELL_NAMES:
            val = _num(initial.get(name))
            if val is None:
                continue
            cell[name] = {"value": float(val), "esd": None,
                          "refined": False}
    # 额外相：result.params 总是带 label:a/b/c；按相判断有没有精修晶体，
    # 精修了只列放开的那几个，没精修列固定的 a/b/c。
    extra_by_phase = {}
    for raw_name, raw_value in params_raw.items():
        sname = str(raw_name)
        if ":" not in sname:
            continue
        phase, key = sname.split(":", 1)
        if key not in _CELL_NAMES:
            continue
        val = _num(raw_value)
        if val is None:
            continue
        extra_by_phase.setdefault(phase, []).append((sname, val))
    for phase, items in extra_by_phase.items():
        refined_items = [(name, val) for name, val in items
                         if name in initial]
        chosen = refined_items if refined_items else items
        for sname, val in chosen:
            refined = sname in initial
            cell[sname] = {
                "value": float(val),
                "esd": _num(stderr.get(sname)) if refined else None,
                "refined": bool(refined),
            }
    # 只有六个晶胞参数都放开（三斜全晶胞）时才有完整最终晶胞可算体积；
    # 高对称只精修部分参数时不再用初值硬凑体积。
    volume = None
    if all(_num(params_raw.get(name)) is not None
           for name in _CELL_NAMES):
        try:
            vol = _cell_volume_abc(
                [_num(params_raw.get(name)) for name in _CELL_NAMES[:3]],
                [_num(params_raw.get(name)) for name in _CELL_NAMES[3:]])
        except (TypeError, ValueError):
            vol = float("nan")
        if math.isfinite(vol):
            volume = {"value": float(vol), "esd": None}
    weights = []
    for row in (getattr(result, "phase_weights", None) or []):
        if isinstance(row, dict):
            label = row.get("label", "phase")
            wt = row.get("weight_percent")
            warning = row.get("warning", "")
        else:
            label = getattr(row, "label", "phase")
            wt = getattr(row, "weight_percent", None)
            warning = getattr(row, "warning", "")
        val = _num(wt)
        if val is None:
            continue
        weights.append({
            "label": str(label or "phase"),
            "value": float(val),
            "esd": None,
            "warning": str(warning or ""),
        })
    return {
        "cell": cell,
        "volume": volume,
        "phase_weights": weights,
        "phase_label": str(getattr(result, "phase_label", "") or ""),
        "phase_weight_note": str(
            getattr(result, "phase_weight_note", "") or ""),
    }


def make_history_entry(result, meta=None, note="", timestamp=None,
                       entry_id=None) -> dict:
    """把一次 FitResult + 拟合开始时的 meta 压成一条轻量可 JSON 的记录。"""
    meta = dict(meta or {})
    if timestamp is None:
        stamp = time.time()
        time_text = time.strftime("%Y-%m-%d %H:%M:%S",
                                  time.localtime(stamp))
    elif isinstance(timestamp, str):
        time_text = str(timestamp)
    else:
        stamp = float(timestamp)
        time_text = time.strftime("%Y-%m-%d %H:%M:%S",
                                  time.localtime(stamp))
    cif_path = str(meta.get("cif") or "")
    curve_key = meta.get("curve_key")
    context = {
        "curve_key": "" if curve_key is None else str(curve_key),
        "curve_title": str(meta.get("curve_title") or ""),
        "cif": cif_path,
        "cif_name": Path(cif_path).name if cif_path else "",
        "geometry": str(meta.get("geometry") or ""),
        "geometry_label": str(
            meta.get("geometry_label") or meta.get("geometry") or ""),
        "wavelength": _num(meta.get("wavelength")),
        "extra_paths": [str(path) for path in (meta.get("extra_paths") or [])
                        if str(path)],
        "processed": bool(meta.get("processed")),
        "free": [str(name) for name in (meta.get("free") or [])],
        "lebail": bool(meta.get("lebail")),
        "fixed": bool(meta.get("fixed")),
        "baseline": str(meta.get("baseline") or ""),
        "bg_mode": str(meta.get("bg_mode") or ""),
        "bg_window": _num(meta.get("bg_window")),
        "intensity_poly": int(meta.get("intensity_poly") or 0),
        "extra_lebail": bool(meta.get("extra_lebail")),
    }
    n_obs = _int_or_none(getattr(result, "n_obs", None))
    metrics = {
        "rwp": _num(getattr(result, "rwp", None)),
        "rp": _num(getattr(result, "rp", None)),
        "chi2": _num(getattr(result, "chi2", None)),
        "reduced_chi2": _num(getattr(result, "reduced_chi2", None)),
        "n_obs": n_obs,
        "n_params": _int_or_none(getattr(result, "n_params", None)),
        "success": bool(getattr(result, "success", False)),
        "message": str(getattr(result, "message", "") or ""),
    }
    data_range = {"min": None, "max": None, "n": n_obs}
    try:
        arr = np.asarray(getattr(result, "tth", None), dtype=float).ravel()
        arr = arr[np.isfinite(arr)]
        if arr.size:
            data_range["min"] = float(arr.min())
            data_range["max"] = float(arr.max())
            if data_range["n"] is None:
                data_range["n"] = int(arr.size)
    except (TypeError, ValueError):
        pass
    params_raw = getattr(result, "params", None) or {}
    stderr_raw = getattr(result, "stderr", None) or {}
    params = {}
    for raw_name, raw_value in params_raw.items():
        name = str(raw_name)
        if name in _HIDDEN_PARAMS or name.startswith("intensity_a"):
            continue
        if _is_cell_param(name):
            continue
        val = _num(raw_value)
        if val is None:
            continue
        params[name] = {
            "value": float(val),
            "esd": _num(stderr_raw.get(raw_name, stderr_raw.get(name))),
        }
    return {
        "id": str(entry_id or f"h{time.time_ns()}"),
        "time": time_text,
        "note": str(note or ""),
        "context": context,
        "metrics": metrics,
        "data_range": data_range,
        "params": params,
        "derived": _derived_snapshot(result),
    }


def normalize_history(entries, limit=HISTORY_LIMIT) -> list:
    """session/内存恢复入口：只留 dict，按时间顺序保留最近 limit 条。"""
    out = [dict(entry) for entry in (entries or [])
           if isinstance(entry, dict)]
    if limit is not None and limit >= 0 and len(out) > limit:
        out = out[-limit:] if limit else []
    return out


def append_history(history, entry, limit=HISTORY_LIMIT) -> list:
    """向历史列表追加一条并裁剪到最近 limit 条（原地修改，返回同一个表）。"""
    history.append(entry)
    if limit is not None and limit >= 0 and len(history) > limit:
        if limit:
            del history[:-limit]
        else:
            history.clear()
    return history


# ── 对比（纯函数，无 Qt）────────────────────────────────────
def _norm_path(path) -> str:
    text = str(path or "")
    if not text:
        return ""
    try:
        return os.path.normcase(os.path.abspath(os.path.expanduser(text)))
    except (OSError, ValueError):
        return text


def _curve_display(ctx: dict) -> str:
    return str(ctx.get("curve_title") or ctx.get("curve_key") or "未记录")


def _curve_identity(ctx: dict) -> str:
    key = str(ctx.get("curve_key") or "")
    return key if key else str(ctx.get("curve_title") or "")


def _cif_display(ctx: dict) -> str:
    cif = str(ctx.get("cif") or "")
    return str(ctx.get("cif_name") or (Path(cif).name if cif else "")
               or "未记录")


def _geometry_display(ctx: dict) -> str:
    label = str(ctx.get("geometry_label") or ctx.get("geometry")
                or "").strip()
    wl = _num(ctx.get("wavelength"))
    if label and wl is not None:
        return f"{label}（λ {wl:.4f} Å）"
    if label:
        return label
    if wl is not None:
        return f"λ {wl:.4f} Å"
    return "未记录"


def _bg_display(ctx: dict) -> str:
    mode = str(ctx.get("bg_mode") or "")
    window = _num(ctx.get("bg_window"))
    if mode in ("auto", "auto_flat") and window is not None and window > 0:
        return f"{_BG_LABELS.get(mode, mode)} {window:.2f}°"
    return _BG_LABELS.get(mode, mode or "未记录")


def _extra_display(ctx: dict) -> str:
    paths = [str(path) for path in (ctx.get("extra_paths") or [])
             if str(path)]
    if not paths:
        return "无"
    return "、".join(Path(path).name for path in paths)


def _range_triplet(entry: dict):
    data = entry.get("data_range") or {}
    return _num(data.get("min")), _num(data.get("max")), _int_or_none(
        data.get("n"))


def _range_display(entry: dict) -> str:
    lo, hi, n = _range_triplet(entry)
    if lo is None or hi is None:
        return "未记录"
    text = f"{lo:.2f}–{hi:.2f}°"
    if n is not None:
        text += f"（{n} 点）"
    return text


def _param_item(raw):
    if isinstance(raw, dict):
        return _num(raw.get("value")), _num(raw.get("esd"))
    return _num(raw), None


def _collect_input_diffs(a: dict, b: dict) -> list:
    """输入/几何差异（曲线、CIF、几何/波长、来源、2θ 范围、其他相）。"""
    ca = a.get("context") or {}
    cb = b.get("context") or {}
    diffs = []
    if _curve_identity(ca) != _curve_identity(cb):
        diffs.append(f"曲线不同（A「{_curve_display(ca)}」/"
                     f"B「{_curve_display(cb)}」）")
    if _norm_path(ca.get("cif")) != _norm_path(cb.get("cif")):
        diffs.append(f"CIF 不同（A「{_cif_display(ca)}」/"
                     f"B「{_cif_display(cb)}」）")
    ga = str(ca.get("geometry") or ca.get("geometry_label") or "")
    gb = str(cb.get("geometry") or cb.get("geometry_label") or "")
    wa = _num(ca.get("wavelength"))
    wb = _num(cb.get("wavelength"))
    wl_diff = ((wa is None) != (wb is None)
               or (wa is not None and wb is not None
                   and abs(wa - wb) > 1e-4))
    if ga != gb or wl_diff:
        diffs.append(f"几何/波长不同（A：{_geometry_display(ca)} / "
                     f"B：{_geometry_display(cb)}）")
    if ca.get("processed") != cb.get("processed"):
        def _src(ctx):
            return "处理产物" if ctx.get("processed") else "原始 1D"
        diffs.append(f"数据来源不同（A：{_src(ca)} / B：{_src(cb)}）")
    lo_a, hi_a, n_a = _range_triplet(a)
    lo_b, hi_b, n_b = _range_triplet(b)
    range_diff = (
        (lo_a is None) != (lo_b is None)
        or (hi_a is None) != (hi_b is None)
        or (lo_a is not None and lo_b is not None
            and abs(lo_a - lo_b) > 1e-3)
        or (hi_a is not None and hi_b is not None
            and abs(hi_a - hi_b) > 1e-3)
        or n_a != n_b)
    if range_diff:
        diffs.append(f"数据范围/点数不同（A：{_range_display(a)} / "
                     f"B：{_range_display(b)}）")
    ea = tuple(sorted(_norm_path(path) for path in
                      (ca.get("extra_paths") or []) if str(path)))
    eb = tuple(sorted(_norm_path(path) for path in
                      (cb.get("extra_paths") or []) if str(path)))
    if ea != eb:
        diffs.append(f"其他相不同（A：{_extra_display(ca)} / "
                     f"B：{_extra_display(cb)}）")
    return diffs


def _option_diffs(ca: dict, cb: dict) -> list:
    diffs = []
    fa = [str(name) for name in (ca.get("free") or [])]
    fb = [str(name) for name in (cb.get("free") or [])]
    if set(fa) != set(fb):
        only_a = [name for name in fa if name not in set(fb)]
        only_b = [name for name in fb if name not in set(fa)]
        bits = []
        if only_a:
            bits.append("A 多 " + "、".join(only_a))
        if only_b:
            bits.append("B 多 " + "、".join(only_b))
        diffs.append("自由参数不同（" + "；".join(bits) + "）")
    if bool(ca.get("lebail")) != bool(cb.get("lebail")):
        diffs.append("精修模式不同（A：{} / B：{}）".format(
            "Le Bail" if ca.get("lebail") else "结构精修",
            "Le Bail" if cb.get("lebail") else "结构精修"))
    if bool(ca.get("fixed")) != bool(cb.get("fixed")):
        diffs.append("固定仪器不同（A：{} / B：{}）".format(
            "是" if ca.get("fixed") else "否",
            "是" if cb.get("fixed") else "否"))
    elif ca.get("fixed") and cb.get("fixed"):
        ba = str(ca.get("baseline") or "")
        bb = str(cb.get("baseline") or "")
        if ba != bb:
            diffs.append("固定仪器基线不同（A：「{}」/ B：「{}」）".format(
                ba or "未命名", bb or "未命名"))
    pa = int(ca.get("intensity_poly") or 0)
    pb = int(cb.get("intensity_poly") or 0)
    if pa != pb:
        diffs.append("强度多项式不同（A：{} / B：{}）".format(
            f"{pa} 阶" if pa else "无", f"{pb} 阶" if pb else "无"))
    ma = str(ca.get("bg_mode") or "")
    mb = str(cb.get("bg_mode") or "")
    wa = _num(ca.get("bg_window"))
    wb = _num(cb.get("bg_window"))
    bg_diff = ma != mb
    if not bg_diff and ma in ("auto", "auto_flat"):
        bg_diff = ((wa is None) != (wb is None)
                   or (wa is not None and wb is not None
                       and abs(wa - wb) > 0.005))
    if bg_diff:
        diffs.append(f"背景设置不同（A：{_bg_display(ca)} / "
                     f"B：{_bg_display(cb)}）")
    if ((ca.get("extra_paths") or cb.get("extra_paths"))
            and bool(ca.get("extra_lebail"))
            != bool(cb.get("extra_lebail"))):
        diffs.append("其他相默认 Le Bail 不同（A：{} / B：{}）".format(
            "是" if ca.get("extra_lebail") else "否",
            "是" if cb.get("extra_lebail") else "否"))
    return diffs


def _status_value(left, right) -> str:
    if left is not None and right is not None:
        return "common"
    if left is not None:
        return "removed"
    return "added"


def _metric_row(key: str, label: str, a_val, b_val) -> dict:
    delta = (b_val - a_val
             if a_val is not None and b_val is not None else None)
    return {"key": key, "label": label, "a": a_val, "b": b_val,
            "delta": delta}


def _phase_map(derived: dict) -> dict:
    out = {}
    for row in (derived.get("phase_weights") or []):
        if isinstance(row, dict):
            label = str(row.get("label") or "phase")
            val = _num(row.get("value"))
            if val is None:
                val = _num(row.get("weight_percent"))
            esd = _num(row.get("esd"))
            warning = str(row.get("warning") or "")
        else:
            label = str(getattr(row, "label", "phase") or "phase")
            val = _num(getattr(row, "weight_percent", None))
            esd = None
            warning = str(getattr(row, "warning", "") or "")
        if val is None:
            continue
        out[label] = {"value": float(val), "esd": esd,
                      "warning": warning}
    return out


def compare_entries(a: dict, b: dict) -> dict:
    """对比两条历史记录：指标 Δ、输入/选项警告、参数、派生量。"""
    a = a if isinstance(a, dict) else {}
    b = b if isinstance(b, dict) else {}
    same_record = (a is b) or bool(
        str(a.get("id") or "") and a.get("id") == b.get("id"))
    ca = a.get("context") or {}
    cb = b.get("context") or {}
    input_diffs = _collect_input_diffs(a, b)
    option_diffs = _option_diffs(ca, cb)
    warnings = []
    if same_record:
        warnings.append("ℹ A 和 B 选的是同一条记录；请换一条不同的记录再比较。")
    if input_diffs:
        warnings.append(
            "⚠ 输入/几何不同：" + "；".join(input_diffs)
            + "。两次的 Rwp、Rp、χ²、esd 与 wt% 相分数不能直接横向比较，"
              "只能分别判断各自拟合是否合理。")
    if option_diffs:
        warnings.append(
            "⚠ 精修选项/背景设置不同：" + "；".join(option_diffs)
            + "。指标变化可能只是设置不同，不代表精度进步。")
    if (not same_record and ca.get("processed") and cb.get("processed")):
        warnings.append(
            "ℹ 两次都是处理产物（等权权重）：Rwp、esd、wt% 只作相对参考。")
    ma = a.get("metrics") or {}
    mb = b.get("metrics") or {}
    metric_rows = []
    for key, label, lower_better in _METRIC_DEFS:
        row = _metric_row(key, label, _num(ma.get(key)), _num(mb.get(key)))
        row["lower_better"] = lower_better
        metric_rows.append(row)

    pa = a.get("params") or {}
    pb = b.get("params") or {}
    order = []
    for source in (pa, pb):
        for name in source:
            if name not in order:
                order.append(name)
    param_rows = []
    for name in order:
        in_a = name in pa
        in_b = name in pb
        av, ae = _param_item(pa.get(name)) if in_a else (None, None)
        bv, be = _param_item(pb.get(name)) if in_b else (None, None)
        if av is None and bv is None:
            continue
        status = _status_value(av, bv)
        delta = (bv - av) if av is not None and bv is not None else None
        param_rows.append({
            "name": name, "status": status,
            "a": av, "a_esd": ae, "b": bv, "b_esd": be, "delta": delta,
        })
    param_rows.sort(key=lambda row: _STATUS_RANK[row["status"]])

    da = a.get("derived") or {}
    db = b.get("derived") or {}
    derived_rows = []
    cell_a = da.get("cell") or {}
    cell_b = db.get("cell") or {}
    cell_names = []
    for name in _CELL_NAMES:
        if name in cell_a or name in cell_b:
            cell_names.append(name)
    for name in list(cell_a) + list(cell_b):
        if name not in cell_names:
            cell_names.append(name)

    def _cell_label(key: str):
        if ":" in key:
            phase, sub = key.split(":", 1)
            return (f"{phase} · {_CELL_DISPLAY.get(sub, sub)}",
                    _CELL_UNITS.get(sub, ""))
        return _CELL_DISPLAY.get(key, key), _CELL_UNITS.get(key, "")

    for name in cell_names:
        av, ae = _param_item(cell_a.get(name)) if name in cell_a \
            else (None, None)
        bv, be = _param_item(cell_b.get(name)) if name in cell_b \
            else (None, None)
        if av is None and bv is None:
            continue
        status = _status_value(av, bv)
        delta = (bv - av) if av is not None and bv is not None else None
        display, unit = _cell_label(name)
        derived_rows.append({
            "category": "晶胞", "name": display, "unit": unit,
            "status": status, "a": av, "a_esd": ae,
            "b": bv, "b_esd": be, "delta": delta, "fmt": "cell",
        })
    vol_a = _num((da.get("volume") or {}).get("value")) \
        if isinstance(da.get("volume"), dict) else None
    vol_b = _num((db.get("volume") or {}).get("value")) \
        if isinstance(db.get("volume"), dict) else None
    if vol_a is not None or vol_b is not None:
        derived_rows.append({
            "category": "晶胞", "name": "V", "unit": "Å³",
            "status": _status_value(vol_a, vol_b),
            "a": vol_a, "a_esd": None, "b": vol_b, "b_esd": None,
            "delta": (vol_b - vol_a
                      if vol_a is not None and vol_b is not None else None),
            "fmt": "cell",
        })
    weights_a = _phase_map(da)
    weights_b = _phase_map(db)
    phase_labels = []
    for source in (weights_a, weights_b):
        for label in source:
            if label not in phase_labels:
                phase_labels.append(label)
    for label in phase_labels:
        item_a = weights_a.get(label)
        item_b = weights_b.get(label)
        av = item_a["value"] if item_a else None
        ae = item_a["esd"] if item_a else None
        bv = item_b["value"] if item_b else None
        be = item_b["esd"] if item_b else None
        derived_rows.append({
            "category": "相分数", "name": label, "unit": "wt%",
            "status": _status_value(av, bv),
            "a": av, "a_esd": ae, "b": bv, "b_esd": be,
            "delta": (bv - av) if av is not None and bv is not None else None,
            "fmt": "wt",
        })
    derived_notes = []
    if not weights_a and not weights_b:
        derived_notes.append(
            "相分数：两次都没有多相 wt% 相分数（单相精修或定量不可用）。")
    elif not weights_a or not weights_b:
        missing = "A" if not weights_a else "B"
        derived_notes.append(
            f"{missing} 没有多相 wt% 相分数（单相精修或定量不可用），"
            "相分数差异只作参考。")
    return {
        "same_record": bool(same_record),
        "warnings": warnings,
        "input_diffs": input_diffs,
        "option_diffs": option_diffs,
        "metrics": metric_rows,
        "params": param_rows,
        "derived": derived_rows,
        "derived_notes": derived_notes,
        "status": {
            "a": {"success": bool(ma.get("success")),
                  "message": str(ma.get("message") or "")},
            "b": {"success": bool(mb.get("success")),
                  "message": str(mb.get("message") or "")},
        },
    }


# ── 界面：历次精修对比对话框 ────────────────────────────────
def _fmt_metric(key: str, value) -> str:
    number = _num(value)
    if number is None:
        return "—"
    if key in ("n_obs", "n_params"):
        return str(int(round(number)))
    if key in ("rwp", "rp"):
        return f"{number:.3f}"
    if key in ("reduced_chi2", "chi2"):
        return f"{number:.4g}"
    return f"{number:.6g}"


def _fmt_metric_delta(key: str, value) -> str:
    number = _num(value)
    if number is None:
        return "—"
    if key in ("n_obs", "n_params"):
        return f"{int(round(number)):+d}"
    if key in ("rwp", "rp"):
        return f"{number:+.3f}"
    if key in ("reduced_chi2", "chi2"):
        return f"{number:+.4g}"
    return f"{number:+.6g}"


def _fmt_num(value, digits=6) -> str:
    number = _num(value)
    return "—" if number is None else f"{number:.{digits}g}"


def _fmt_delta(value, digits=6, signed=True) -> str:
    number = _num(value)
    if number is None:
        return "—"
    if not signed:
        return f"{number:.{digits}f}"
    if number == 0:
        return "0"
    return f"{number:+.{digits}g}"


def _short_time(text) -> str:
    raw = str(text or "").strip()
    if not raw:
        return "—"
    if len(raw) >= 16 and raw[4] == "-":
        return raw[5:16]
    return raw


def _setup_table(table: QTableWidget, headers, stretch_col=None) -> None:
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setFrameShape(QFrame.NoFrame)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeToContents)
    if stretch_col is not None:
        header.setSectionResizeMode(stretch_col, QHeaderView.Stretch)
    else:
        header.setStretchLastSection(True)


class HistoryDialog(QDialog):
    """历次精修记录 + 任意两次对比（只读，不改当前结果）。"""

    def __init__(self, history, parent=None):
        super().__init__(parent)
        self.setWindowTitle("历次精修对比")
        self.resize(940, 700)
        self.history = normalize_history(history)
        self.compare = None
        self._build_ui()
        self._populate_history()
        self._select_defaults()
        self.refresh()

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        hint = QLabel(
            "每次精修完成自动保留一条轻量快照（最多 10 条，随会话恢复）。"
            "选 A（基准）和 B（对比）查看指标、参数和派生量变化；"
            "这里只读，不会改动当前精修结果。双击历史表某行可把它设为 B。")
        hint.setWordWrap(True)
        theme.hint(hint)
        lay.addWidget(hint)

        self.history_table = QTableWidget()
        _setup_table(
            self.history_table,
            ["#", "时间", "曲线", "CIF", "模式", "背景",
             "Rwp (%)", "Rp (%)", "GoF", "备注"],
            stretch_col=2)
        self.history_table.setMinimumHeight(110)
        self.history_table.setMaximumHeight(190)
        self.history_table.cellDoubleClicked.connect(
            self._on_history_double_clicked)
        lay.addWidget(self.history_table)

        controls = QHBoxLayout()
        controls.setSpacing(6)
        controls.addWidget(QLabel("A（基准）"))
        self.combo_a = QComboBox()
        self.combo_a.currentIndexChanged.connect(self.refresh)
        controls.addWidget(self.combo_a, 1)
        controls.addSpacing(8)
        controls.addWidget(QLabel("B（对比）"))
        self.combo_b = QComboBox()
        self.combo_b.currentIndexChanged.connect(self.refresh)
        controls.addWidget(self.combo_b, 1)
        lay.addLayout(controls)

        self.warning_label = QLabel("")
        self.warning_label.setWordWrap(True)
        self.warning_label.setTextInteractionFlags(
            Qt.TextSelectableByMouse)
        theme.tone(self.warning_label, "muted")
        lay.addWidget(self.warning_label)

        self.tabs = QTabWidget()

        # 指标与选项：A/B 拟合状态、指标表、选项差异。
        metrics_tab = QWidget()
        metrics_lay = QVBoxLayout(metrics_tab)
        metrics_lay.setContentsMargins(6, 6, 6, 6)
        metrics_lay.setSpacing(4)
        self.fit_status_label = QLabel("")
        self.fit_status_label.setWordWrap(True)
        theme.hint(self.fit_status_label)
        metrics_lay.addWidget(self.fit_status_label)
        self.metrics_table = QTableWidget()
        _setup_table(
            self.metrics_table,
            ["指标", "A（基准）", "B（对比）", "Δ（B−A）"],
            stretch_col=0)
        metrics_lay.addWidget(self.metrics_table, 1)
        self.options_label = QLabel("")
        self.options_label.setWordWrap(True)
        self.options_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        theme.hint(self.options_label)
        metrics_lay.addWidget(self.options_label)
        self.tabs.addTab(metrics_tab, "指标与选项")

        # 参数对比：共同 + 新增/移除 + esd。
        params_tab = QWidget()
        params_lay = QVBoxLayout(params_tab)
        params_lay.setContentsMargins(6, 6, 6, 6)
        params_lay.setSpacing(4)
        self.params_note = QLabel("")
        self.params_note.setWordWrap(True)
        theme.hint(self.params_note)
        params_lay.addWidget(self.params_note)
        self.params_table = QTableWidget()
        _setup_table(
            self.params_table,
            ["参数", "状态", "A 拟合值", "A esd",
             "B 拟合值", "B esd", "Δ（B−A）"],
            stretch_col=0)
        params_lay.addWidget(self.params_table, 1)
        self.tabs.addTab(params_tab, "参数对比")

        # 派生量：晶胞参数/体积 + wt% 相分数。
        derived_tab = QWidget()
        derived_lay = QVBoxLayout(derived_tab)
        derived_lay.setContentsMargins(6, 6, 6, 6)
        derived_lay.setSpacing(4)
        self.derived_note = QLabel("")
        self.derived_note.setWordWrap(True)
        theme.hint(self.derived_note)
        derived_lay.addWidget(self.derived_note)
        self.derived_table = QTableWidget()
        _setup_table(
            self.derived_table,
            ["类别", "名称", "状态", "A", "A esd",
             "B", "B esd", "Δ（B−A）"],
            stretch_col=1)
        derived_lay.addWidget(self.derived_table, 1)
        self.tabs.addTab(derived_tab, "派生量")
        lay.addWidget(self.tabs, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        dialog_style.style_button_box(buttons)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        lay.addWidget(buttons)

    def _populate_history(self):
        self.combo_a.blockSignals(True)
        self.combo_b.blockSignals(True)
        self.combo_a.clear()
        self.combo_b.clear()
        for idx, entry in enumerate(self.history):
            ctx = entry.get("context") or {}
            metrics = entry.get("metrics") or {}
            curve = (ctx.get("curve_title") or ctx.get("curve_key")
                     or f"曲线 {idx + 1}")
            rwp = _num(metrics.get("rwp"))
            rwp_text = f"Rwp {rwp:.3f}%" if rwp is not None else "Rwp —"
            label = (f"#{idx + 1} · {_short_time(entry.get('time'))} · "
                     f"{curve} · {rwp_text}")
            self.combo_a.addItem(label, idx)
            self.combo_b.addItem(label, idx)
        self.combo_a.blockSignals(False)
        self.combo_b.blockSignals(False)

        table = self.history_table
        table.setRowCount(len(self.history))
        for row, idx in enumerate(range(len(self.history) - 1, -1, -1)):
            entry = self.history[idx]
            ctx = entry.get("context") or {}
            metrics = entry.get("metrics") or {}
            cif = (ctx.get("cif_name")
                   or Path(str(ctx.get("cif") or "")).name)
            curve = ctx.get("curve_title") or ctx.get("curve_key") or "—"
            mode = "Le Bail" if ctx.get("lebail") else "结构精修"
            values = [
                f"#{idx + 1}",
                str(entry.get("time") or "—"),
                str(curve),
                str(cif or "—"),
                mode,
                _bg_display(ctx),
                _fmt_metric("rwp", metrics.get("rwp")),
                _fmt_metric("rp", metrics.get("rp")),
                _fmt_metric("reduced_chi2", metrics.get("reduced_chi2")),
                str(entry.get("note") or ""),
            ]
            free = "、".join(str(name) for name in (ctx.get("free") or []))
            tooltip = (
                f"#{idx + 1} {entry.get('time') or ''}\n"
                f"曲线：{curve}\nCIF：{cif or '—'}\n"
                f"几何：{_geometry_display(ctx)}\n"
                f"背景：{_bg_display(ctx)}\n"
                f"自由参数：{free or '—'}\n"
                f"备注：{entry.get('note') or '—'}")
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                if col in (6, 7, 8):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                item.setToolTip(tooltip)
                table.setItem(row, col, item)

    def _select_defaults(self):
        if not self.history:
            self.combo_a.setEnabled(False)
            self.combo_b.setEnabled(False)
            return
        b_idx = len(self.history) - 1
        a_idx = max(0, b_idx - 1)
        for combo, idx in ((self.combo_a, a_idx), (self.combo_b, b_idx)):
            pos = combo.findData(idx)
            combo.blockSignals(True)
            combo.setCurrentIndex(pos if pos >= 0 else 0)
            combo.blockSignals(False)

    def _on_history_double_clicked(self, row, _col=0):
        if not self.history:
            return
        idx = len(self.history) - 1 - int(row)
        pos = self.combo_b.findData(idx)
        if pos >= 0:
            self.combo_b.setCurrentIndex(pos)

    def refresh(self, *_args):
        """按当前 A/B 选择重算并刷新所有对比表（不弹任何模态框）。"""
        clear_tables = (
            self.metrics_table, self.params_table, self.derived_table)
        if not self.history:
            self.compare = None
            self.warning_label.setText(
                "还没有历次精修记录：完成一次精修后会自动保存。")
            theme.tone(self.warning_label, "muted")
            self.fit_status_label.setText("")
            self.options_label.setText("")
            self.params_note.setText("")
            self.derived_note.setText("")
            for table in clear_tables:
                table.setRowCount(0)
            return
        idx_a = self.combo_a.currentData()
        idx_b = self.combo_b.currentData()
        if idx_a is None or idx_b is None:
            return
        self.compare = compare_entries(
            self.history[int(idx_a)], self.history[int(idx_b)])
        cmp = self.compare
        if cmp["warnings"]:
            self.warning_label.setText("\n".join(cmp["warnings"]))
            severe = any(str(line).startswith("⚠")
                         for line in cmp["warnings"])
            theme.tone(self.warning_label, "warn" if severe else "muted")
        else:
            self.warning_label.setText(
                "两次输入、几何与精修选项一致：指标与参数可以直接比较"
                "变化（Δ = B − A）。")
            theme.tone(self.warning_label, "muted")
        self._fill_metrics(cmp)
        self._fill_params(cmp)
        self._fill_derived(cmp)

    def _fill_metrics(self, cmp):
        st_a = cmp["status"]["a"]
        st_b = cmp["status"]["b"]

        def _side(side, st):
            word = "收敛" if st.get("success") else "未收敛"
            msg = str(st.get("message") or "").strip()
            return f"{side}：{word}" + (f"（{msg}）" if msg else "")

        self.fit_status_label.setText(
            _side("A", st_a) + "    " + _side("B", st_b))
        table = self.metrics_table
        rows = cmp["metrics"]
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            key = row["key"]
            tooltip = "Δ = B − A"
            if row.get("lower_better"):
                tooltip += "；该指标越低越好"
            values = [
                row["label"],
                _fmt_metric(key, row["a"]),
                _fmt_metric(key, row["b"]),
                _fmt_metric_delta(key, row["delta"]),
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                if col:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                item.setToolTip(tooltip)
                table.setItem(i, col, item)
        option_diffs = cmp["option_diffs"]
        if option_diffs:
            self.options_label.setText(
                "精修选项/背景差异：\n"
                + "\n".join(f"• {line}" for line in option_diffs))
        else:
            self.options_label.setText("精修选项与背景设置一致。")

    def _fill_params(self, cmp):
        rows = cmp["params"]
        table = self.params_table
        table.setRowCount(len(rows))
        counts = {"common": 0, "added": 0, "removed": 0}
        for row in rows:
            counts[row["status"]] += 1
        if rows:
            self.params_note.setText(
                f"共同 {counts['common']} 项 · "
                f"新增（仅 B）{counts['added']} 项 · "
                f"移除（仅 A）{counts['removed']} 项；"
                "Δ = B − A，参数已含各自 esd。")
        else:
            self.params_note.setText("两次都没有可对比的拟合参数。")
        for i, row in enumerate(rows):
            delta_text = ("—" if row["delta"] is None
                          else _fmt_delta(row["delta"]))
            values = [
                row["name"],
                _STATUS_TEXT.get(row["status"], row["status"]),
                _fmt_num(row["a"]),
                _fmt_num(row["a_esd"]),
                _fmt_num(row["b"]),
                _fmt_num(row["b_esd"]),
                delta_text,
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                if col >= 2:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col == 1:
                    if row["status"] == "added":
                        theme.tone_item(item, "info")
                        item.setToolTip("只在 B（对比）出现的新增参数")
                    elif row["status"] == "removed":
                        theme.tone_item(item, "muted")
                        item.setToolTip("只在 A（基准）出现，B 中已移除")
                    else:
                        item.setToolTip("两次都有的共同参数")
                elif col in (3, 5):
                    item.setToolTip("参数 esd（拟合标准误）")
                elif col == 6:
                    item.setToolTip("Δ = B − A")
                table.setItem(i, col, item)

    def _fill_derived(self, cmp):
        rows = cmp["derived"]
        table = self.derived_table
        table.setRowCount(len(rows))
        n_cell = sum(1 for row in rows if row["category"] == "晶胞")
        n_phase = sum(1 for row in rows if row["category"] == "相分数")
        parts = []
        if n_cell:
            parts.append(f"晶胞参数/体积 {n_cell} 项")
        if n_phase:
            parts.append(f"相分数 {n_phase} 项")
        note = " · ".join(parts) if parts else "没有可对比的派生量。"
        if cmp["derived_notes"]:
            note += "\n" + "\n".join(cmp["derived_notes"])
        self.derived_note.setText(note)
        for i, row in enumerate(rows):
            unit = str(row.get("unit") or "")
            name = f"{row['name']} ({unit})" if unit else str(row["name"])
            is_wt = row.get("fmt") == "wt"
            if is_wt:
                def _val(v):
                    number = _num(v)
                    return "—" if number is None else f"{number:.3f}"

                def _delta(v):
                    number = _num(v)
                    if number is None:
                        return "—"
                    return "0" if number == 0 else f"{number:+.3f}"
            else:
                def _val(v):
                    return _fmt_num(v)

                def _delta(v):
                    return _fmt_delta(v)
            values = [
                str(row.get("category") or ""),
                name,
                _STATUS_TEXT.get(row["status"], row["status"]),
                _val(row["a"]),
                _val(row["a_esd"]),
                _val(row["b"]),
                _val(row["b_esd"]),
                _delta(row["delta"]),
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                if col >= 3:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col == 2:
                    if row["status"] == "added":
                        theme.tone_item(item, "info")
                        item.setToolTip("只在 B（对比）出现")
                    elif row["status"] == "removed":
                        theme.tone_item(item, "muted")
                        item.setToolTip("只在 A（基准）出现，B 中已移除")
                elif col == 7:
                    item.setToolTip("Δ = B − A")
                table.setItem(i, col, item)
