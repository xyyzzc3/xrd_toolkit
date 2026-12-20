"""检查更新与更新包下载（2026-12-07）。

默认离线：只有用户点「帮助 → 检查更新…」时才请求静态 manifest。
检查/下载都在后台线程；下载完校验 SHA256，然后引导用户替换程序
（1.0 再考虑全自动安装）。
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QVBoxLayout)

from xrd_toolkit.gui import dialog_style, theme
from xrd_toolkit.gui.panel_state import _log
from xrd_toolkit.gui.tasks import BackgroundTask
from xrd_toolkit.services import updates


def _fmt_size(size) -> str:
    try:
        value = float(size)
    except (TypeError, ValueError):
        return "大小未知"
    if value <= 0:
        return "大小未知"
    if value >= 1024 ** 3:
        return f"{value / 1024 ** 3:.2f} GB"
    if value >= 1024 ** 2:
        return f"{value / 1024 ** 2:.1f} MB"
    return f"{value / 1024:.0f} KB"


def open_releases_page() -> None:
    QDesktopServices.openUrl(QUrl(updates.RELEASES_URL))


def _install_hint(path) -> str:
    """下载完成后的替换说明（不假装自动安装）。"""
    path = Path(path)
    if sys.platform.startswith("win"):
        return (f"更新包已保存到：\n{path}\n\n"
                "关闭 XRD Toolkit，解压这个 zip，用里面的「XRD Toolkit」"
                "文件夹覆盖原来的程序文件夹。\n"
                "用户数据在个人文件夹的 XRD_Toolkit 里，不受影响。")
    if sys.platform == "darwin":
        return (f"更新包已保存到：\n{path}\n\n"
                "关闭 XRD Toolkit，解压这个 zip，把「XRD Toolkit.app」"
                "拖到「应用程序」替换旧版本。\n"
                "用户数据在个人文件夹的 XRD_Toolkit 里，不受影响。")
    return (f"更新包已保存到：\n{path}\n\n"
            "关闭 XRD Toolkit，解压并覆盖原程序目录。\n"
            "用户数据在个人文件夹的 XRD_Toolkit 里，不受影响。")


def check_for_updates(window) -> None:
    """菜单入口：后台检查 → 无更新提示 / 有更新打开对话框。"""
    if getattr(window, "_update_task", None) is not None:
        _log(window, "检查更新：上一次检查还没结束")
        return
    _log(window, "检查更新：正在读取更新清单…")
    task = None

    def done(info):
        window._tasks.remove(task)
        window._update_task = None
        if not info.available:
            _log(window, f"检查更新：已是最新版本 {info.current}")
            QMessageBox.information(
                window, "检查更新",
                f"当前已是最新版本：{info.current}。")
            return
        _log(window, f"检查更新：发现新版本 {info.latest}"
                     f"（当前 {info.current}）")
        UpdateDialog(window, info).exec()

    def error(message):
        window._tasks.remove(task)
        window._update_task = None
        _log(window, f"检查更新失败：{message}")
        box = QMessageBox(window)
        box.setWindowTitle("检查更新失败")
        box.setText("暂时无法读取更新清单。")
        box.setInformativeText(
            f"{message}\n\n可以到 GitHub Releases 页面手动下载新版本。")
        site = box.addButton("打开下载页", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if box.clickedButton() is site:
            open_releases_page()

    task = BackgroundTask(
        updates.check_for_update, on_done=done, on_error=error)
    window._update_task = task
    window._tasks.append(task)
    task.start()


class UpdateDialog(QDialog):
    """发现新版本：说明 + 下载并校验 + 打开下载页。"""

    def __init__(self, window, info):
        super().__init__(window)
        self.window = window
        self.info = info
        self._task = None
        dialog_style.prepare_dialog(self, title="发现新版本", modal=True,
                                    min_width=560)
        root = QVBoxLayout(self)
        head = QLabel(
            f"<b>XRD Toolkit {info.latest}</b> "
            f"<span style='color:gray'>当前 {info.current}</span>")
        root.addWidget(head)
        if info.released:
            when = QLabel(f"发布日期：{info.released}")
            theme.hint(when)
            root.addWidget(when)
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(220)
        self.notes.setPlainText(info.notes or "（本次没有附更新说明）")
        root.addWidget(self.notes)

        asset = info.asset or {}
        if asset:
            name = asset.get("name") or "当前平台更新包"
            detail = f"下载包：{name}（{_fmt_size(asset.get('size'))}）"
        else:
            detail = "当前平台没有自动下载包，请到下载页选择对应安装包。"
        self.detail = QLabel(detail)
        self.detail.setWordWrap(True)
        root.addWidget(self.detail)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        root.addWidget(self.progress)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        theme.hint(self.status)
        root.addWidget(self.status)

        buttons = QHBoxLayout()
        self.btn_download = QPushButton("下载并校验")
        theme.set_role(self.btn_download, "primary")
        self.btn_download.setEnabled(bool(asset))
        self.btn_download.clicked.connect(self._download)
        buttons.addWidget(self.btn_download)
        self.btn_site = QPushButton("打开下载页")
        self.btn_site.clicked.connect(open_releases_page)
        buttons.addWidget(self.btn_site)
        buttons.addStretch(1)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.reject)
        buttons.addWidget(self.btn_close)
        root.addLayout(buttons)

    def _download(self):
        if self._task is not None or not self.info.asset:
            return
        self.btn_download.setEnabled(False)
        self.btn_close.setEnabled(False)
        self.progress.setVisible(True)
        self.status.setText("正在下载并校验 SHA256…")
        task = None

        def done(path):
            try:
                self.window._tasks.remove(task)
            except ValueError:
                pass
            self._task = None
            self.progress.setVisible(False)
            self.btn_close.setEnabled(True)
            self.status.setText(f"已下载并校验：{path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
            QMessageBox.information(self, "更新包已下载", _install_hint(path))
            self.accept()

        def error(message):
            try:
                self.window._tasks.remove(task)
            except ValueError:
                pass
            self._task = None
            self.progress.setVisible(False)
            self.btn_download.setEnabled(True)
            self.btn_close.setEnabled(True)
            self.status.setText("下载失败：" + message)
            QMessageBox.warning(
                self, "下载更新包失败",
                message + "\n\n可以点 [打开下载页] 手动下载。")

        task = BackgroundTask(
            updates.download_asset, self.info.asset,
            on_done=done, on_error=error)
        self._task = task
        self.window._tasks.append(task)
        task.start()

    def closeEvent(self, event):
        if self._task is not None:
            event.ignore()
            self.status.setText("下载还没结束；等它完成后再关闭。")
            return
        super().closeEvent(event)

    def reject(self):
        if self._task is not None:
            self.status.setText("下载还没结束；等它完成后再关闭。")
            return
        super().reject()
