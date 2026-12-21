"""几何配置条目的进出口：加载/保存 .poni、删条目、保存为配置。

从 calib.py 拆出来（纯搬迁）：这些动的是**文件与注册表**
（config_user.json / .poni），与校准页的界面无关。
"""
import re
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import (
    QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
    QMainWindow, QMessageBox, QPushButton)

from xrd_toolkit import config, paths
from xrd_toolkit.gui import dialog_style
from xrd_toolkit.gui.calib_model import _calib_state, _result_by_name
from xrd_toolkit.gui.panel_state import _log, _reload_config_combo
from xrd_toolkit.gui.tasks import user_error_text


def _import_poni(window: QMainWindow, apply_now: bool = True) -> None:
    """[加载参数]：读 .poni 交换格式几何文件 → 存成用户配置条目。

    .poni 是 pyFAI 生态通用的几何交换格式（别的工具/命令行标定的
    结果常以这种文件交付）。导入 = 解析出几何 → 照 GUI 配置条目的
    形状存进本地 config_user.json（与 [保存为配置] 同源，重启仍
    在）→ 下拉框重建并自动选中（_apply_config 立即生效）。pyFAI
    只在点击时导入：CLI 用户与纯测试环境不为此多背启动依赖。
    """
    from xrd_toolkit.gui.calib import (_borrow_entry, _calib_sync)   # 破循环：见本模块说明
    path_str, _ = QFileDialog.getOpenFileName(
        window, "选择 .poni 几何文件",
        str(dialog_style.last_dir("geometry_poni", Path.home())),
        "pyFAI 几何 (*.poni);;所有文件 (*)")
    if not path_str:
        return
    dialog_style.remember_dir("geometry_poni", path_str)
    p = Path(path_str)
    try:
        import pyFAI
        ai = pyFAI.load(str(p))
    except Exception as err:
        _log(window, f".poni 读取失败 {p.name}（{user_error_text(err)}）")
        return
    # 必备几何字段缺一不可（探测器库不认识旧型号时 pixel 可能缺失）
    missing = [field for field, val in (
        ("dist", ai.dist), ("poni1", ai.poni1), ("poni2", ai.poni2),
        ("rot1", ai.rot1), ("rot2", ai.rot2),
        ("wavelength", ai.wavelength),
        ("pixel", getattr(ai, "pixel1", None) or getattr(ai, "pixel2", None)),
    ) if val is None]
    if missing:
        _log(window, f"这个 .poni 缺少几何字段：{'、'.join(missing)}"
                     f"（pyFAI 字段名），无法导入")
        return
    pixel = float(ai.pixel1)   # 配置只有单一像素尺寸：非方像素取 pixel1
    if float(ai.pixel2) != pixel:
        _log(window, "注意：.poni 像素非方形（pixel1≠pixel2），配置只"
                     "存单一像素尺寸，已取 pixel1")
    # 束心 = getFit2D 的直射束落点（含倾斜修正）：正是配置条目的 B
    # 语义（B ≠ PONI，探测器有倾斜时两者差可达 23 px，见 config.py
    # 注释）——不能直接用 poni/pixel 投影。约定核实过：pyFAI 里
    # centerX = 列、centerY = 行，与内置 lmfp1_lab6 条目的实测值吻合。
    fit2d = ai.getFit2D()
    entry = {
        "label": p.stem,
        "geometry": {
            "pixel_size_m": pixel,
            "wavelength_m": float(ai.wavelength),
            "dist_m": float(ai.dist),
            "poni1_m": float(ai.poni1),
            "poni2_m": float(ai.poni2),
            "rot1_deg": float(np.degrees(ai.rot1)),
            "rot2_deg": float(np.degrees(ai.rot2)),
        },
        "beam_center": (float(fit2d.centerY), float(fit2d.centerX)),
    }
    # key = 文件名清洗（只留字母数字下划线）；数字开头补前缀，
    # 撞名依次补 _poni1/_poni2…（注册表含内置，循环避开全部重名）
    key = re.sub(r"[^A-Za-z0-9_]", "_", p.stem)
    if not key or key[0].isdigit():
        key = "poni_" + key
    base, n = key, 1
    while key in config.CONFIGS:
        key = f"{base}_poni{n}"
        n += 1
    try:
        is_new = config.save_user_config(key, entry)
    except ValueError as err:
        _log(window, f".poni 导入失败（{err}）")
        return
    if apply_now:
        _reload_config_combo(window, key)
        # 导入的几何同时成为"当前配置"的起点（新批次的导入通道），并把
        # 像素确认清掉——像素值换了必须重新确认
        window.calib_pixel_ok_m = None
        _borrow_entry(window, key)
        _log(window, f"已导入 .poni → 配置条目 {key}"
                     f"（{'新增' if is_new else '覆盖同名条目'}，已自动选中，"
                     f"重启后仍在）；注意 .poni 不携带标样信息，校准时仍按"
                     f"当前「标样」选择（默认 LaB₆）")
        _calib_sync(window)
    else:
        # 管理几何页里导入：只加条目并选中，不偷偷换当前几何；
        # 用户点 [设为当前] 才切换。
        manager = getattr(window, "_geom_manager", None)
        refresh = getattr(manager, "refresh_geometry_combo", None)
        if callable(refresh):
            refresh(key)
        # 外层坞顶「几何」下拉也要立刻出现新条目（但不切换当前几何）
        dock_sync = getattr(window, "_geom_row_sync", None)
        if callable(dock_sync):
            dock_sync()
        _log(window, f"已导入 .poni → 配置条目 {key}"
                     f"（{'新增' if is_new else '覆盖同名条目'}，"
                     f"已加入管理几何下拉，点 [设为当前] 生效）")


