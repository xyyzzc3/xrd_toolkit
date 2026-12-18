"""相库管理对话框（2026-12-02）：内置库 / 已安装扩展库 / 在线可下载库。

入口在物相与精修工作台的「相库」行。扩展库按材料方向分组，下载后装进
用户目录（`paths.OUTPUTS_DIR/phase_libraries`）；也支持离线 zip 导入。
"""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from xrd_toolkit.gui import theme
from xrd_toolkit import paths
from xrd_toolkit.gui.tasks import BackgroundTask, user_error_text
from xrd_toolkit.services import phase_libraries as libs


def open_external_source(url: str) -> None:
    """用系统浏览器打开外部晶体数据库入口（软件不代下载外部库数据）。"""
    QDesktopServices.openUrl(QUrl(str(url)))


class ExternalSourcesDialog(QDialog):
    """外部开放晶体库入口：只给链接与用法，不代下载外部库数据。
    官方扩展相库的来源与许可见各包内 SOURCES.md。"""

    USAGE = (
        "下载后怎么用：\n"
        "• 把 CIF 放进同一个文件夹，在物相页点 [选目录…] 指向它"
        "（只读文件夹第一层的 CIF，不要套子文件夹）；\n"
        "• 或者把文件夹打成 zip，在 [相库…] 里点 [从文件安装…]"
        "（zip 里没有 library.json 也能装，库名默认取 zip 文件名）。\n"
        "建议把文件名改成 化学式_来源编号.cif，例如 "
        "LiFePO4_COD-1010942.cif，候选表里才容易认。\n"
        "许可与引用：本对话框的外部数据库入口只提供链接，软件不代下载这些"
        "外部库数据，请以各库页面和具体条目的条款为准；官方扩展相库的数据"
        "来自 COD（CC0）等公开来源与本项目生成的原型，逐条来源与引用见包内 SOURCES.md；"
        "ICSD 等商业数据库请通过机构订阅获取。")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("外部晶体库")
        self.setMinimumWidth(620)
        root = QVBoxLayout(self)
        hint = QLabel(
            "需要官方扩展库之外的结构？下面这些开放晶体数据库可以按化学式"
            "或矿物名搜索并下载 CIF；点按钮会用系统浏览器打开网页。")
        hint.setWordWrap(True)
        hint.setFixedWidth(580)
        root.addWidget(hint)
        self.link_buttons = {}
        for source in libs.EXTERNAL_SOURCES:
            name = str(source["name"])
            url = str(source["url"])
            btn = QPushButton(name)
            btn.setToolTip(url)
            btn.clicked.connect(
                lambda _checked=False, target=url: open_external_source(target))
            root.addWidget(btn)
            note = QLabel(str(source.get("note") or ""))
            note.setWordWrap(True)
            note.setFixedWidth(580)
            theme.hint(note)
            root.addWidget(note)
            self.link_buttons[url] = btn
        usage = QLabel(self.USAGE)
        usage.setWordWrap(True)
        usage.setFixedWidth(580)
        root.addWidget(usage)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        root.addLayout(row)
        self.adjustSize()


def _remote_update_reason(local, entry) -> str:
    """已安装库 → 远端条目：需要更新时返回一句原因，否则空串。

    只有**远端比本地新**才算可更新（semver 数字段比较）；本地更新或
    同版本不提示。老 manifest 没有版本号时退回 CIF 数量，同样只在
    远端更多时提示。
    """
    from xrd_toolkit.services.updates import is_newer
    local_version = str(local.get("version") or "").strip()
    remote_version = str(entry.get("version") or "").strip()
    if remote_version:
        if not local_version:
            return f"版本 → {remote_version}"
        if is_newer(remote_version, local_version):
            return f"版本 {local_version} → {remote_version}"
        return ""
    local_count = local.get("cif_count")
    remote_count = entry.get("cif_count")
    try:
        if (local_count is not None and remote_count is not None
                and int(remote_count) > int(local_count)):
            return f"已装 {local_count} 张 → 远端 {remote_count} 张 CIF"
    except (TypeError, ValueError):
        pass
    return ""


