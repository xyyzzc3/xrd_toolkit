"""校准页的纯逻辑（零 Qt）：状态模型 + 采纳判据 + 表格取值。

从 calib.py 拆出来（纯搬迁）。这里的东西**不许 import Qt**：只吃
dict、吐 dict/字符串，所以能脱离界面直接单测（TestCalibModel），
将来也能给 CLI 复用。界面层（calib / calib_table / calib_panel）
只负责把判断显示出来、把用户动作翻译成对 state 的写入。
"""
from __future__ import annotations      # 注解延迟求值 → 类型注解不 import Qt

import numpy as np

from typing import TYPE_CHECKING

from xrd_toolkit.services.calibrants import DEFAULT_CALIBRANT

if TYPE_CHECKING:      # 只为类型注解：本模块运行时零 Qt
    from PySide6.QtWidgets import QMainWindow


# 结果种类（校准功能页的累积命名前缀）。原始 = 起点（借来的条目），
# custom = 手输/手改的几何（用户 2026-09-28 第 1 条：它也要进累积列表，
# 否则"改完切走就找不回来、也不能放进 A/B 槽或当基准"），auto / manual
# 是校准动作产出的结果；refined 自 2026-10-08 删 [再精修] 按钮后不再有
# 新产出，保留只为历史结果与已存配置的 method 照常显示。
KIND_LABELS = {"raw": "原始", "auto": "自动取点", "manual": "手动选点",
               "refined": "精修", "custom": "自定义"}
SLOT_LABELS = {"current": "当前配置", "A": "A", "B": "B"}
# "当前配置"的替换门槛（px）：新结果的环位偏差要比当前配置好**这么多**
# 才自动采纳。依据：同一张图重复跑，几何参数会抖（PONI 1.6~2.2 px）而环
# 位偏差只抖 0.014~0.029 px——改善小于 0.05 px 时"变好"是跑动噪声。
SOURCE_IMPROVE_MIN_PX = 0.05

def _calib_state(window: QMainWindow) -> dict:
    """校准状态（懒创建）：选点 + 累积结果 + 三个槽（当前配置 / A / B）。

    键：
      points        [(x, y, 环号), ...] 用户点的点
      selected      右键选中的点下标（None = 没选）——「手动」小节里
                    改它的环号用（2026-10-03：原先右键弹输入框改，模态
                    对话框在 macOS 全屏下有卡死输入的前科，改成选中+面板改）
      results       累积的几何结果，按产生顺序：
                    [{"name": 原始/自动取点1/手动选点1/…, "kind":
                     raw|auto|manual|refined, "result": 几何 dict（带 metrics）}]
      slots         {"current"/"A"/"B": 结果名 | None}——三个槽各指向一条
                    结果；A/B 默认空。current 为 None 时"当前配置"是手输/
                    手改的独立几何（显示"自定义"）
      pinned        {"A": bool, "B": bool} 槽被用户手动选过 → 新结果不覆盖
      next_slot     轮换指针（A→B→A…），新结果按它填没被钉住的槽
      current_geom  当前配置的几何（_collect_geometry 的 7 键 + beam_center_rc）
      current_from  它的来处说明（"借用 lmfp1_lab6" / "手输" / 结果名）
      current_metrics / current_error  当前配置的指标（异步算）
      custom        True = 手输或手改过（表头显示"自定义"）
      counters      {"auto": n, ...} 累积命名计数
      calibrant     当前本次校准用的标样（pyFAI 名称，默认 LaB6）；
                    换标样会清空选点/结果（几何保留），见 _clear_calib_session
      n_rings       参与画环/判环/精修/指标的理论环数
      n_rings_auto  True = n_rings 按几何自动算（完整落在图像内的环数）；
                    False = 用户手改过
    """
    state = getattr(window, "calib_state", None)
    if state is None:
        state = window.calib_state = {
            "points": [], "selected": None, "results": [],
            "slots": {"current": None, "A": None, "B": None},
            "pinned": {"A": False, "B": False}, "next_slot": "A",
            "current_geom": None, "current_from": None,
            "current_metrics": None, "current_error": None,
            "custom": False, "counters": {},
            "calibrant": DEFAULT_CALIBRANT, "n_rings": 16,
            "n_rings_auto": True}
    # 旧状态/测试里手搭的 dict 可能没有标样键：补默认值，别让
    # _calib_sync/画图在 KeyError 上炸掉。
    state.setdefault("calibrant", DEFAULT_CALIBRANT)
    state.setdefault("n_rings", 16)
    state.setdefault("n_rings_auto", True)
    return state


