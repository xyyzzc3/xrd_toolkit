"""项目配置（内部仍叫 preset）的 GUI 操作（v0.2.1 B1，2026-11-10）。

2026-12-21 起界面叫「项目配置」，入口收进参数面板「几何」行右侧的
「项目配置」菜单（点开列项目配置 + 保存/管理；不再占独立一行）；
2026-11-17 起管理页的**八项都能手动选**
（几何 / 第二相 / 相库 / 原位帧目录 / 原位掩膜 / 掩膜工程 / 两态样品
元素 / 处理设置），点 [保存项目配置] 一次写入；管理页那份几何下拉管
"写进哪个项目配置"，与外层几何行（立即换当前会话几何）分工不同。


分工：
  * `presets.py` 管数据（内置/用户预设、读写 `presets_user.json`）；
  * 本模块管界面：参数面板的项目配置菜单、保存/管理弹窗，以及把项目
    配置应用到当前窗口（几何 + 物相/精修相库 + 原位目录/掩膜）。

应用规则：
  * 切项目配置会先检查物相/精修/原位三个工作台有没有后台任务在跑——
    有就拒绝切换，避免"报告写到一半输入被换掉"。
  * 几何配置不存在（例如用户删了那条 config）时，`presets.resolve_preset`
    已经退回默认；这里只按退回后的值应用。
  * 项目配置只改默认输入，不重跑任何计算；已有结果留着，物相旧候选
    会被清掉（相库/第二相变了，旧候选不再对应）。
  * 项目配置内嵌的处理设置只显示在「处理」页，点 [套用当前项目配置]
    才生效；掩膜工程只在掩膜工作台按图兜底，不生成掩膜 2D；原位掩膜
    接受 `.mask.npz` 掩膜工程与 `.npy/.edf` 通用掩膜（名字或完整路径）。
  * 当前几何偏离项目配置时，菜单顶部显示「（当前设置）」（只提示、
    不可应用）；校准/导入新几何后用日志提示怎么把它接回项目配置。
"""
import re
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFrame, QGroupBox, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget)

from xrd_toolkit import paths
from xrd_toolkit.config import CONFIGS, entry_display
from xrd_toolkit.gui.config_ops import (
    _delete_config, _edit_entry, _import_poni, _save_poni,
    _sync_del_config_btn)
from xrd_toolkit.gui.panel_state import _log, set_geometry
from xrd_toolkit.gui.periodic_table import PeriodicTableDialog, sort_elements
from xrd_toolkit.gui.tasks import user_error_text
from xrd_toolkit.gui import dialog_style, theme, ui_state
from xrd_toolkit.gui.theme import set_role
from xrd_toolkit.presets import (
    DEFAULT_ACTIVE_PRESET, DEFAULT_PRESET_NAME, LAB_PRESET_NAME,
    SCENE_LAB_1D, SCENE_ORDER, SCENES, blank_preset, get_preset, is_builtin,
    mask_ref, preset_names, preset_phase_library, remove_user_preset,
    resolve_mask_ref, save_user_preset, scene_of, set_active_preset)
from xrd_toolkit.services import process, recipes
from xrd_toolkit.services.mask import RECIPE_SUFFIX, is_recipe


# 项目配置菜单里的状态项：当前几何已经偏离项目配置时显示，只作提示，
# 不可"应用"。
CURRENT_PRESET_TEXT = "（当前设置）"
# 没有任何项目配置被选中/上次使用的项目配置被删掉时的占位项。
NO_PRESET_TEXT = "（未选择项目配置）"


def preset_geometry_matches(window) -> bool:
    """当前几何是否还是预设里的那一条（用于"预设已偏离"提示）。

    启动早期（参数坞刚建、config_name 还没写入）按一致处理，避免闪一个
    假提示；预设或当前几何为空也按一致处理。
    """
    preset = getattr(window, "preset", None) or {}
    geometry = str(preset.get("geometry") or "")
    current = str(getattr(window, "config_name", "") or "")
    if not geometry or not current:
        return True
    return current == geometry


def _busy_workbenches(window) -> list:
    """正在跑后台任务的物相/精修/序列批处理工作台（中文名）。"""
    out = []
    for attr, label in (("phase_editor", "物相"),
                        ("refine_editor", "精修"),
                        ("insitu_editor", "序列批处理")):
        editor = getattr(window, attr, None)
        if editor is not None and getattr(editor, "_task", None) is not None:
            out.append(label)
    return out


def _portable_dir(path) -> str:
    """家目录下的路径写成 ~/…（预设文件可搬）；其它保持绝对路径。"""
    path = Path(path).expanduser()
    try:
        rel = path.relative_to(Path.home())
    except ValueError:
        return str(path)
    return "~" if str(rel) == "." else "~/" + str(rel)


def _split_elements(text) -> list:
    """手输的元素串 → 符号列表（逗号/空格/分号都认）。"""
    return [s for s in re.split(r"[,\s;]+", str(text or "").strip()) if s]


def _processing_snapshot(settings) -> dict:
    """当前处理设置 → 预设内嵌设置快照；三项全关 / 空扫相减返回 None。"""
    if not isinstance(settings, dict):
        return None
    if not recipes.is_meaningful(settings):
        return None
    return recipes.normalize(settings)