class PhaseLibraryDialog(QDialog):
    """选择/安装/删除相库；选中后由调用方切换 lib_dir。"""

    COLS = ("相库", "方向", "状态", "说明")

    def __init__(self, parent=None, current: Path = None):
        super().__init__(parent)
        self.setWindowTitle("相库管理")
        self.setMinimumSize(760, 640)
        self.current = Path(current) if current else None
        self.chosen_path = None
        self.chosen_name = None
        self._manifest_task = None
        self._download_task = None
        self._remote = {}
        self._rows = {}          # row → {"kind": ..., "id": ..., "path": ...}
        self._status = QLabel("")
        self._status.setWordWrap(True)
        theme.hint(self._status)
        root = QVBoxLayout(self)
        hint = QLabel(
            "内置精选相库随软件发布；扩展库按材料方向单独下载，装到用户"
            "目录，不写进程序包。也可以把别人分享的 zip 直接导入；"
            "需要外部数据库的 CIF 时点 [外部晶体库…]。"
            "内置库保持通用；专业方向相（如 MXene/MAX、盐类）"
            "请安装对应扩展库。")
        hint.setWordWrap(True)
        root.addWidget(hint)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(list(self.COLS))
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._sync_buttons)
        self.table.itemSelectionChanged.connect(self._sync_preview)
        self.table.cellDoubleClicked.connect(lambda *_: self._use())
        root.addWidget(self.table, 1)

        preview_head = QHBoxLayout()
        preview_head.addWidget(QLabel("库内容（CIF）"))
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("过滤 CIF 名称…")
        self.filter_edit.textChanged.connect(lambda _t: self._sync_preview())
        preview_head.addWidget(self.filter_edit, 1)
        root.addLayout(preview_head)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(150)
        root.addWidget(self.preview)

        row = QHBoxLayout()
        self.btn_refresh = QPushButton("刷新列表")
        self.btn_refresh.setToolTip(
            "重新读取在线 manifest；我们发布新库后，点这里就能看到")
        self.btn_refresh.clicked.connect(self._fetch_remote)
        row.addWidget(self.btn_refresh)
        self.btn_download = QPushButton("下载并安装")
        self.btn_download.clicked.connect(self._download)
        self.btn_import = QPushButton("从文件安装…")
        self.btn_import.clicked.connect(self._import_zip)
        self.btn_external = QPushButton("外部晶体库…")
        self.btn_external.setToolTip(
            "去 COD、AMCSD、Materials Project 等外部数据库下载 CIF"
            "（用系统浏览器打开，软件不代下载）")
        self.btn_external.clicked.connect(self._open_external)
        self.btn_delete = QPushButton("删除")
        self.btn_delete.clicked.connect(self._delete)
        self.btn_use = QPushButton("使用这个库")
        self.btn_use.clicked.connect(self._use)
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        row.addWidget(self.btn_download)
        row.addWidget(self.btn_import)
        row.addWidget(self.btn_external)
        row.addWidget(self.btn_delete)
        row.addStretch(1)
        row.addWidget(self.btn_use)
        row.addWidget(close)
        root.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        root.addWidget(self.progress)
        root.addWidget(self._status)
        # 先把随包离线库摆上（在线超时也能立刻装），后台再查在线更新
        bundled = libs.bundled_manifest()
        if bundled:
            self._remote = {str(e.get("id")): e
                            for e in bundled.get("libraries", [])
                            if e.get("id")}
        self.reload()
        from xrd_toolkit.gui import ui_state
        ui_state.clamp_dialog_to_screen(self)
        if self._remote:
            self._status.setText(
                "已加载随包离线库；正在检查在线更新…")
        self._fetch_remote()

    # ── 列表 ─────────────────────────────────────────────
    def _add_row(self, name, direction, status, detail, *, kind,
                 lib_id=None, path=None, update=False):
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, text in enumerate((name, direction, status, detail)):
            item = QTableWidgetItem(str(text))
            if c == 0:
                item.setData(Qt.UserRole, r)
            self.table.setItem(r, c, item)
        self._rows[r] = {"kind": kind, "id": lib_id, "path": path,
                         "name": name, "update": bool(update)}
        return r

    def _selected(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        return self._rows.get(rows[0].row())

    def _sync_preview(self):
        """显示选中库里有哪些 CIF，支持按名称过滤。"""
        sel = self._selected()
        if sel is None:
            self.preview.setPlainText("")
            return
        path = sel.get("path")
        if path is None or not Path(path).is_dir():
            self.preview.setPlainText(
                "（未安装；安装后可查看 CIF 列表）"
                if sel.get("kind") == "remote" else "（没有 CIF 目录）")
            return
        paths = sorted(Path(path).glob("*.cif"), key=lambda p: p.name)
        query = self.filter_edit.text().strip().lower()
        if query:
            paths = [p for p in paths if query in p.name.lower()]
        if not paths:
            self.preview.setPlainText("（没有匹配的 CIF）")
            return
        # 只列文件名：旧版为防看混，对每张 CIF 调 pymatgen + 理论峰计算，
        # 小库第一次打开也要明显等读条。防呆移到物相页的“当前相说明”，
        # 那里只解析选中的一张。
        lines = [f"# {len(paths)} 张 CIF"]
        lines.extend(p.name for p in paths)
        self.preview.setPlainText("\n".join(lines))

    def reload(self):
        keep = self._selected()
        self.table.setRowCount(0)
        self._rows.clear()
        built = paths.phase_library_dir()
        count = len(list(built.glob("*.cif"))) if built.is_dir() else 0
        self._add_row("内置精选相库", "通用 / 电池 / 无机",
                      "内置（只读）",
                      f"{count} 张 CIF；随软件发布", kind="builtin",
                      path=built)
        installed_info = {}
        for info in libs.installed_libraries():
            installed_info[info["id"]] = info
            mats = "、".join(info.get("materials") or []) or "扩展"
            self._add_row(info["name"], mats, "已安装",
                          f"{info['cif_count']} 张 CIF"
                          + (f"；版本 {info['version']}" if info['version'] else ""),
                          kind="installed", lib_id=info["id"],
                          path=Path(info["path"]))
        for lid, entry in self._remote.items():
            local = installed_info.get(lid)
            if local is not None:
                reason = _remote_update_reason(local, entry)
                if reason:
                    self._add_row(
                        f"{entry.get('name') or lid}（可更新）",
                        "、".join(entry.get("materials") or []) or "扩展",
                        "可更新", reason,
                        kind="remote", lib_id=lid,
                        path=Path(local["path"]), update=True)
                continue
            size = entry.get("size")
            size_text = f"，{size / 1024:.0f} KB" if isinstance(size, (int, float)) else ""
            kind = entry.get("materials") or []
            self._add_row(entry.get("name") or lid,
                          "、".join(kind) or "扩展",
                          "可下载",
                          f"{entry.get('cif_count', '?')} 张 CIF"
                          f"{size_text}；{entry.get('description') or ''}",
                          kind="remote", lib_id=lid)
        if keep is not None:
            for r, row in self._rows.items():
                if row["kind"] == keep["kind"] and row["id"] == keep["id"]:
                    self.table.selectRow(r)
                    break
        self._sync_buttons()
        self._sync_preview()

    def _fetch_remote(self):
        if self._manifest_task is not None:
            return
        self._status.setText("正在检查在线相库更新…")
        if hasattr(self, "btn_refresh"):
            self.btn_refresh.setEnabled(False)

        def done(data):
            self._manifest_task = None
            if hasattr(self, "btn_refresh"):
                self.btn_refresh.setEnabled(True)
            entries = data.get("libraries") if isinstance(data, dict) else None
            self._remote = {str(e.get("id")): e for e in (entries or [])
                            if e.get("id")}
            installed = {info["id"]: info
                         for info in libs.installed_libraries()}
            updates = sum(1 for lid, entry in self._remote.items()
                          if lid in installed
                          and _remote_update_reason(installed[lid], entry))
            self.reload()
            if self._remote and data.get("_offline"):
                self._status.setText(
                    f"在线列表读取失败，已改用随包离线库："
                    f"{len(self._remote)} 个可安装（也可用 [从文件安装…]）")
            elif self._remote:
                self._status.setText(
                    f"在线列表：{len(self._remote)} 个扩展库可下载"
                    + (f"，{updates} 个可更新" if updates else ""))
            else:
                self._status.setText("在线列表为空；仍可从文件安装。")

        def error(msg):
            self._manifest_task = None
            if hasattr(self, "btn_refresh"):
                self.btn_refresh.setEnabled(True)
            self._status.setText(
                "在线列表读取失败：" + msg + "（已用随包离线库 / "
                "仍可从文件安装 zip）")

        self._manifest_task = BackgroundTask(
            libs.fetch_manifest, on_done=done, on_error=error)
        self._manifest_task.start()

    def _sync_buttons(self):
        sel = self._selected()
        kind = sel["kind"] if sel else None
        self.btn_use.setEnabled(kind in ("builtin", "installed"))
        self.btn_delete.setEnabled(kind == "installed")
        # 下载进行中不许再点：避免第二个任务覆盖 _download_task
        self.btn_download.setEnabled(
            kind == "remote" and self._download_task is None)
        # 已安装库的远端新版本，菜单直接写“更新相库”，别再叫“下载并安装”
        self.btn_download.setText(
            "更新相库" if (sel and sel.get("update")) else "下载并安装")

    # ── 动作 ─────────────────────────────────────────────
    def _use(self):
        sel = self._selected()
        if sel is None or sel["kind"] not in ("builtin", "installed"):
            return
        self.chosen_path = Path(sel["path"])
        self.chosen_name = sel["name"]
        self.accept()

    def _open_external(self):
        ExternalSourcesDialog(self).exec()

    def _import_zip(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "安装相库（zip）", "", "相库压缩包 (*.zip);;所有文件 (*)")
        if not path:
            return
        try:
            info = libs.install_from_zip(path)
        except Exception as err:                       # noqa: BLE001
            QMessageBox.critical(self, "安装相库失败", user_error_text(err))
            return
        self.reload()
        self._status.setText(
            f"已安装「{info['name']}」（{info['cif_count']} 张 CIF）")

    def _download(self):
        if self._download_task is not None:
            return
        sel = self._selected()
        if sel is None or sel["kind"] != "remote":
            return
        entry = self._remote.get(sel["id"])
        if entry is None:
            return
        is_update = bool(sel.get("update"))
        title = "更新相库" if is_update else "下载相库"
        action = "更新" if is_update else "下载并安装"
        body = f"{action}「{entry.get('name') or sel['id']}」？\n"
        if is_update:
            body += ("会替换用户目录里已安装的旧版本，不动内置库和你的"
                     "原始 CIF。\n")
        body += (f"{entry.get('description') or ''}\n"
                 f"许可：{entry.get('license') or '见库内 SOURCES.md'}")
        answer = QMessageBox.question(
            self, title, body, QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes)
        if answer != QMessageBox.Yes:
            return
        need = entry.get("size")
        if isinstance(need, (int, float)) and need > 0:
            probe = libs.libraries_root()
            while not probe.exists() and probe != probe.parent:
                probe = probe.parent
            try:
                free = shutil.disk_usage(probe).free
            except OSError:
                free = None
            if free is not None and free < int(need) + 20 * 1024 * 1024:
                QMessageBox.warning(
                    self, "磁盘空间不足",
                    f"安装这个库需要约 {int(need) / 1024 ** 2:.1f} MB，"
                    f"当前磁盘剩余约 {free / 1024 ** 2:.1f} MB。")
                return
        self._status.setText(
            f"正在{'更新' if is_update else '下载'}"
            f"「{entry.get('name') or sel['id']}」…")
        self.btn_download.setEnabled(False)
        self.progress.setVisible(True)

        def done(info):
            self._download_task = None
            self.progress.setVisible(False)
            self.reload()
            verb = "已更新" if is_update else "已安装"
            self._status.setText(
                f"{verb}「{info['name']}」（{info['cif_count']} 张 CIF）")

        def error(msg):
            self._download_task = None
            self.progress.setVisible(False)
            self.reload()
            self._status.setText("下载失败：" + msg)
            QMessageBox.critical(self, "下载相库失败", msg)

        self._download_task = BackgroundTask(
            libs.download_library, entry, on_done=done, on_error=error)
        self._download_task.start()

    def _delete(self):
        sel = self._selected()
        if sel is None or sel["kind"] != "installed":
            return
        answer = QMessageBox.question(
            self, "删除相库",
            f"删除已安装的「{sel['name']}」？\n"
            "只删用户目录里的这副本，不动内置库和你的原始 CIF。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            # 用实际文件夹名删（手工拷进来的库可能 library.json 的 id
            # 与目录名不一致）
            libs.remove_library(Path(sel["path"]).name)
        except Exception as err:                       # noqa: BLE001
            QMessageBox.critical(self, "删除相库失败", user_error_text(err))
            return
        self.reload()
        self._status.setText(f"已删除「{sel['name']}」")
