"""普通 1D XRD 的 2θ 轴校准界面（2026-12-03）。

[校准] 按数据类型路由：2D 原始图进现有校准工作台；1D 文本/产物
进本对话框。这里不碰束心/距离/PONI——只做标样峰位 → zero + k·cosθ，
并可把校正后的 2θ 写成一条新的 1D 文本曲线，后续物相/精修直接选它。
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLabel,
    QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout)

from xrd_toolkit import paths
from xrd_toolkit.gui import sources as gui_sources
from xrd_toolkit.gui.panel_state import _collect_geometry, _log
from xrd_toolkit.gui.tasks import user_error_text
from xrd_toolkit.services.calib_1d import calibrate_curve
from xrd_toolkit.services.calibrants import (
    COMMON_CALIBRANTS, DEFAULT_CALIBRANT, detect_calibrant_from_stem)


def _curve_entries(window):
    """可用的 1D 曲线：打开的 1D 面板 + 文件栏里的现成曲线/产物。"""
    entries = []
    docks = getattr(window, "plot_docks", {}) or {}
    for key, dock in docks.items():
        if not str(key).startswith("1D|") or dock.last_tth is None:
            continue
        entries.append((dock.windowTitle() or str(key), ("panel", key)))
    for src in gui_sources.all_sources(window):
        if src.kind not in (gui_sources.CURVE, gui_sources.ONED,
                            gui_sources.BG):
            continue
        sid = gui_sources.source_id(src)
        if src.kind in (gui_sources.CURVE, gui_sources.ONED) \
                and f"1D|{sid}" in docks:
            continue
        label = (f"{gui_sources.panel_display(src)}"
                 f"（{gui_sources.KIND_TEXT.get(src.kind, src.kind)}）")
        entries.append((label, ("source", src)))
    return entries


def _load_entry(entry):
    kind, obj = entry
    if kind == "panel":
        dock = obj
        return dock.last_tth, dock.last_intensity
    got = gui_sources.load_product(obj)
    if got is None:
        raise ValueError("这条曲线读不到了（文件被移动/删除？）")
    return got


class Calib1DDialog(QDialog):
    """标样 → zero + k·cosθ；可生成校正后的 1D 文本。"""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.result = None
        self.entries = _curve_entries(window)
        self.setWindowTitle("1D 2θ 校准（标样）")
        self.setMinimumWidth(640)
        lay = QVBoxLayout(self)
        hint = QLabel(
            "普通 1D 数据不需要 2D 束心/距离。用标样已知峰位拟合 "
            "2θ_obs = 2θ_calc + zero + k·cosθ；标样峰按 Kα1 处理。"
            "Kα2/Kβ 目前只记录在报告/校正曲线头里，双线模型后续再加。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")
        lay.addWidget(hint)

        row = QHBoxLayout()
        row.addWidget(QLabel("标样曲线"))
        self.std_combo = QComboBox()
        for label, entry in self.entries:
            self.std_combo.addItem(label, entry)
        row.addWidget(self.std_combo, 1)
        self.std_type = QComboBox()
        for name, label, _aliases in COMMON_CALIBRANTS:
            self.std_type.addItem(label, name)
        idx = self.std_type.findData(DEFAULT_CALIBRANT)
        if idx >= 0:
            self.std_type.setCurrentIndex(idx)
        # 按文件名预选标样（lab6_std.txt → LaB6）
        guess = detect_calibrant_from_stem(
            Path(self.std_combo.currentText()).stem)
        if guess:
            gi = self.std_type.findData(guess)
            if gi >= 0:
                self.std_type.setCurrentIndex(gi)
        row.addWidget(QLabel("标样"))
        row.addWidget(self.std_type)
        lay.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("波长 (Å)"))
        self.wavelength = QDoubleSpinBox()
        self.wavelength.setRange(0.1, 3.0)
        self.wavelength.setDecimals(4)
        self.wavelength.setSingleStep(0.001)
        try:
            lam = float(_collect_geometry(window)["wavelength_m"]) * 1e10
        except (KeyError, TypeError, ValueError):
            lam = 1.5406
        self.wavelength.setValue(lam)
        row2.addWidget(self.wavelength)
        row2.addWidget(QLabel("Kα2"))
        self.kalpha2 = QComboBox()
        self.kalpha2.addItem("只用 Kα1（推荐）", "k1")
        self.kalpha2.addItem("Kα1+Kα2（仅记录）", "both")
        row2.addWidget(self.kalpha2)
        row2.addWidget(QLabel("Kβ"))
        self.kbeta = QComboBox()
        self.kbeta.addItem("已滤", True)
        self.kbeta.addItem("未滤", False)
        row2.addWidget(self.kbeta)
        row2.addStretch(1)
        lay.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("样品曲线"))
        self.sample_combo = QComboBox()
        for label, entry in self.entries:
            self.sample_combo.addItem(label, entry)
        if self.sample_combo.count() > 1:
            self.sample_combo.setCurrentIndex(1)
        row3.addWidget(self.sample_combo, 1)
        lay.addLayout(row3)

        btns = QHBoxLayout()
        self.fit_btn = QPushButton("拟合零位 + 样品位移")
        self.fit_btn.clicked.connect(self._fit)
        btns.addWidget(self.fit_btn)
        self.apply_btn = QPushButton("生成校正曲线…")
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self._apply)
        btns.addWidget(self.apply_btn)
        self.save_btn = QPushButton("保存报告…")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save_report)
        btns.addWidget(self.save_btn)
        btns.addStretch(1)
        close = QPushButton("关闭")
        close.clicked.connect(self.close)
        btns.addWidget(close)
        lay.addLayout(btns)

        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setMinimumHeight(240)
        lay.addWidget(self.report, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        if not self.entries:
            self.status.setText("文件栏里还没有 1D 曲线；先导入 txt 或打开一张 1D 图。")
            self.fit_btn.setEnabled(False)
        else:
            # 普通 1D 最常见的坑：默认几何还是同步辐射 λ，曲线却到 90°。
            # 这种情况把 λ 预填成 Cu Kα，并明确提示；用户仍可改。
            try:
                tth, _y = _load_entry(self.entries[0][1])
                tmax = float(np.nanmax(np.asarray(tth, dtype=float)))
            except Exception:                    # noqa: BLE001
                tmax = 0.0
            if float(self.wavelength.value()) < 0.5 and tmax > 20.0:
                self.wavelength.setValue(1.5406)
                self._say("当前几何 λ 很短，但曲线到高角；已预填 Cu Kα "
                          "1.5406 Å，请确认标样/波长。")

    def _say(self, text):
        self.status.setText(text)

    def _fit(self):
        entry = self.std_combo.currentData()
        if entry is None:
            self._say("先选一条标样 1D 曲线")
            return
        try:
            tth, y = _load_entry(entry)
            result = calibrate_curve(
                str(self.std_type.currentData()), tth, y,
                float(self.wavelength.value()))
            result.kalpha2 = str(self.kalpha2.currentData())
            result.kbeta_filtered = bool(self.kbeta.currentData())
        except Exception as err:                  # noqa: BLE001
            self._say(f"拟合失败：{user_error_text(err)}")
            _log(self.window, f"1D 2θ 校准失败：{user_error_text(err)}")
            return
        self.result = result
        self.apply_btn.setEnabled(True)
        self.save_btn.setEnabled(True)
        self.report.setPlainText(result.report())
        self._say(f"zero {result.zero_deg:+.5f}°，位移 k "
                  f"{result.displacement_deg:+.5f}°，RMS "
                  f"{result.rms_deg:.5f}°（匹配 {len(result.matches)} 根）")
        _log(self.window,
             f"1D 2θ 校准：{result.standard}，zero "
             f"{result.zero_deg:+.5f}°，k {result.displacement_deg:+.5f}°，"
             f"匹配 {len(result.matches)} 根，RMS {result.rms_deg:.5f}°")

    def _apply(self):
        if self.result is None:
            self._say("先拟合")
            return
        entry = self.sample_combo.currentData()
        if entry is None:
            self._say("先选一条样品曲线")
            return
        try:
            tth, y = _load_entry(entry)
        except Exception as err:                  # noqa: BLE001
            self._say(f"读取样品曲线失败：{user_error_text(err)}")
            return
        corr = self.result.corrected(tth)
        order = np.argsort(corr)
        corr, inten = np.asarray(corr)[order], np.asarray(y)[order]
        stem = Path(self.sample_combo.currentText().split("（")[0]).stem
        stamp = time.strftime("%Y%m%d-%H%M%S")
        default = (paths.default_outputs_dir()
                   / f"{stem}_2thcal_{stamp}.txt")
        path, _ = QFileDialog.getSaveFileName(
            self, "保存校正后的 1D 曲线", str(default), "文本 (*.txt)",
            options=QFileDialog.DontUseNativeDialog)
        if not path:
            return
        out = Path(path)
        if out.is_dir():
            out = out / default.name
        if out.suffix.lower() != ".txt":
            out = out.with_suffix(".txt")
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            with open(out, "w", encoding="utf-8") as fh:
                fh.write("# 2theta(deg)  intensity\n")
                fh.write(f"# source: {self.sample_combo.currentText()}\n")
                fh.write(f"# standard: {self.result.standard}; "
                         f"wavelength_A: {self.result.wavelength_a:.6f}\n")
                fh.write(f"# zero_deg: {self.result.zero_deg:+.6f}; "
                         f"displacement_k_deg: "
                         f"{self.result.displacement_deg:+.6f}\n")
                fh.write(f"# Kalpha2: {self.result.kalpha2}; Kbeta: "
                         f"{'filtered' if self.result.kbeta_filtered else 'not filtered'}\n")
                np.savetxt(fh, np.column_stack([corr, inten]),
                           fmt="%.6f %.6f")
        except OSError as err:                    # noqa: BLE001
            QMessageBox.critical(self, "保存失败", user_error_text(err))
            return
        self._say(f"已保存校正曲线：{out.name}（物相/精修请选这条新曲线）")
        _log(self.window, f"1D 2θ 校准曲线已保存：{out}"
                          "（已加入文件栏；物相/精修请选它）")
        try:
            self.window.add_files([str(out)], select=True)
        except Exception as err:                  # noqa: BLE001
            _log(self.window, f"校正曲线加入文件栏失败：{user_error_text(err)}")

    def _save_report(self):
        if self.result is None:
            return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        default = (paths.default_outputs_dir()
                   / f"1d_axis_calib_{stamp}.txt")
        path, _ = QFileDialog.getSaveFileName(
            self, "保存 1D 2θ 校准报告", str(default), "文本 (*.txt)",
            options=QFileDialog.DontUseNativeDialog)
        if not path:
            return
        out = Path(path)
        if out.is_dir():
            out = out / default.name
        if out.suffix.lower() != ".txt":
            out = out.with_suffix(".txt")
        text = self.report.toPlainText()
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text + "\n", encoding="utf-8")
        except OSError as err:                    # noqa: BLE001
            QMessageBox.critical(self, "保存失败", user_error_text(err))
            return
        self._say(f"已保存报告：{out.name}")


def open_calib_1d_dialog(window):
    """[校准] 在 1D 数据上打开这个对话框（非模态）。"""
    old = getattr(window, "_calib_1d_dialog", None)
    if old is not None:
        try:
            old.close()
        except Exception:                        # noqa: BLE001
            pass
    dlg = Calib1DDialog(window)
    window._calib_1d_dialog = dlg
    dlg.show()
    return dlg