def _save_poni(window: QMainWindow, key=None) -> None:
    """[保存参数]：把几何写成标准 .poni 文件。

    key 给定 = 管理几何页里选中的那条几何条目（不动校准当前配置）；
    不给 = 老口径：优先校准页「当前配置」，否则当前几何条目。

    用户 2026-09-28 第 2 条（2甲①）查出来的：这个按钮原先存的是**坞顶
    「几何配置」选中条目**的几何——手输/手改过当前配置之后按它，导出的
    还是那条旧条目的数字（"改完保存，文件里是旧的"，最容易让人以为改动
    没生效）。现在与同栏的 [保存为配置] 同一个口径：**存当前配置**（校准
    页表里第一列那个，含手输/自定义）。没有校准状态（不在校准页）才退回
    条目几何。

    保存内容 = 探测器距离 / 中心点 / 像素尺寸 / 波长 / 倾斜角。
    中心点在 .poni 标准里就是 poni1/poni2 米制坐标（像素束心含
    显示语义、不含倾斜修正，不属于几何量——加载回来时由
    getFit2D 重算，往返探测已验证自洽）。作业规格里的"掩膜文件
    路径"是可选项：引擎尚未支持掩膜，且 pyFAI .poni 格式本身没
    有掩膜字段，故不写。保存成功记日志（列出保存内容与**来处**，
    供核对）。默认文件名 = {配置名}.poni、默认目录 outputs/，同
    [加载参数] 共用一套读写口径（pyFAI 只在点击时导入，CLI/测试
    不为启动背依赖）。
    """
    if key is not None:
        cfg = config.CONFIGS[key]
        geom = cfg["geometry"]
        src_txt = f"配置条目「{key}」"
    else:
        state = getattr(window, "calib_state", None) or {}
        from_calib = state.get("current_geom") is not None
        if from_calib:
            geom = state["current_geom"]
            src_txt = "校准页「当前配置」"
        else:
            cfg = window.config   # 当前选中条目（label / geometry / beam_center）
            geom = cfg["geometry"]
            src_txt = f"配置条目「{window.config_name}」"
    start = dialog_style.last_dir("geometry_poni", paths.OUTPUTS_DIR)
    default = str(start / f"{key or window.config_name}.poni")
    path_str, _ = QFileDialog.getSaveFileName(
        window, "保存几何参数（.poni）", default,
        "pyFAI 几何 (*.poni);;所有文件 (*)")
    if not path_str:
        return   # 用户取消
    dialog_style.remember_dir("geometry_poni", path_str)
    if not path_str.lower().endswith(".poni"):
        path_str += ".poni"
    try:
        from pyFAI.geometry import Geometry
        g = Geometry(
            dist=float(geom["dist_m"]),
            poni1=float(geom["poni1_m"]),
            poni2=float(geom["poni2_m"]),
            rot1=float(np.radians(geom["rot1_deg"])),
            rot2=float(np.radians(geom["rot2_deg"])),
            pixel1=float(geom["pixel_size_m"]),
            pixel2=float(geom["pixel_size_m"]),
            wavelength=float(geom["wavelength_m"]))
        Path(path_str).parent.mkdir(parents=True, exist_ok=True)
        g.save(path_str)
    except Exception as err:
        _log(window, f".poni 保存失败（{user_error_text(err)}）")
        return
    _log(window, f"已保存几何参数 → {path_str}"
                 f"（{src_txt}：距离 {geom['dist_m'] * 1e3:.2f} mm，"
                 f"中心点 poni1={geom['poni1_m']:.6g} m、"
                 f"poni2={geom['poni2_m']:.6g} m，"
                 f"像素 {geom['pixel_size_m'] * 1e6:.1f} µm，"
                 f"波长 {geom['wavelength_m'] * 1e10:.4f} Å，"
                 f"倾斜 rot1={geom['rot1_deg']:.4f}°、"
                 f"rot2={geom['rot2_deg']:.4f}°；.poni 不写标样信息）")