def _clear_calib_session(state: dict) -> None:
    """换标样时清空"相对于这套理论环"的一切：选点、结果、A/B 槽、指标。

    **几何、来处、血缘、custom 标记都保留**——距离/PONI/倾斜角是仪器
    属性，与标样无关；换标样后它们仍是同一份起点。清空后像刚进校准页
    一样重新登记一条"原始"（当前几何），A/B 仍能跟它比。
    """
    old_current = state["slots"].get("current")
    state["points"] = []
    state["selected"] = None
    state["results"] = []
    state["slots"] = {"current": None, "A": None, "B": None}
    state["pinned"] = {"A": False, "B": False}
    state["next_slot"] = "A"
    state["current_metrics"] = None
    state["current_error"] = None
    state["counters"] = {}
    state.pop("manual_n", None)
    # 当前几何若来自一条被清掉的结果，说明文字别再挂着那个已经不存在的
    # 名字；借来的条目/手输的来处照旧保留。
    if old_current and state.get("current_from") == old_current:
        state["current_from"] = "换标样前保留的几何"
    if state.get("current_geom") is not None:
        state["results"].append(
            {"name": _next_name(state, "raw"), "kind": "raw",
             "result": _geom_to_result_shape(state["current_geom"])})


def _metrics_dev(metrics) -> float:
    """指标 dict 的环位偏差（px）。没有指标 / 无可用环信号 → None。"""
    dev = (metrics or {}).get("dev_px")
    return float(dev) if dev is not None and np.isfinite(dev) else None


def _result_dev(result) -> float:
    """这条结果的环位偏差（px）——取它附带的 metrics。没有 → None。

    注意口径：结果 dict 里**套着** metrics；而"当前配置"的指标本身就是
    metrics（state["current_metrics"]）——混用会让比较永远判"比不出来"
    （踩过：cur_dev 恒为 None，于是每条新结果都被无条件采纳）。
    """
    return _metrics_dev((result or {}).get("metrics"))


def _result_by_name(state: dict, name):
    """按名字取结果条目（{"name","kind","result"}）；没有 → None。"""
    for item in state["results"]:
        if item["name"] == name:
            return item
    return None


def _next_name(state: dict, kind: str) -> str:
    """累积命名：自动取点1、手动选点1、自动取点2…（每种各数各的）。"""
    n = state["counters"].get(kind, 0) + 1
    state["counters"][kind] = n
    return f"{KIND_LABELS[kind]}{n}"


def _add_result(state: dict, kind: str, result: dict) -> str:
    """把一次校准结果挂进累积列表，返回它的名字。"""
    name = _next_name(state, kind)
    state["results"].append({"name": name, "kind": kind, "result": result})
    return name


def _add_custom_result(state: dict, geom: dict, base_result: dict = None) -> str:
    """把**手输/手改的几何**作为一条结果挂进累积列表，返回它的名字。

    用户 2026-09-28 第 1 条："校准自定义的几何配置不会计入原始值或者说不会
    存储在选框里"——改之前手输几何只活在 `state["current_geom"]` 里（一个
    没有户口的变量）：它显示在"当前配置"那一列，但**从不进 results 表**，
    所以 A/B 下拉（选项 = 结果名）里没有它、切走就找不回来、也不能当基准。
    现在它与自动/手动结果一视同仁地进表，于是三个槽都能放它。

    存的是**结果形状**（px 键，与其他结果同形），像素尺寸与波长不在其中
    ——它们不参与拟合，回填时由 `_result_to_geom(result, base)` 从当前几何
    继承（用户手输的那两个值就活在当前几何里）。
    """
    result = dict(base_result or _geom_to_result_shape(geom))
    result.setdefault("metrics", None)      # 指标由 _refresh_current_metrics
    return _add_result(state, "custom", result)   # 异步补（同当前配置那一列）