def current_preset_values(window, base_name=None) -> dict:
    """把当前窗口**实际设置过**的输入读成预设 dict（七项）。

    默认（base_name=None）是"诚实快照"：没打开过的物相/精修/原位工作台、
    没有独立控件的第二相、没有编辑对象时的处理设置、没载入图像的掩膜
    文件一律留空，不借用任何预设或内置默认值——「（当前设置）」显示与
    `[保存…]` 都按这个口径。

    base_name 给定时（`[用当前设置更新]` 的目标预设），没打开的字段用
    目标预设补齐：更新是合并，不是清空。
    """
    base = get_preset(base_name) if base_name else {}
    phase_lib = None
    editor = (getattr(window, "phase_editor", None)
              or getattr(window, "refine_editor", None))
    if editor is not None and getattr(editor, "lib_dir", None) is not None:
        phase_lib = Path(editor.lib_dir)
    elif base:
        phase_lib = preset_phase_library(base)
    # 样品元素：物相工作台开着就如实读两个输入框（一定有 / 可能有）；
    # 没开 = 未设置（更新预设时保留目标预设原来的值，不在用户没看的时候
    # 把它清掉）。
    editor = getattr(window, "phase_editor", None)
    required_box = getattr(editor, "elements_edit", None)
    possible_box = getattr(editor, "elements_possible_edit", None)
    if required_box is not None:
        elements_required = required_box.text().strip()
        elements_possible = (possible_box.text().strip()
                             if possible_box is not None else "")
    else:
        base_required = base.get("sample_elements_required")
        base_possible = base.get("sample_elements_possible")
        if base_required is None and base_possible is None:
            elements_required = str(base.get("sample_elements") or "")
            elements_possible = ""
        else:
            elements_required = str(base_required or "")
            elements_possible = str(base_possible or "")
    active = getattr(window, "preset", None) or {}
    values = {
        "scene": scene_of(active if active else base),
        "geometry": (str(getattr(window, "config_name", "") or "")
                     or str(base.get("geometry") or "")),
        "second_phase_cif": str(base.get("second_phase_cif") or ""),
        "insitu_dir": str(base.get("insitu_dir") or ""),
        "insitu_mask_name": str(base.get("insitu_mask_name") or ""),
        "phase_library": (
            "" if phase_lib is None
            or phase_lib == paths.phase_library_dir()
            else _portable_dir(phase_lib)),
        "processing": base.get("processing"),
        "refine_recipe": base.get("refine_recipe"),
        "mask_recipe": str(base.get("mask_recipe") or ""),
        "sample_elements_required": elements_required,
        "sample_elements_possible": elements_possible,
    }
    insitu = getattr(window, "insitu_editor", None)
    if insitu is not None:
        values["insitu_dir"] = (
            _portable_dir(insitu.data_dir)
            if getattr(insitu, "_data_dir_set", True) and insitu.data_dir
            else "")
        values["insitu_mask_name"] = (mask_ref(insitu.mask_path)
                                      if insitu.mask_path else "")

    # 处理设置：只在真的有编辑对象（1D 面板）时读当前设置；
    # 没打开 1D / 拿不到文件 → 保留 base（更新）或未设置（保存）。
    docks = getattr(window, "plot_docks", None) or {}
    dock = docks.get(getattr(window, "focus_panel", None))
    panel_file = getattr(dock, "panel_file", None)
    if dock is not None and panel_file is not None:
        from xrd_toolkit.gui.state.processing import _proc_settings
        try:
            values["processing"] = _processing_snapshot(
                _proc_settings(window, dock, panel_file))
        except (TypeError, ValueError, KeyError):
            pass

    # 掩膜工程：Mask 工作台已载入图像时，才认它当前那份 .mask.npz。
    mask_editor = getattr(window, "mask_editor", None)
    if (mask_editor is not None
            and getattr(mask_editor, "image", None) is not None):
        mask_path = getattr(mask_editor, "mask_path", None)
        values["mask_recipe"] = (
            _portable_dir(mask_path)
            if mask_path is not None and is_recipe(mask_path) else "")
    return values


def _defer_menu_action(window, callback) -> None:
    """菜单动作延后到下一轮事件：应用/弹窗会重建菜单，不能在正在
    发射 triggered 的 QAction 回调里清空菜单。"""
    def run():
        try:
            callback(window)
        except RuntimeError:
            pass
    QTimer.singleShot(0, run)


def _on_preset_menu_choice(window, name) -> None:
    """菜单选中一个项目配置：应用失败就保持真实的"已偏离"状态。"""
    if not name:
        return
    # 同一个项目配置：只有在几何没偏离时才当作"没换"；偏离了要允许点回来
    if (name == getattr(window, "preset_name", None)
            and preset_geometry_matches(window)):
        refresh_preset_combo(window)
        return
    if not apply_preset(window, name):
        # 应用失败（工作台忙等）时不能退回选中项目配置名——实际几何并没有
        # 变回去，菜单要继续如实显示「（当前设置）」
        refresh_preset_combo(window)


def refresh_preset_combo(window, select=None) -> None:
    """重建「项目配置」菜单（内置在前、用户配置排序），并选中 select。

    当前几何已经偏离项目配置时，在顶部放一个不可点的「（当前设置）」
    状态项——让配置名不再假装等于实际输入；点回真实项目配置名即重新
    应用（顺带修掉"重选同名项没反应"）。
    `select` 给定时（应用/保存之后）总是记真实项目配置，不插状态项。
    """
    button = getattr(window, "preset_menu_btn", None)
    menu = getattr(window, "preset_menu", None)
    if button is None or menu is None:
        return
    select = str(select) if select else ""
    current = select or str(getattr(window, "preset_name", "") or "")
    dirty = not select and bool(current) and not preset_geometry_matches(window)
    menu.clear()
    actions = {}
    if dirty:
        preset = getattr(window, "preset", None) or {}
        state = menu.addAction(CURRENT_PRESET_TEXT)
        state.setEnabled(False)
        state.setToolTip(
            f"当前几何 {getattr(window, 'config_name', '')} 不在项目配置"
            f"「{getattr(window, 'preset_name', '')}」里"
            f"（项目配置是 {preset.get('geometry', '')}）；"
            "选中一个项目配置可切回")
    elif not current:
        state = menu.addAction(NO_PRESET_TEXT)
        state.setEnabled(False)
        state.setToolTip(
            "没有选中项目配置：所有字段保持未设置；从下面选一份，"
            "或点 [保存当前为项目配置…] 把当前设置存成新项目配置")
    for name in preset_names():
        action = menu.addAction(name)
        action.setCheckable(True)
        action.setChecked(bool(name == current and not dirty))
        if is_builtin(name):
            scene = scene_of(get_preset(name))
            tip = (f"内置项目配置 · {SCENES[scene]['label']}（不可删除；"
                   f"默认项目配置：{LAB_PRESET_NAME}）")
        else:
            tip = "用户项目配置"
        action.setToolTip(tip)
        action.triggered.connect(
            lambda _checked=False, n=name: _defer_menu_action(
                window, lambda w, _n=n: _on_preset_menu_choice(w, _n)))
        actions[name] = action
    menu.addSeparator()
    save_action = menu.addAction("保存当前为项目配置…")
    save_action.setToolTip(
        "把当前几何 / 相库 / 样品元素 / 帧序列目录 / 掩膜 / 处理设置 / "
        "掩膜工程存成一份项目配置")
    save_action.triggered.connect(
        lambda _checked=False: _defer_menu_action(window, save_preset_dialog))
    manage_action = menu.addAction("管理项目配置…")
    manage_action.setToolTip("查看、编辑、应用或删除项目配置")
    manage_action.triggered.connect(
        lambda _checked=False: _defer_menu_action(
            window, open_preset_manager))
    window.preset_actions = actions
    window.preset_menu_save_action = save_action
    window.preset_menu_manage_action = manage_action
    current_label = (CURRENT_PRESET_TEXT if dirty
                     else (current or NO_PRESET_TEXT))
    button.setText("项目配置 ▾")
    button.setToolTip(
        f"项目配置：{current_label}\n"
        "项目配置 = 场景 + 几何 + 相库 + 样品元素 + 处理设置 + 某段帧目录与"
        "掩膜 + 掩膜工程的一组快照；切换会一起换这些设置。\n"
        "点开可切换、保存当前设置或管理。")