def _edit_entry(window: QMainWindow, key: str) -> bool:
    """编辑一条用户几何条目（管理几何页的 [编辑…]）。

    内置条目只读；用户条目改完按同一个 key 写回 config_user.json，
    并刷新灰字/管理页下拉。对话框字段与校准页 [编辑当前配置…] 同口径
    （像素/波长/距离/PONI/倾斜/束心）。
    """
    if key in config.BUILTIN_CONFIGS:
        _log(window, f"内置条目 {key} 只读，不能编辑")
        return False
    entry = config.USER_CONFIGS.get(key)
    if entry is None:
        _log(window, f"用户条目 {key} 不存在，无法编辑")
        return False
    g = entry["geometry"]
    px = float(g["pixel_size_m"])
    beam = entry.get("beam_center") or (0.0, 0.0)
    dlg = QDialog(window)
    dialog_style.prepare_dialog(dlg, title=f"编辑几何条目：{key}", modal=True)
    form = QFormLayout(dlg)
    specs = (
        ("像素尺寸 (µm)", "pixel_um", px * 1e6, 3),
        ("波长 (Å)", "wavelength_a", g["wavelength_m"] * 1e10, 4),
        ("距离 (mm)", "dist_mm", g["dist_m"] * 1e3, 4),
        ("PONI1 (px)", "poni1_px", g["poni1_m"] / px, 2),
        ("PONI2 (px)", "poni2_px", g["poni2_m"] / px, 2),
        ("rot1 (°)", "rot1_deg", g["rot1_deg"], 4),
        ("rot2 (°)", "rot2_deg", g["rot2_deg"], 4),
        ("束心行 (px)", "beam_row", beam[0], 2),
        ("束心列 (px)", "beam_col", beam[1], 2),
    )
    boxes = {}
    for text, name, value, dec in specs:
        box = QDoubleSpinBox()
        box.setRange(-1e5, 1e5)
        box.setDecimals(dec)
        box.setValue(float(value))
        form.addRow(text, box)
        boxes[name] = box
    dialog_style.footer(dlg, form, accept_text="确定", cancel_text="取消")
    if dlg.exec() != QDialog.Accepted:
        return False
    pixel = boxes["pixel_um"].value() * 1e-6
    new_entry = dict(entry)
    new_entry["geometry"] = {
        "pixel_size_m": pixel,
        "wavelength_m": boxes["wavelength_a"].value() * 1e-10,
        "dist_m": boxes["dist_mm"].value() * 1e-3,
        "poni1_m": boxes["poni1_px"].value() * pixel,
        "poni2_m": boxes["poni2_px"].value() * pixel,
        "rot1_deg": boxes["rot1_deg"].value(),
        "rot2_deg": boxes["rot2_deg"].value(),
    }
    new_entry["beam_center"] = (boxes["beam_row"].value(),
                                boxes["beam_col"].value())
    try:
        config.save_user_config(key, new_entry)
    except ValueError as err:
        QMessageBox.warning(window, "编辑几何条目", user_error_text(err))
        return False
    if key == getattr(window, "config_name", None):
        _reload_config_combo(window, key)
    else:
        manager = getattr(window, "_geom_manager", None)
        refresh = getattr(manager, "refresh_geometry_combo", None)
        if callable(refresh):
            refresh(key)
    _log(window, f"已更新几何条目 {config.entry_display(key, new_entry)}")
    return True