def _fill_slot(state: dict, name: str) -> str:
    """新结果按 A→B→A… 填进**没被钉住**的槽，返回日志说明片段。

    槽被手动选过（pinned）就跳过；两个都钉住 → 只进列表、不占槽（否则
    你正在看的对比会被悄悄换掉）。
    """
    order = ("A", "B")
    start = order.index(state.get("next_slot", "A"))
    for i in range(2):
        slot = order[(start + i) % 2]
        if not state["pinned"][slot]:
            state["slots"][slot] = name
            state["next_slot"] = order[(start + i + 1) % 2]
            return f"填进对比位 {slot}"
    return "对比位 A、B 都已钉住，只进列表"


def _adopt_decision(state: dict, name: str) -> tuple:
    """新结果要不要换成当前配置：返回 (是否采纳, 说明)。

    纯函数（不碰 window），便于直接单测。

    **用户 2026-09-30 改的口径：只要你按了按钮（自动 / 手动 / 精修），结果
    一律采纳成当前配置**——原话"只要是用户操作的，无论自动手动精修都填入
    当前，让用户看到变化"。原先那条"要比当前配置好 ≥0.05 px 才换"的门槛
    因此退休：阈值判得再对，青环不动，用户就会以为精修没生效（原话："由于
    自动填入是按顺序，导致精修完需要自己选才能看到变化"）。

    采纳说明里**照旧把两边的环位偏差都写出来**（好了多少 / 差了多少都写，
    不藏）；覆盖你手输/手改的几何时额外点一句"它仍留在结果列表里"——
    东西没丢，只是当前用的换了。SOURCE_IMPROVE_MIN_PX 现在只用来分档措辞
    （优于 / 差不多 / 差多少），不再决定采纳与否。
    """
    item = _result_by_name(state, name)
    if item is None:
        return False, f"没有这条结果：{name}"
    dev = _result_dev(item["result"])
    cur_dev = _metrics_dev(state.get("current_metrics"))
    cur_txt = state.get("current_from") or "当前配置"
    dev_txt = f"环位偏差 {dev:.2f} px" if dev is not None else "无可用环信号"
    custom_tail = ("；手动输入或修改的配置仍保留在结果列表（自定义）中，"
                   "可随时重新选择" if state.get("custom") else "")
    if state["slots"]["current"] is None and not state.get("custom"):
        # 借来的出发点：它是在别的批次的图上量出来的，环位偏差在这张图上
        # 没有可比性——它是起点，不是候选者（新批次的第一条结果总是采纳）
        return True, (f"当前配置 → {name}（新批次的第一条结果，直接采纳；"
                      f"原先是{cur_txt}，{dev_txt}）")
    if cur_dev is None or dev is None:
        return True, f"当前配置 → {name}（{dev_txt}）{custom_tail}"
    diff = cur_dev - dev
    if diff >= SOURCE_IMPROVE_MIN_PX:
        verdict = f"比 {cur_txt} 的 {cur_dev:.2f} px 好 {diff:.2f} px"
    elif diff <= -SOURCE_IMPROVE_MIN_PX:
        verdict = f"比 {cur_txt} 的 {cur_dev:.2f} px 差 {-diff:.2f} px"
    else:
        verdict = (f"与 {cur_txt} 的 {cur_dev:.2f} px 差不多"
                   f"（差 {abs(diff):.2f} px）")
    return True, f"当前配置 → {name}（{dev_txt}，{verdict}）{custom_tail}"


def _geom_to_result_shape(geom: dict) -> dict:
    """当前配置几何（_collect_geometry 形状）→ 结果形状（px 键），
    这样三个槽里的东西长得一样，对比代码只认一种形状。"""
    g = _geom_px_keys(geom)
    return {"dist_m": g["dist_m"], "poni1_px": g["poni1_px"],
            "poni2_px": g["poni2_px"], "rot1_deg": g["rot1_deg"],
            "rot2_deg": g["rot2_deg"],
            "beam_center_rc": geom.get("beam_center_rc")}