def apply_preset(window, name, *, persist=True) -> bool:
    """应用一份项目配置到当前窗口；成功 True。

    失败只做提示、不改状态：有工作台任务在跑，或项目配置里的几何配置
    不存在。
    """
    preset = get_preset(name)
    busy = _busy_workbenches(window)
    if busy:
        QMessageBox.information(
            window, "项目配置",
            "、".join(busy) + " 工作台还有任务在跑。\n"
            "等它结束（或先停止）再切换项目配置。")
        return False
    if preset["geometry"] and preset["geometry"] not in CONFIGS:
        QMessageBox.warning(
            window, "项目配置",
            f"项目配置「{preset['name']}」里的几何配置 "
            f"{preset['geometry']!r} 不在当前注册表里。")
        return False

    window.preset_name = preset["name"]
    window.preset = preset
    window.scene = scene_of(preset)
    if preset["geometry"]:
        set_geometry(window, preset["geometry"])
        geometry_text = preset["geometry"]
    else:
        # 空就是空：项目配置没指定几何时保持当前几何，不借用默认条目
        geometry_text = f"保持当前 {getattr(window, 'config_name', '') or '—'}"
    for attr, method in (("phase_editor", "apply_preset"),
                         ("refine_editor", "apply_preset"),
                         ("insitu_editor", "apply_preset"),
                         ("mask_editor", "apply_preset")):
        editor = getattr(window, attr, None)
        if editor is not None and hasattr(editor, method):
            getattr(editor, method)(preset)
    # 场景默认值（实验室 1D vs 同步辐射）随项目配置切换
    try:
        from xrd_toolkit.gui import ui_defaults
        ui_defaults.apply_scene_defaults(window, scene_of(preset))
    except Exception as err:                       # noqa: BLE001
        _log(window, f"场景默认值应用失败：{user_error_text(err)}")
    if persist:
        try:
            set_active_preset(preset["name"])
        except (OSError, ValueError) as err:
            _log(window, f"项目配置状态写入失败：{user_error_text(err)}")
    refresh_preset_combo(window, preset["name"])
    refresh_proc = getattr(window, "_preset_proc_rows_sync", None)
    if callable(refresh_proc):
        refresh_proc()
    for warning in preset.get("warnings") or []:
        _log(window, f"项目配置提示：{warning}")
    extras = []
    if preset.get("processing"):
        extras.append("处理设置：" + process.chain_label(preset["processing"])
                      + "（点 [套用当前项目配置] 才生效）")
    raw_mask = str(preset.get("mask_recipe") or "").strip()
    if raw_mask:
        mask_path = resolve_mask_ref(raw_mask)
        extras.append("掩膜工程：" + mask_path.name
                      + ("" if mask_path.is_file() else "（未找到）"))
    tail = f"；{'；'.join(extras)}" if extras else ""
    _log(window, f"已应用项目配置：{preset['name']}"
                 f"（几何 {geometry_text}{tail}）")
    return True


def hint_geometry_outside_preset(window) -> bool:
    """校准/导入几何后提示：这条几何是否已经属于当前项目配置。

    只写日志、不弹窗（校准保存本来就有自己的确认流程）。返回是否偏离，
    便于调用方/测试判断。
    """
    if preset_geometry_matches(window):
        return False
    name = str(getattr(window, "preset_name", DEFAULT_PRESET_NAME))
    preset = getattr(window, "preset", None) or {}
    geometry = str(preset.get("geometry") or "")
    key = str(getattr(window, "config_name", "") or "")
    if is_builtin(name):
        tail = ("内置项目配置不可改；要让下次启动自动接上，点「项目配置」"
                "菜单的 [保存当前为项目配置…] 另存为用户项目配置")
    else:
        tail = ("可在「项目配置」菜单的 [管理项目配置…] 里选中它点"
                " [用当前设置更新]，或另存新项目配置")
    _log(window, f"提示：几何配置 {key} 不在当前项目配置「{name}」里"
                 f"（项目配置是 {geometry}）。{tail}。")
    return True


def save_current_preset(window, name, values=None) -> bool:
    """把当前设置存成用户项目配置并应用；返回是否保存成功。

    values 给定时用它（保存对话框里改过第二相），否则现场读窗口。
    """
    name = str(name).strip()
    if not name:
        return False
    try:
        is_new = save_user_preset(
            name, values if values is not None
            else current_preset_values(window))
    except (OSError, ValueError) as err:
        QMessageBox.warning(window, "保存项目配置失败",
                            user_error_text(err))
        return False
    _log(window, f"项目配置已{'新建' if is_new else '更新'}：{name}")
    # apply_preset 成功时会刷新菜单；失败（工作台忙）时保持"已偏离"
    # 的真实状态，不把菜单伪造成选中的项目配置名
    if not apply_preset(window, name):
        refresh_preset_combo(window)
    return True