def _sync_del_config_btn(window: QMainWindow, key=None) -> None:
    """[删除] 按钮置灰同步 + 提示写明删哪一条（管理几何页的几何区）。

    删除的对象是**管理几何页几何下拉当前选中的那条**（用户条目；
    内置条目是 config.py 人工登记的注册表，不可删）。key 不给时用
    当前几何 window.config_name。
    """
    btn = getattr(window, "del_config_btn", None)
    if btn is None:
        return
    if key is None:
        key = getattr(window, "config_name", None)
    deletable = bool(key) and key not in config.BUILTIN_CONFIGS
    btn.setEnabled(deletable)
    btn.setToolTip(f"删除几何条目「{key}」（用户条目；内置条目不可删）"
                   if deletable else
                   f"「{key}」是内置条目（人工登记），不可删")


def _delete_config(window: QMainWindow, key=None) -> None:
    """[删除]：把选中的用户配置条目从注册表与磁盘移除。

    只删用户条目（.poni 导入 / [保存为配置] 产生）——内置条目是
    config.py 人工登记的注册表，按钮置灰 + 处理函数双保险拒绝。
    key 不给时删当前几何。删除前弹确认框；删后切回默认条目。
    """
    if key is None:
        key = getattr(window, "config_name", None)
    if key in config.BUILTIN_CONFIGS:
        _log(window, f"内置条目 {key} 不可删除（人工登记的注册表）")
        return
    entry = config.USER_CONFIGS.get(key)
    if entry is None:
        _log(window, f"用户条目 {key} 不存在，无需删除")
        return
    answer = QMessageBox.question(
        window, "删除配置",
        f"删除用户配置条目 {config.entry_display(key, entry)}？\n"
        "删除后不可恢复（内置条目不受影响）。",
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    if answer != QMessageBox.Yes:
        return
    try:
        removed = config.remove_user_config(key)
    except ValueError as err:
        _log(window, f"删除失败（{err}）")
        return
    if not removed:
        _log(window, f"用户条目 {key} 不存在，无需删除")
        return
    active = key == getattr(window, "config_name", None)
    if active:
        _reload_config_combo(window, config.DEFAULT_CONFIG)
    else:
        manager = getattr(window, "_geom_manager", None)
        refresh = getattr(manager, "refresh_geometry_combo", None)
        if callable(refresh):
            refresh()
        # 删非当前条目：外层坞顶「几何」下拉也要把这一项拿掉（选中保持当前）
        dock_sync = getattr(window, "_geom_row_sync", None)
        if callable(dock_sync):
            dock_sync()
    _sync_del_config_btn(window, key=window.config_name)
    _log(window, f"已删除配置条目 {config.entry_display(key, entry)}"
                 + (f"，已切回默认条目 {config.DEFAULT_CONFIG}" if active else ""))


def _suggest_config_key(current_key: str) -> str:
    """从当前配置 key 递推新条目建议名：lmfp1_lab6 → lmfp2_lab6。

    懒前缀匹配**第一个**数字段 +1（新批次编号顺延，命名约定见
    config.py；后缀里再出现数字不受影响，如 "_lab6" 的 6 不动）；
    对不上该模式就退回通用提示名。
    """
    m = re.match(r"^(.*?)(\d+)(.*)$", current_key)
    if m:
        return f"{m.group(1)}{int(m.group(2)) + 1}{m.group(3)}"
    return "lab6_calib"


def _sanitize_config_key(name: str) -> str:
    """条目名称 → 命令行可用的标识（key）：非字母数字换下划线、去首尾
    下划线，数字开头补 cfg_ 前缀；全空退回 cfg。

    用户 2026-10-07：保存表单只剩**一个**「条目名称」框——名字本身是
    备注，key 由它自动洗出来（如 "LMFP 第 2 批" → "LMFP_2"，命令行
    --config 取用它）。旧条目 key/备注 分开存的照旧读、照旧用。
    """
    key = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_")
    if not key:
        return "cfg"
    if key[0].isdigit():
        return f"cfg_{key}"
    return key


def _confirm_overwrite(window: QMainWindow, key: str) -> bool:
    """用户条目重名确认：覆盖返回 True（用户自己拍板，点击即复核）。"""
    return QMessageBox.question(
        window, "覆盖已有配置",
        f"配置 {config.entry_display(key, config.USER_CONFIGS.get(key) or {})} "
        f"已存在。是否用本次校准结果覆盖？"
    ) == QMessageBox.Yes


def _save_calib_config(window: QMainWindow) -> None:
    """[存为配置]：把**当前配置**的几何 → 命名用户条目（本地落盘）。

    **一个「条目名称」框**（用户 2026-10-07："一个框，预填文件名的不含
    -后的长数字部分"）：名字本身是备注；命令行用的标识（key）由它洗出来
    （_sanitize_config_key）→ 与内置条目撞名拒绝、与已存用户条目撞名弹
    确认覆盖 → config.save_user_config 落盘 → 下拉框重建并自动选中新
    条目（_apply_config 把几何填进参数坞，保存即生效）。

    血缘一并写入：method = 这份几何是哪个动作产出的（raw/auto/manual/
    refined/custom）、derived_from = 这一批的起点借自哪条、created =
    保存时间。

    像素尺寸没核对时**只提醒、不拦**（用户 2026-10-05："改为提醒的样式，
    不要求用户必须选择了"）：条目会被别的批次、CLI 脚本原样拿去用，所以
    提醒里要说明"这条几何的距离可能存疑"，但保存照常进行。
    """
    from xrd_toolkit.gui.calib import (          # 破循环：见模块说明
        _warn_pixel_unchecked)
    state = _calib_state(window)
    if state.get("current_geom") is None:
        _log(window, "还没有可保存的几何（先选一条配置或用 [编辑…] 填）")
        return
    _warn_pixel_unchecked(window, doing="保存")
    label = window.calib_name_edit.text().strip()
    if not label:
        _log(window, "请先填写条目名称（预填值来自标样文件名，可直接改）")
        return
    key = _sanitize_config_key(label)
    if key in config.BUILTIN_CONFIGS:
        _log(window, f"「{label}」的标识 {key} 与内置条目重名（内置条目"
                     "人工登记，不可覆盖），换个名字")
        return
    if key in config.USER_CONFIGS and not _confirm_overwrite(window, key):
        return
    state = _calib_state(window)
    g = state["current_geom"]
    pixel = g["pixel_size_m"]
    name = state["slots"]["current"]
    item = _result_by_name(state, name) if name else None
    entry = {
        "label": label,
        "geometry": {
            "pixel_size_m": pixel,
            "wavelength_m": g["wavelength_m"],
            "dist_m": g["dist_m"],
            "poni1_m": g["poni1_m"],
            "poni2_m": g["poni2_m"],
            "rot1_deg": g["rot1_deg"],
            "rot2_deg": g["rot2_deg"],
        },
        "beam_center": tuple(
            g.get("beam_center_rc") or window.config["beam_center"]),
        # 标样是溯源字段：几何本身与标样无关，但重新校准/算指标时
        # 要知道该拿哪套理论环。旧条目没有这个键，消费方按 LaB6 兜底。
        # 当前配置来自某条结果时，以那条结果实际用的标样/环数为准
        # （用户可能在跑完之后又动过环数控件）。
        "calibrant": ((item["result"].get("calibrant") if item else None)
                      or state.get("calibrant") or "LaB6"),
        "calibrant_n_rings": int(
            (item["result"].get("n_rings") if item else None)
            or state.get("n_rings") or 16),
        # 血缘：哪个动作产出的（raw/auto/manual/refined/custom）、
        # 这一批的起点借自哪条、何时保存
        "method": item["kind"] if item else
                  ("custom" if state.get("custom") else "raw"),
        "created": datetime.now().isoformat(timespec="seconds"),
    }
    if item is not None and item["result"].get("residual_deg") is not None:
        entry["residual_deg"] = item["result"]["residual_deg"]
    if state.get("base_key") in config.CONFIGS:
        entry["derived_from"] = state["base_key"]
    try:
        is_new = config.save_user_config(key, entry)
    except ValueError as err:
        _log(window, f"保存失败：{err}")
        return
    _reload_config_combo(window, key)
    if is_new:
        _log(window, f"已保存新配置条目 {config.entry_display(key, entry)} "
                     f"并自动选中；重启后仍在，命令行脚本可用 "
                     f"--config {key} 取用")
    else:
        _log(window, f"已覆盖配置条目 {config.entry_display(key, entry)} "
                     f"并自动选中")