def _result_to_geom(result: dict, base: dict) -> dict:
    """结果（px 键）→ 当前配置几何（_collect_geometry 形状）。

    像素尺寸与波长沿用当前配置（它们不参与拟合），距离 / PONI / 倾斜角 /
    束心取结果。
    """
    out = dict(base or {})
    pixel = out.get("pixel_size_m")
    out["dist_m"] = result["dist_m"]
    out["rot1_deg"] = result["rot1_deg"]
    out["rot2_deg"] = result["rot2_deg"]
    out["beam_center_rc"] = result.get("beam_center_rc")
    if pixel:
        out["poni1_m"] = result["poni1_px"] * pixel
        out["poni2_m"] = result["poni2_px"] * pixel
    return out


def _slot_result(state: dict, slot: str):
    """某个槽当前指向的结果 dict（结果形状）；空 → None。

    "当前配置"槽为空时返回手输/手改的几何（按结果形状转换，指标取
    current_metrics）——三个槽在对比表里因此是同一种东西。
    """
    name = state["slots"].get(slot)
    if name:
        item = _result_by_name(state, name)
        if item is not None:
            out = dict(item["result"])
            out.setdefault("metrics", None)
            return out
    if slot == "current" and state.get("current_geom") is not None:
        out = _geom_to_result_shape(state["current_geom"])
        out["metrics"] = state.get("current_metrics")
        return out
    return None


def _slot_label(state: dict, slot: str) -> str:
    """槽在表头显示的说明：结果名 / "自定义" / "借用 …"。"""
    name = state["slots"].get(slot)
    if name:
        return name
    if slot == "current":
        return "自定义" if state.get("custom") else (state.get("current_from")
                                                      or "—")
    return "—"


def _row_values(res) -> dict:
    """一条结果（结果形状，可为 None）的各行数值：行键 → float|None。"""
    if res is None:
        return {key: None for key, *_ in COMPARE_ROWS}
    bc = res.get("beam_center_rc") or (None, None)
    return {"dist": res.get("dist_m"),
            "center_r": bc[0] if len(bc) == 2 else None,
            "center_c": bc[1] if len(bc) == 2 else None,
            "dev": _result_dev(res),
            "poni1": res.get("poni1_px"), "poni2": res.get("poni2_px"),
            "rot1": res.get("rot1_deg"), "rot2": res.get("rot2_deg")}


def _fmt_row(key_: str, value) -> str:
    """某行数值的显示串（无值 / NaN → "—"）。"""
    if value is None or not np.isfinite(value):
        return "—"
    _key, _name, scale, fmt, _d = _row_spec(key_)
    return f"{value * scale:{fmt}}"


def _delta_text(base_res, res, key_: str) -> str:
    """Δ 行：该列 − 基准列（只给开了 Δ 的行；基准列自身显示 "—"）。"""
    if base_res is res or not _row_spec(key_)[4]:
        return "—"
    b = _row_values(base_res)[key_]
    v = _row_values(res)[key_]
    if b is None or v is None or not (np.isfinite(b) and np.isfinite(v)):
        return "—"
    return f"{(v - b) * _row_spec(key_)[2]:+.2f}"


def _verdict(ref_res, ref_name: str, others) -> str:
    """结论行：**每个候选都跟参照那一列比，两边的名字都写全**。

    others = [(名字, 结果), ...]——除参照列以外**有内容**的那几列。

    参照列现在**固定是「当前配置」**（见 calib_table._refresh_table）：用户
    2026-09-30 把「对比基准」下拉框删了，要求直接报"当前配置和 A、B 对比分别
    怎么样，随着用户选择 ab 当前进行变化"。参照列仍由调用方给（本函数不假定），
    所以将来若要再放开选择，改调用方一处即可。

    历史：2026-09-28 第 2 条"数据结论不受对比基准的影响"说的是当时**结论
    写死了以「当前配置」为参照、切基准时一个字都不变**（Δ 行才看基准列）——
    那一版让参照跟着下拉框走；2026-09-30 更进一步：不要下拉框了，参照永远
    是当前配置，A、B 各自报。
    """
    if ref_res is None:
        return (f"结论：{ref_name} 暂无结果，无法判定（请先运行一次自动或手动"
                f"校准，或将一条结果选入{ref_name}列）")
    ref_dev = _result_dev(ref_res)
    if ref_dev is None:
        return (f"结论：{ref_name} 没有可用环位偏差，无法判定"
                f"（请查看上方两列数值自行判断）")
    tell, nums = [], [f"{ref_name} {ref_dev:.2f} px"]
    for name, res in others:
        dev = _result_dev(res) if res is not None else None
        if dev is None:
            tell.append(f"{name} 没有可用环位偏差，判不了")
            continue
        nums.append(f"{name} {dev:.2f} px")
        diff = dev - ref_dev
        if abs(diff) < SOURCE_IMPROVE_MIN_PX:
            tell.append(f"{name} 与 {ref_name} 差不多（差 {abs(diff):.2f} px，"
                        f"小于 {SOURCE_IMPROVE_MIN_PX:.2f} px 视为持平）")
        elif diff < 0:
            tell.append(f"{name} 比 {ref_name} 好 {abs(diff):.2f} px")
        else:
            tell.append(f"{name} 比 {ref_name} 差 {abs(diff):.2f} px")
    if not tell:
        return (f"结论：{ref_name} 还没有可比的候选"
                f"（请将另一份结果放入对比位 A 或 B，或先运行一次自动校准）")
    return ("结论：" + "；".join(tell)
            + "（环位偏差 " + " ｜ ".join(nums) + "）")