def save_preset_dialog(window) -> None:
    """[保存当前为项目配置…]：问名字 → 保存当前设置 → 应用。"""
    default = f"{getattr(window, 'preset_name', '')} 副本"
    name, ok = QInputDialog.getText(
        window, "保存为项目配置", "项目配置名称：", text=default)
    if not ok:
        return
    name = name.strip()
    if not name:
        return
    if is_builtin(name):
        QMessageBox.warning(
            window, "保存项目配置失败",
            f"「{name}」是内置项目配置，不能覆盖；请更换名称。")
        return
    if name in preset_names():
        answer = QMessageBox.question(
            window, "项目配置",
            f"用户项目配置「{name}」已存在，是否覆盖？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return

    values = current_preset_values(window)
    library = (Path(values["phase_library"]).expanduser()
               if values["phase_library"] else paths.phase_library_dir())
    try:
        cifs = sorted(p.name for p in library.glob("*.cif"))
    except OSError:
        cifs = []
    current = values.get("second_phase_cif", "")
    items = ["（无）"] + cifs
    if current and current not in items:
        items.append(current)
    current_index = items.index(current) if current in items else 0
    second, ok = QInputDialog.getItem(
        window, "第二相", "第二相 CIF（不参与主相候选）：",
        items, current_index, False)
    if not ok:
        return
    values["second_phase_cif"] = "" if second == "（无）" else second
    save_current_preset(window, name, values=values)


def _fields_text(values, *, empty_library=None) -> str:
    """八项输入的摘要文本（预设与「当前设置」共用）。

    empty_library：相库字段为空时显示什么。预设里空＝内置精选相库
    （显示实际路径）；「当前设置」里空＝这次没设置过（显示「（未设置）」）。
    """
    geometry = str(values.get("geometry") or "")
    geom = (entry_display(geometry, CONFIGS.get(geometry, {}))
            if geometry else "（未设置）")
    library = values.get("phase_library") or (
        empty_library if empty_library is not None
        else str(paths.phase_library_dir()))
    processing = values.get("processing")
    proc_text = (process.chain_label(processing)
                 if isinstance(processing, dict) else "（未设置）")
    raw_mask = str(values.get("mask_recipe") or "").strip()
    if raw_mask:
        mask_path = resolve_mask_ref(raw_mask)
        mask_text = str(mask_path) + (
            "" if mask_path.is_file() else "（未找到）")
    else:
        mask_text = "（未设置）"
    required = values.get("sample_elements_required")
    possible = values.get("sample_elements_possible")
    if required is None and possible is None:        # 旧预设只有单表
        required = values.get("sample_elements")
        possible = ""
    elements_text = (f"一定有 {required or '—'}；"
                     f"可能有 {possible or '—'}")
    if not required and not possible:
        elements_text = "（不筛）"
    return (
        f"几何配置：{geom}\n"
        f"第二相 CIF：{values.get('second_phase_cif') or '（无）'}\n"
        f"帧序列目录：{values.get('insitu_dir') or '（未设置）'}\n"
        f"批处理掩膜：{values.get('insitu_mask_name') or '（不遮）'}\n"
        f"相库目录：{library}\n"
        f"样品元素：{elements_text}\n"
        f"处理设置：{proc_text}\n"
        f"掩膜工程：{mask_text}")


def _summary_text(preset) -> str:
    return _fields_text(preset)


class PresetManagerDialog(QDialog):
    """[管理项目配置…]：查看 / 手动选八项 / 应用 / 删除项目配置；内置只读。"""

    def __init__(self, window):
        super().__init__(window)
        dialog_style.prepare_dialog(self, title="管理项目配置", modal=True)
        self.setMinimumSize(820, 680)
        self.window = window
        window._preset_manager = self      # _reload_config_combo 的刷新入口
        self._processing = None
        self._loading = False

        root = QVBoxLayout(self)
        hint = QLabel(
            "项目配置 = 场景 + 八项输入的一组快照：场景（实验室普通 XRD / "
            "同步辐射 2D）、几何、第二相 CIF、相库目录、"
            "样品元素（一定有 / 可能有）、处理设置、帧序列目录、批处理掩膜、"
            "掩膜工程。切换项目配置将一并切换这些设置，无需逐项修改。\n"
            "各项均可在下方手动选择：完成选择后点击 [保存项目配置] 写入该用户"
            "项目配置（若为当前项目配置则立即生效）。内置项目配置只读——"
            "请先用 [保存当前…] 另存一份后再修改。")
        hint.setWordWrap(True)
        theme.hint(hint)
        root.addWidget(hint)

        body = QHBoxLayout()
        self.list = QListWidget()
        self.list.setMinimumWidth(150)
        self.list.currentRowChanged.connect(self._on_selected)
        body.addWidget(self.list, 1)
        right = QVBoxLayout()
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        theme.hint(self.summary)
        right.addWidget(self.summary)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        hl = QVBoxLayout(host)
        hl.setContentsMargins(0, 0, 4, 0)
        hl.setSpacing(6)

        # ── 场景（2026-12-16：场景和方案合在一起）──────────
        scene_box = QGroupBox("场景")
        sl = QVBoxLayout(scene_box)
        scene_row = QHBoxLayout()
        scene_row.addWidget(QLabel("场景"))
        self.scene_combo = QComboBox()
        self.scene_combo.setObjectName("preset_scene_combo")
        for key in SCENE_ORDER:
            self.scene_combo.addItem(SCENES[key]["label"], key)
        self.scene_combo.currentIndexChanged.connect(self._on_scene_changed)
        scene_row.addWidget(self.scene_combo, 1)
        sl.addLayout(scene_row)
        scene_hint = QLabel(
            "场景决定默认几何、2θ 范围/点数、Kα2 双线与物相默认容差；"
            "切场景时几何若还是旧场景默认值会一起换到新场景默认条目。")
        scene_hint.setWordWrap(True)
        theme.hint(scene_hint)
        sl.addWidget(scene_hint)
        hl.addWidget(scene_box)

        # ── 几何 ────────────────────────────────────────────
        geom_box = QGroupBox("几何")
        gl = QVBoxLayout(geom_box)
        geom_row = QHBoxLayout()
        geom_row.addWidget(QLabel("条目"))
        self.geom_combo = QComboBox()
        self.geom_combo.setObjectName("preset_geom_combo")
        self.geom_combo.setSizePolicy(QSizePolicy.Ignored,
                                      QSizePolicy.Preferred)
        self.geom_combo.currentIndexChanged.connect(self._on_geom_changed)
        geom_row.addWidget(self.geom_combo, 1)
        gl.addLayout(geom_row)
        geom_btns = QHBoxLayout()
        self.geom_edit_btn = QPushButton("编辑…")
        self.geom_edit_btn.clicked.connect(self._edit_geometry)
        self.geom_load_btn = QPushButton("加载几何…")
        self.geom_load_btn.clicked.connect(self._load_geometry)
        self.geom_save_btn = QPushButton("保存几何…")
        theme.style_save_button(self.geom_save_btn)
        self.geom_save_btn.clicked.connect(self._save_geometry)
        self.geom_del_btn = QPushButton("删除")
        self.geom_del_btn.setObjectName("del_config_btn")
        self.geom_del_btn.clicked.connect(self._delete_geometry)
        window.del_config_btn = self.geom_del_btn   # _sync_del_config_btn 共用
        for btn in (self.geom_edit_btn, self.geom_load_btn,
                    self.geom_save_btn, self.geom_del_btn):
            geom_btns.addWidget(btn, 1)
        gl.addLayout(geom_btns)
        hl.addWidget(geom_box)

        # ── 目录与文件 ──────────────────────────────────────
        files_box = QGroupBox("目录与文件")
        fl = QVBoxLayout(files_box)

        def _path_row(label, edit, *buttons):
            row = QHBoxLayout()
            row.addWidget(QLabel(label))
            row.addWidget(edit, 1)
            for btn in buttons:
                row.addWidget(btn)
            fl.addLayout(row)

        self.lib_edit = QLineEdit()
        self.lib_edit.setObjectName("preset_lib_edit")
        self.lib_edit.setPlaceholderText("留空 = 内置参考 CIF 目录")
        self.lib_edit.setToolTip(
            "物相/精修工作台用的相库目录；留空 = 软件自带的参考 CIF 目录")
        self.lib_pick_btn = QPushButton("选目录…")
        self.lib_pick_btn.clicked.connect(self._pick_library)
        self.lib_reset_btn = QPushButton("默认")
        self.lib_reset_btn.setToolTip("清空 = 用内置参考 CIF 目录")
        self.lib_reset_btn.clicked.connect(self.lib_edit.clear)
        _path_row("相库目录", self.lib_edit,
                  self.lib_pick_btn, self.lib_reset_btn)

        self.second_combo = QComboBox()
        self.second_combo.setObjectName("preset_second_combo")
        self.second_combo.setEditable(True)
        self.second_combo.setSizePolicy(QSizePolicy.Ignored,
                                        QSizePolicy.Preferred)
        self.second_combo.setToolTip(
            "作为第二相、不参与主相候选的 CIF 文件名（如集流体 Al）；"
            "可手输，也可以从相库或 [浏览…] 选")
        self.second_browse_btn = QPushButton("浏览…")
        self.second_browse_btn.clicked.connect(self._pick_second_phase)
        _path_row("第二相 CIF", self.second_combo, self.second_browse_btn)
        self.lib_edit.editingFinished.connect(self._refresh_second_combo)

        self.insitu_dir_edit = QLineEdit()
        self.insitu_dir_edit.setPlaceholderText("（未设置）")
        self.insitu_dir_pick_btn = QPushButton("选目录…")
        self.insitu_dir_pick_btn.clicked.connect(self._pick_insitu_dir)
        self.insitu_dir_clear_btn = QPushButton("清空")
        self.insitu_dir_clear_btn.clicked.connect(self.insitu_dir_edit.clear)
        _path_row("帧序列目录", self.insitu_dir_edit,
                  self.insitu_dir_pick_btn, self.insitu_dir_clear_btn)

        self.insitu_mask_edit = QLineEdit()
        self.insitu_mask_edit.setPlaceholderText("（不遮）")
        self.insitu_mask_edit.setToolTip(
            "序列批处理用的掩膜文件：掩膜工程 .mask.npz 或通用掩膜 .npy/.edf；"
            "只写文件名时到 outputs/masks 下找")
        self.insitu_mask_pick_btn = QPushButton("选文件…")
        self.insitu_mask_pick_btn.clicked.connect(self._pick_insitu_mask)
        self.insitu_mask_clear_btn = QPushButton("清空")
        self.insitu_mask_clear_btn.clicked.connect(self.insitu_mask_edit.clear)
        _path_row("批处理掩膜", self.insitu_mask_edit,
                  self.insitu_mask_pick_btn, self.insitu_mask_clear_btn)

        self.mask_recipe_edit = QLineEdit()
        self.mask_recipe_edit.setPlaceholderText("（未设置）")
        self.mask_recipe_edit.setToolTip(
            "掩膜工作台在该图没有自己的掩膜工程时用的兜底文件（.mask.npz）")
        self.mask_recipe_pick_btn = QPushButton("选文件…")
        self.mask_recipe_pick_btn.clicked.connect(self._pick_mask_recipe)
        self.mask_recipe_clear_btn = QPushButton("清空")
        self.mask_recipe_clear_btn.clicked.connect(self.mask_recipe_edit.clear)
        _path_row("掩膜工程", self.mask_recipe_edit,
                  self.mask_recipe_pick_btn, self.mask_recipe_clear_btn)
        hl.addWidget(files_box)

        # ── 样品元素（一定有 / 可能有）──────────────────────
        elem_box = QGroupBox("样品元素")
        el = QVBoxLayout(elem_box)
        elem_row = QHBoxLayout()
        elem_row.addWidget(QLabel("一定有"))
        self.elements_required_edit = QLineEdit()
        self.elements_required_edit.setObjectName("preset_elements_required")
        self.elements_required_edit.setPlaceholderText("样品里确定的元素")
        elem_row.addWidget(self.elements_required_edit, 1)
        elem_row.addWidget(QLabel("可能有"))
        self.elements_possible_edit = QLineEdit()
        self.elements_possible_edit.setObjectName("preset_elements_possible")
        self.elements_possible_edit.setPlaceholderText("杂质/衬底里可能出现的元素")
        elem_row.addWidget(self.elements_possible_edit, 1)
        self.elements_periodic_btn = QPushButton("周期表…")
        self.elements_periodic_btn.clicked.connect(self._edit_elements)
        self.elements_clear_btn = QPushButton("清空")
        self.elements_clear_btn.clicked.connect(self._clear_elements)
        elem_row.addWidget(self.elements_periodic_btn)
        elem_row.addWidget(self.elements_clear_btn)
        el.addLayout(elem_row)
        hint_elem = QLabel("筛相资格取两组并集；「一定有」还用于结果标注。")
        theme.hint(hint_elem)
        el.addWidget(hint_elem)
        hl.addWidget(elem_box)

        # ── 处理设置 ────────────────────────────────────────
        proc_box = QGroupBox("处理设置")
        pl = QVBoxLayout(proc_box)
        self.proc_label = QLabel("（未设置）")
        self.proc_label.setWordWrap(True)
        theme.hint(self.proc_label)
        pl.addWidget(self.proc_label)
        proc_row = QHBoxLayout()
        self.proc_take_btn = QPushButton("用当前处理页设置")
        self.proc_take_btn.setToolTip(
            "读当前编辑对象（1D 面板）在「处理」页的背景/平滑/裁剪设置")
        self.proc_take_btn.clicked.connect(self._take_processing)
        self.proc_clear_btn = QPushButton("清除")
        self.proc_clear_btn.clicked.connect(self._clear_processing)
        proc_row.addWidget(self.proc_take_btn)
        proc_row.addWidget(self.proc_clear_btn)
        proc_row.addStretch(1)
        pl.addLayout(proc_row)
        hl.addWidget(proc_box)
        hl.addStretch(1)
        scroll.setWidget(host)
        right.addWidget(scroll, 1)
        body.addLayout(right, 3)
        root.addLayout(body, 1)

        self.save_scheme_btn = QPushButton("保存项目配置")
        theme.style_save_button(self.save_scheme_btn)
        self.save_scheme_btn.setToolTip(
            "把这里手动选的八项写进选中的用户项目配置；"
            "如果它正是当前项目配置，立即生效")
        self.save_scheme_btn.clicked.connect(self._save_scheme)
        self.update_btn = QPushButton("用当前设置更新")
        self.update_btn.setToolTip(
            "用当前窗口的几何 / 相库 / 帧序列目录 / 掩膜 / 处理设置 / "
            "掩膜工程覆盖选中的用户项目配置；"
            "没打开的工作台与第二相保留该项目配置原值")
        self.update_btn.clicked.connect(self._update)
        self.delete_btn = QPushButton("删除项目配置")
        set_role(self.delete_btn, "danger")
        self.delete_btn.clicked.connect(self._delete)
        self.reset_defaults_btn = QPushButton("恢复默认设置")
        self.reset_defaults_btn.setToolTip(
            "清空当前场景记住的默认参数（2θ/背景/平滑/寻峰/拟合等），"
            "恢复该场景出厂默认；项目配置、文件和已有结果不动")
        self.reset_defaults_btn.clicked.connect(self._reset_defaults)
        save_btn = QPushButton("保存当前…")
        theme.style_save_button(save_btn)
        save_btn.clicked.connect(self._save_current)
        self.apply_btn, _close_btn = dialog_style.footer(
            self, root, accept_text="应用", cancel_text="关闭",
            on_accept=self._apply, extra_buttons=(
                self.save_scheme_btn, self.update_btn, self.delete_btn,
                self.reset_defaults_btn, save_btn))

        self._refresh()
        ui_state.clamp_dialog_to_screen(self)

    def closeEvent(self, event):
        if getattr(self.window, "_preset_manager", None) is self:
            self.window._preset_manager = None
        super().closeEvent(event)

    def done(self, result):
        if getattr(self.window, "_preset_manager", None) is self:
            self.window._preset_manager = None
        super().done(result)

    def _refresh(self, select=None):
        current = (select
                   or getattr(self.window, "preset_name", "") or "")
        self.list.blockSignals(True)
        self.list.clear()
        for name in preset_names():
            item = QListWidgetItem(
                name + ("    （内置）" if is_builtin(name) else ""))
            item.setData(Qt.UserRole, name)
            self.list.addItem(item)
        self.list.blockSignals(False)
        row = 0
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == current:
                row = i
                break
        self.list.setCurrentRow(row)
        if self.list.count() == 0:
            self._on_selected(-1)

    def _selected_name(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def _on_selected(self, _row):
        name = self._selected_name()
        if not name:
            self.summary.setText("")
            self.apply_btn.setEnabled(False)
            self._set_editable(False)
            self.refresh_geometry_combo(None)
            return
        preset = get_preset(name)
        builtin = is_builtin(name)
        self.summary.setText(
            f"项目配置「{name}」" + ("（内置，只读）" if builtin else
                                    "（用户项目配置，可直接改）"))
        self.apply_btn.setEnabled(True)
        self._load_editors(preset)
        self._set_editable(not builtin)

    def _load_editors(self, preset) -> None:
        """把一份方案的八项填进编辑器（内置方案也会填，只是置灰）。"""
        self._loading = True
        try:
            scene = scene_of(preset)
            idx = self.scene_combo.findData(scene)
            if idx >= 0:
                self.scene_combo.setCurrentIndex(idx)
            self.refresh_geometry_combo(preset.get("geometry"))
            self.lib_edit.setText(str(preset.get("phase_library") or ""))
            second = str(preset.get("second_phase_cif") or "")
            self._refresh_second_combo(second)
            self.insitu_dir_edit.setText(str(preset.get("insitu_dir") or ""))
            self.insitu_mask_edit.setText(
                str(preset.get("insitu_mask_name") or ""))
            self.mask_recipe_edit.setText(
                str(preset.get("mask_recipe") or ""))
            required = preset.get("sample_elements_required")
            possible = preset.get("sample_elements_possible")
            if required is None and possible is None:      # 旧预设单表
                required = preset.get("sample_elements")
                possible = ""
            self.elements_required_edit.setText(str(required or ""))
            self.elements_possible_edit.setText(str(possible or ""))
            processing = preset.get("processing")
            self._processing = dict(processing) if isinstance(
                processing, dict) else None
            self._refine_recipe = preset.get("refine_recipe")
            self._refresh_proc_label()
        finally:
            self._loading = False

    def _collect_editors(self) -> dict:
        """编辑器里的八项 → 可写盘的值。"""
        second = self.second_combo.currentText().strip()
        if second == "（无）":
            second = ""
        return {
            "scene": self.scene_combo.currentData() or SCENE_LAB_1D,
            "geometry": self._geom_key() or "",
            "second_phase_cif": second,
            "phase_library": self.lib_edit.text().strip(),
            "insitu_dir": self.insitu_dir_edit.text().strip(),
            "insitu_mask_name": self.insitu_mask_edit.text().strip(),
            "mask_recipe": self.mask_recipe_edit.text().strip(),
            "processing": self._processing,
            "refine_recipe": getattr(self, "_refine_recipe", None),
            "sample_elements_required": " ".join(sort_elements(
                _split_elements(self.elements_required_edit.text()))),
            "sample_elements_possible": " ".join(sort_elements(
                _split_elements(self.elements_possible_edit.text()))),
        }

    def _set_editable(self, on: bool) -> None:
        # on 只表示“当前方案可写”；几何注册表级的操作（加载/编辑/保存
        # .poni）对内建方案也可用——它们改的是条目，不是方案本身。
        self.save_scheme_btn.setEnabled(on)
        self.update_btn.setEnabled(on)
        self.delete_btn.setEnabled(on)
        for widget in (
                self.scene_combo, self.geom_combo, self.lib_edit,
                self.lib_pick_btn,
                self.lib_reset_btn, self.second_combo,
                self.second_browse_btn, self.insitu_dir_edit,
                self.insitu_dir_pick_btn, self.insitu_dir_clear_btn,
                self.insitu_mask_edit, self.insitu_mask_pick_btn,
                self.insitu_mask_clear_btn, self.mask_recipe_edit,
                self.mask_recipe_pick_btn, self.mask_recipe_clear_btn,
                self.elements_required_edit, self.elements_possible_edit,
                self.elements_periodic_btn, self.elements_clear_btn,
                self.proc_take_btn, self.proc_clear_btn):
            widget.setEnabled(on)
        for btn in (self.geom_edit_btn, self.geom_load_btn,
                    self.geom_save_btn):
            btn.setEnabled(True)
        self._on_geom_changed()   # 删除按钮按选中条目是否内置决定

    # ── 八项编辑器的按钮 ────────────────────────────────────
    def _on_scene_changed(self, _index=0) -> None:
        """场景改了：几何若还停在旧场景默认条目，就顺手换到新场景默认。"""
        if self._loading:
            return
        key = self.scene_combo.currentData()
        if key not in SCENES:
            return
        current_geom = self._geom_key()
        old_defaults = {SCENES[s]["geometry"] for s in SCENES}
        target = SCENES[key]["geometry"]
        if (current_geom in old_defaults
                and self.geom_combo.findData(target) >= 0):
            self._loading = True
            try:
                self.geom_combo.setCurrentIndex(
                    self.geom_combo.findData(target))
            finally:
                self._loading = False
            self._on_geom_changed()

    def _pick_library(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "选择相库目录",
            str(dialog_style.last_dir(
                "phase_library_dir",
                self.lib_edit.text() or paths.phase_library_dir())))
        if chosen:
            dialog_style.remember_dir("phase_library_dir", chosen)
            self.lib_edit.setText(chosen)
            self._refresh_second_combo(self.second_combo.currentText())

    def _refresh_second_combo(self, current=None) -> None:
        """第二相下拉：相库里的 CIF + 「（无）」+ 当前值（不丢手输）。"""
        combo = getattr(self, "second_combo", None)
        if combo is None:
            return
        if current is None:
            current = combo.currentText().strip()
        library = (Path(self.lib_edit.text()).expanduser()
                   if self.lib_edit.text().strip()
                   else preset_phase_library({"phase_library": ""}))
        try:
            cifs = sorted(p.name for p in library.glob("*.cif"))
        except OSError:
            cifs = []
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("（无）")
        for name in cifs:
            combo.addItem(name)
        text = (current or "").strip()
        if text and text != "（无）" and text not in cifs:
            combo.addItem(text)
        combo.setCurrentText(text or "（无）")
        combo.blockSignals(False)

    def _pick_second_phase(self) -> None:
        start = dialog_style.last_dir(
            "phase_cif",
            self.lib_edit.text().strip() or paths.phase_library_dir())
        name, _ = QFileDialog.getOpenFileName(
            self, "选择第二相 CIF", str(start),
            "CIF (*.cif);;所有文件 (*)")
        if name:
            dialog_style.remember_dir("phase_cif", name)
            self.second_combo.setCurrentText(Path(name).name)

    def _pick_insitu_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "选择帧序列目录",
            str(dialog_style.last_dir(
                "insitu_data",
                self.insitu_dir_edit.text() or Path.home())))
        if chosen:
            dialog_style.remember_dir("insitu_data", chosen)
            self.insitu_dir_edit.setText(_portable_dir(chosen))

    def _pick_insitu_mask(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择批处理掩膜",
            str(dialog_style.last_dir("insitu_mask",
                                      paths.default_outputs_dir() / "masks")),
            "掩膜 (*.mask.npz *.npy *.edf);;所有文件 (*)")
        if path:
            dialog_style.remember_dir("insitu_mask", path)
            self.insitu_mask_edit.setText(mask_ref(path))

    def _pick_mask_recipe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择掩膜工程",
            str(dialog_style.last_dir("mask_file",
                                      paths.default_outputs_dir() / "masks")),
            f"掩膜工程 (*{RECIPE_SUFFIX});;所有文件 (*)")
        if path:
            dialog_style.remember_dir("mask_file", path)
            self.mask_recipe_edit.setText(_portable_dir(path))

    def _edit_elements(self) -> None:
        dlg = PeriodicTableDialog(
            _split_elements(self.elements_required_edit.text()),
            _split_elements(self.elements_possible_edit.text()), self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.elements_required_edit.setText(
            " ".join(dlg.required_elements()))
        self.elements_possible_edit.setText(
            " ".join(dlg.possible_elements()))

    def _clear_elements(self) -> None:
        self.elements_required_edit.clear()
        self.elements_possible_edit.clear()

    def _take_processing(self) -> None:
        values = current_preset_values(self.window)
        processing = values.get("processing")
        if not isinstance(processing, dict):
            QMessageBox.information(
                self, "处理设置",
                "当前没有可读取的处理设置：先把一张 1D 图设为编辑对象，"
                "在「处理」页调好背景/平滑/裁剪，再回来点这里。")
            return
        self._processing = dict(processing)
        self._refresh_proc_label()

    def _clear_processing(self) -> None:
        self._processing = None
        self._refresh_proc_label()

    def _refresh_proc_label(self) -> None:
        if self._processing:
            self.proc_label.setText(process.chain_label(self._processing))
            theme.clear_style(self.proc_label)
        else:
            self.proc_label.setText("（未设置）")
            theme.hint(self.proc_label)

    def refresh_geometry_combo(self, select_key=None) -> None:
        """重建几何下拉（注册表变化 / 选中方案变化时用）。

        和主窗口的灰字读同一份 CONFIGS；选中项只是“方案里要写哪条”，
        保存方案前不改变当前会话几何。
        """
        combo = getattr(self, "geom_combo", None)
        if combo is None:
            return
        if select_key is None:
            select_key = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        if not select_key:
            combo.addItem("（未设置）", "")
        for name, entry in CONFIGS.items():
            combo.addItem(entry_display(name, entry), name)
            tip = entry["label"]
            if "residual_deg" in entry:
                tip += f"（残差 {entry['residual_deg']:.4f}°）"
            combo.setItemData(combo.count() - 1, tip, Qt.ToolTipRole)
        idx = combo.findData(select_key) if select_key else 0
        if idx < 0:
            idx = 0
        combo.setCurrentIndex(idx)
        combo.blockSignals(False)
        self._on_geom_changed()

    def _geom_key(self):
        item = self.geom_combo.currentData()
        return item

    def _on_geom_changed(self, *_a) -> None:
        key = self._geom_key()
        _sync_del_config_btn(self.window, key=key)
        self.geom_save_btn.setToolTip(f"把「{key}」的几何导出成 .poni")

    def _edit_geometry(self) -> None:
        key = self._geom_key()
        if key and _edit_entry(self.window, key):
            self.refresh_geometry_combo(key)

    def _load_geometry(self) -> None:
        _import_poni(self.window, apply_now=False)

    def _save_geometry(self) -> None:
        key = self._geom_key()
        if key:
            _save_poni(self.window, key=key)

    def _delete_geometry(self) -> None:
        key = self._geom_key()
        if key:
            _delete_config(self.window, key=key)
            self.refresh_geometry_combo()

    def _save_scheme(self) -> None:
        """把编辑器里手动选的八项写进选中的用户项目配置；当前项保存即生效。"""
        name = self._selected_name()
        if not name or is_builtin(name):
            return
        values = self._collect_editors()
        # 几何可以留「（未设置）」：应用时保持当前几何，不强行绑默认条目
        try:
            save_user_preset(name, values)
        except (OSError, ValueError) as err:
            QMessageBox.warning(self, "保存项目配置失败",
                                user_error_text(err))
            return
        geom_text = values["geometry"] or "未设置（保持当前）"
        _log(self.window, f"项目配置已更新：{name}（几何 {geom_text}）")
        if getattr(self.window, "preset_name", None) == name:
            apply_preset(self.window, name)
        self._refresh(select=name)

    def _update(self):
        """用当前窗口的七项输入覆盖选中的用户项目配置。

        第二相没有独立控件，保留原值；内置项目配置只读。若更新的正是
        当前项目配置，顺手重新应用一遍（相库/原位目录等跟着刷新）。
        """
        name = self._selected_name()
        if not name or is_builtin(name):
            return
        answer = QMessageBox.question(
            self, "更新项目配置",
            f"用当前窗口的几何 / 相库 / 帧序列目录 / 掩膜 / 处理设置 / "
            f"掩膜工程覆盖用户项目配置"
            f"「{name}」？\n未打开的工作台与第二相 CIF 保留原值。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        values = current_preset_values(self.window, base_name=name)
        try:
            save_user_preset(name, values)
        except (OSError, ValueError) as err:
            QMessageBox.warning(self, "更新项目配置失败",
                                user_error_text(err))
            return
        _log(self.window, f"项目配置已更新：{name}")
        if getattr(self.window, "preset_name", None) == name:
            apply_preset(self.window, name)
        self._refresh(select=name)

    def _apply(self):
        name = self._selected_name()
        if name:
            apply_preset(self.window, name)
            self._refresh()

    def _delete(self):
        name = self._selected_name()
        if not name or is_builtin(name):
            return
        answer = QMessageBox.question(
            self, "删除项目配置", f"删除用户项目配置「{name}」？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            remove_user_preset(name)
        except (OSError, ValueError) as err:
            QMessageBox.warning(self, "删除项目配置失败",
                                user_error_text(err))
            return
        _log(self.window, f"项目配置已删除：{name}")
        if getattr(self.window, "preset_name", None) == name:
            # 删的是当前项目配置：回到默认实验室内置项目配置，并且**真正
            # 应用**它的几何/场景默认（否则界面写着实验室项目配置、实际
            # 还停在被删项目配置的几何和 2θ 上）。
            fallback = get_preset(DEFAULT_ACTIVE_PRESET)
            if not apply_preset(self.window, fallback["name"]):
                # 工作台正忙等导致 apply_preset 拒绝时，至少把窗口状态
                # 切回默认项目配置，不留"配置名与输入不一致"的半状态
                self.window.preset_name = fallback["name"]
                self.window.preset = fallback
                self.window.scene = scene_of(fallback)
                if fallback.get("geometry"):
                    set_geometry(self.window, fallback["geometry"])
                try:
                    from xrd_toolkit.gui import ui_defaults
                    ui_defaults.apply_scene_defaults(
                        self.window, scene_of(fallback))
                except Exception:                      # noqa: BLE001
                    pass
                refresh_preset_combo(self.window)
        self._refresh()

    def _reset_defaults(self):
        answer = QMessageBox.question(
            self, "恢复默认设置",
            "是否清空当前场景记住的默认参数，并恢复该场景的出厂默认设置？\n"
            "（项目配置、已打开的文件和已有结果不受影响）",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        from xrd_toolkit.gui import ui_defaults
        ui_defaults.reset_scene_defaults(self.window)
        _log(self.window, "已恢复当前场景默认设置")

    def _save_current(self):
        save_preset_dialog(self.window)
        self._refresh()


def open_preset_manager(window) -> None:
    """[管理…] 入口。"""
    PresetManagerDialog(window).exec()