def _geom_px_keys(g: dict) -> dict:
    """_collect_geometry 的输出 → 画图/指标共用的 px 键几何（PONI 米→px）。"""
    return dict(
        pixel_size_m=g["pixel_size_m"], wavelength_m=g["wavelength_m"],
        dist_m=g["dist_m"], poni1_px=g["poni1_m"] / g["pixel_size_m"],
        poni2_px=g["poni2_m"] / g["pixel_size_m"],
        rot1_deg=g["rot1_deg"], rot2_deg=g["rot2_deg"])


# ── 对比：三列（当前配置 / A / B）+ 基准可选的 Δ 行 ───────────
# 量白名单：一行一个标量。前四个是"判拟合好坏"要看的（环位偏差）与
# "几何尺度差多少"要看的（距离 / 环心）；PONI 与倾斜角标 ⚠ —— 它们与
# 距离/波长近简并，差异大不等于更准。自洽残差**不入表**：它量的是迭代
# 收没收敛，不是拟合得好不好。
# (行键, 行名, 显示缩放, 格式, 是否给 Δ 行)
COMPARE_ROWS = (
    ("dist", "距离 (mm)", 1e3, ".2f", True),
    ("center_r", "束心行 (px)", 1.0, ".2f", False),
    ("center_c", "束心列 (px)", 1.0, ".2f", False),
    ("dev", "环位偏差 (px)", 1.0, ".2f", True),
    ("poni1", "PONI1 (px) ⚠", 1.0, ".2f", False),
    ("poni2", "PONI2 (px) ⚠", 1.0, ".2f", False),
    ("rot1", "rot1 (°) ⚠", 1.0, ".4f", False),
    ("rot2", "rot2 (°) ⚠", 1.0, ".4f", False),
)


COMPARE_HINT = ("⚠ 是退化方向：两列差异大不等于更准；判优劣看环位偏差"
                "与图上重合度")


# ── 校准页与校准图面板共用的常量 ──────────────────────────
SNAP_TOL_DEG = 0.5      # 判环容差（2θ 度；与 snap_ring 默认一致）

MIN_POINTS = 3          # 手动校准最低点数

MIN_RINGS = 2           # 手动校准最低覆盖环数

PANEL_SCALE = 560       # 校准图面板最长边（像素，图太大就按此缩小）

RING_COLOR = "#00e5ff"  # 理论环 / 用户点标记色（青）

SELECT_COLOR = "#ffd24d"  # 右键选中的那个选点的高亮圈（金黄）——
                          # 与青色区分开，一眼看出"现在改的是它"

CP_COLOR = "#3dff3d"    # pyFAI 控制点标记色（绿）

# 校准模式的坞宽上限：给绘图区留出的宽度（校准图面板 560 px 缩放目标 +
# 边距）。点环选点是在图上做的，坞再宽就把图挤到没法点了。
CALIB_PANEL_RESERVE_PX = 620


def _row_spec(key_: str):
    """按行键取 (行名, 缩放, 格式, 有无 Δ 行)。"""
    for spec in COMPARE_ROWS:
        if spec[0] == key_:
            return spec
    raise KeyError(key_)
