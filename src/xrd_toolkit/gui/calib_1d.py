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
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
    QVBoxLayout, QWidget)

from xrd_toolkit.gui import dialog_style, theme
from xrd_toolkit import config, paths
from xrd_toolkit.gui import sources as gui_sources
from xrd_toolkit.gui.panel_state import (
    _collect_geometry, _log, set_geometry)
from xrd_toolkit.gui.tasks import user_error_text
from xrd_toolkit.services.calib_1d import (
    calibrate_cif_curve, calibrate_curve, manual_calibration)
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
        raise ValueError("无法读取该曲线（文件可能已被移动或删除）")
    return got


class Calib1DDialog(QDialog):
    """标样 → zero + k·cosθ；可生成校正后的 1D 文本。"""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.result = None
        self._setting_wavelength = False
        self.entries = _curve_entries(window)
        dialog_style.prepare_dialog(
            self, title="1D 2θ 校准（标样 / CIF 内标 / 手动）",
            modal=False, min_width=700)
        lay = QVBoxLayout(self)
        hint = QLabel(
            "普通 1D 数据不需要 2D 束心/距离。标样模式用标样已知峰位拟合 "
            "2θ_obs = 2θ_calc + zero + k·cosθ；没有标样时可用样品里的"
            "已知相 CIF 当内标，或直接填手动 zero。几何下拉与 2D 校准页"
            "同一套条目；1D 校准只用到 λ，距离/束心/倾斜角不参与。"
            "峰按 Kα1 处理；Kα2/Kβ 目前只记录在报告/校正曲线头里。")
        hint.setWordWrap(True)
        theme.hint(hint)
        lay.addWidget(hint)

        geo_row = QHBoxLayout()
        geo_row.addWidget(QLabel("几何"))
        self.geometry_combo = QComboBox()
        for name, entry in config.CONFIGS.items():
            self.geometry_combo.addItem(
                config.entry_display(name, entry), name)
        self.geometry_combo.addItem("自定义 λ（只影响本次校准）", "__custom__")
        current_key = str(getattr(window, "config_name", "") or "")
        gi = self.geometry_combo.findData(current_key) if current_key else -1
        if gi >= 0:
            self.geometry_combo.setCurrentIndex(gi)
        else:
            ci = self.geometry_combo.findData("__custom__")
            if ci >= 0:
                self.geometry_combo.setCurrentIndex(ci)
        self.geometry_combo.setToolTip(
            "与 2D 校准页/参数栏顶部同一套几何条目；普通 Cu 靶选 "
            "cu_lab_1d，同步辐射选对应几何。1D 2θ 轴校准只用到 λ，"
            "距离/束心/倾斜角不参与；也可以选「自定义 λ」手填。")
        geo_row.addWidget(self.geometry_combo, 1)
        geo_row.addWidget(QLabel("波长 (Å)"))
        self.wavelength = QDoubleSpinBox()
        self.wavelength.setRange(0.1, 3.0)
        self.wavelength.setDecimals(4)
        self.wavelength.setSingleStep(0.001)
        try:
            lam = float(_collect_geometry(window)["wavelength_m"]) * 1e10
        except (KeyError, TypeError, ValueError):
            lam = 1.5406
        self.wavelength.setValue(lam)
        geo_row.addWidget(self.wavelength)
        lay.addLayout(geo_row)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("模式"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("标样曲线（推荐）", "standard")
        self.mode_combo.addItem("样品里的已知相（CIF 内标）", "cif")
        self.mode_combo.addItem("手动 zero（无标样）", "manual")
        mode_row.addWidget(self.mode_combo, 1)
        lay.addLayout(mode_row)

        self.std_row = QWidget()
        std_lay = QHBoxLayout(self.std_row)
        std_lay.setContentsMargins(0, 0, 0, 0)
        std_lay.addWidget(QLabel("标样曲线"))
        self.std_combo = QComboBox()
        for label, entry in self.entries:
            self.std_combo.addItem(label, entry)
        std_lay.addWidget(self.std_combo, 1)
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
        std_lay.addWidget(QLabel("标样"))
        std_lay.addWidget(self.std_type)
        lay.addWidget(self.std_row)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Kα2"))
        self.kalpha2 = QComboBox()
        self.kalpha2.addItem("只用 Kα1（推荐）", "k1")
        self.kalpha2.addItem("Kα1+Kα2（按靶材合并）", "both")
        row2.addWidget(self.kalpha2)
        row2.addWidget(QLabel("Kβ"))
        self.kbeta = QComboBox()
        self.kbeta.addItem("已滤", True)
        self.kbeta.addItem("未滤", False)
        row2.addWidget(self.kbeta)
        self.zero_only = QCheckBox("只校零位（k=0）")
        self.zero_only.setToolTip(
            "只拟合 zero，不拟合样品位移 k。历史标样只借零位、"
            "或内标峰少时用这个；手动模式直接在下面填 k。")
        row2.addWidget(self.zero_only)
        row2.addStretch(1)
        lay.addLayout(row2)

        self.cif_row = QWidget()
        cif_lay = QHBoxLayout(self.cif_row)
        cif_lay.setContentsMargins(0, 0, 0, 0)
        cif_lay.addWidget(QLabel("内标 CIF"))
        self.cif_combo = QComboBox()
        self._populate_cifs()
        cif_lay.addWidget(self.cif_combo, 1)
        self.cif_choose = QPushButton("选择 CIF…")
        self.cif_choose.clicked.connect(self._choose_cif)
        cif_lay.addWidget(self.cif_choose)
        lay.addWidget(self.cif_row)

        self.manual_row = QWidget()
        manual_lay = QHBoxLayout(self.manual_row)
        manual_lay.setContentsMargins(0, 0, 0, 0)
        manual_lay.addWidget(QLabel("zero (°)"))
        self.manual_zero = QDoubleSpinBox()
        self.manual_zero.setRange(-2.0, 2.0)
        self.manual_zero.setDecimals(5)
        self.manual_zero.setSingleStep(0.01)
        manual_lay.addWidget(self.manual_zero)
        manual_lay.addWidget(QLabel("位移 k (°)"))
        self.manual_k = QDoubleSpinBox()
        self.manual_k.setRange(-0.5, 0.5)
        self.manual_k.setDecimals(5)
        self.manual_k.setSingleStep(0.005)
        manual_lay.addWidget(self.manual_k)
        manual_lay.addStretch(1)
        lay.addWidget(self.manual_row)

        row3 = QHBoxLayout()
        self.sample_label = QLabel("样品曲线")
        row3.addWidget(self.sample_label)
        self.sample_combo = QComboBox()
        for label, entry in self.entries:
            self.sample_combo.addItem(label, entry)
        if self.sample_combo.count() > 1:
            self.sample_combo.setCurrentIndex(1)
        row3.addWidget(self.sample_combo, 1)
        lay.addLayout(row3)
        self.geometry_combo.currentIndexChanged.connect(
            lambda _i: self._on_geometry_changed())
        self.wavelength.valueChanged.connect(
            lambda _v: self._on_wavelength_edited())
        self.mode_combo.currentIndexChanged.connect(
            lambda _i: self._mode_changed())
        self.zero_only.toggled.connect(lambda _b: self._reset_fit())

        btns = QHBoxLayout()
        self.fit_btn = QPushButton("拟合零位 + 样品位移")
        theme.set_role(self.fit_btn, "primary")
        self.fit_btn.clicked.connect(self._fit)
        btns.addWidget(self.fit_btn)
        self.apply_btn = QPushButton("生成校正曲线…")
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self._apply)
        btns.addWidget(self.apply_btn)
        self.save_btn = QPushButton("保存报告…")
        theme.style_save_button(self.save_btn)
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
                ci = self.geometry_combo.findData("cu_lab_1d")
                if ci >= 0:
                    self.geometry_combo.blockSignals(True)
                    self.geometry_combo.setCurrentIndex(ci)
                    self.geometry_combo.blockSignals(False)
                    try:
                        set_geometry(self.window, "cu_lab_1d")
                    except Exception:              # noqa: BLE001
                        pass
                self._setting_wavelength = True
                self.wavelength.setValue(1.5406)
                self._setting_wavelength = False
                self._say("当前几何 λ 很短，但曲线到高角；已切到 Cu Kα "
                          "1.5406 Å（几何 cu_lab_1d），请确认标样/波长。")
        self._sync_mode()

    def _populate_cifs(self):
        self.cif_combo.clear()
        self.cif_combo.addItem("（选择内标 CIF…）", None)
        root = paths.phase_library_dir()
        if root.is_dir():
            for p in sorted(root.glob("*.cif")):
                self.cif_combo.addItem(p.stem, str(p))

    def _choose_cif(self):
        root = paths.phase_library_dir()
        path, _ = QFileDialog.getOpenFileName(
            self, "选择内标 CIF",
            str(dialog_style.last_dir(
                "phase_cif", root if root.is_dir() else Path.home())),
            "CIF (*.cif);;所有文件 (*)",
            options=QFileDialog.DontUseNativeDialog)
        if not path:
            return
        dialog_style.remember_dir("phase_cif", path)
        idx = self.cif_combo.findData(path)
        if idx < 0:
            self.cif_combo.addItem(Path(path).stem, path)
            idx = self.cif_combo.count() - 1
        self.cif_combo.setCurrentIndex(idx)

    def _on_geometry_changed(self):
        key = str(self.geometry_combo.currentData() or "")
        if key and key != "__custom__":
            try:
                set_geometry(self.window, key)
                lam = float(
                    _collect_geometry(self.window)["wavelength_m"]) * 1e10
                self._setting_wavelength = True
                self.wavelength.setValue(lam)
                self._setting_wavelength = False
                _log(self.window,
                     f"1D 2θ 校准：几何切换为 {key}（λ={lam:.4f} Å）")
            except Exception as err:              # noqa: BLE001
                self._setting_wavelength = False
                self._say(f"切换几何失败：{user_error_text(err)}")
        self._reset_fit()

    def _on_wavelength_edited(self):
        """手改 λ：几何下拉切到「自定义 λ」，不改全局几何配置。"""
        if self._setting_wavelength:
            return
        if str(self.geometry_combo.currentData() or "") != "__custom__":
            self.geometry_combo.blockSignals(True)
            ci = self.geometry_combo.findData("__custom__")
            if ci >= 0:
                self.geometry_combo.setCurrentIndex(ci)
            self.geometry_combo.blockSignals(False)
        self._say("自定义 λ：只影响本次校准，不改全局几何；"
                  "生成曲线后物相/精修仍按当前几何 λ。")
        self._reset_fit()

    def _mode_changed(self):
        # CIF 内标晶胞是固定的；样品与 CIF 有固溶/应变时 zero+k 会互相
        # 补偿（实测 D8_2 上 k 被拉到 -0.4°）。默认只校 zero，用户可取消。
        if str(self.mode_combo.currentData()) == "cif":
            self.zero_only.setChecked(True)
        self._reset_fit()

    def _reset_fit(self):
        """切换模式/只校零位后，旧拟合结果不能继续拿来生成曲线。"""
        self.result = None
        self.report.clear()
        self.apply_btn.setEnabled(False)
        self.save_btn.setEnabled(False)
        theme.set_role(self.fit_btn, "primary")
        theme.set_role(self.apply_btn, "secondary")
        self._sync_mode()

    def _sync_mode(self):
        mode = str(self.mode_combo.currentData())
        self.std_row.setEnabled(mode == "standard")
        self.cif_row.setVisible(mode == "cif")
        self.manual_row.setVisible(mode == "manual")
        self.zero_only.setEnabled(mode != "manual")
        self.sample_label.setText(
            "样品曲线（含内标）" if mode == "cif" else "样品曲线")
        if mode == "manual":
            self.fit_btn.setText("使用手动 zero")
        elif self.zero_only.isChecked():
            self.fit_btn.setText("拟合零位（只校 zero）")
        else:
            self.fit_btn.setText("拟合零位 + 样品位移")

    def _target_kalpha2(self):
        key = str(self.geometry_combo.currentData() or "")
        if not key or key == "__custom__":
            return None
        _k1, k2, _kb = config.anode_wavelengths(config.CONFIGS.get(key))
        if k2 is None:
            return None
        return (float(_k1), float(k2))

    def _say(self, text):
        self.status.setText(text)

    def _fit(self):
        self.result = None
        self.apply_btn.setEnabled(False)
        self.save_btn.setEnabled(False)
        self.report.clear()
        theme.set_role(self.fit_btn, "primary")
        theme.set_role(self.apply_btn, "secondary")
        mode = str(self.mode_combo.currentData())
        try:
            if mode == "manual":
                result = manual_calibration(
                    float(self.manual_zero.value()),
                    float(self.manual_k.value()),
                    float(self.wavelength.value()))
            elif mode == "cif":
                cif = self.cif_combo.currentData()
                if not cif:
                    self._say("先选一个内标 CIF（或点 [选择 CIF…]）")
                    return
                entry = self.sample_combo.currentData()
                if entry is None:
                    self._say("先选一条含内标的样品曲线")
                    return
                tth, y = _load_entry(entry)
                result = calibrate_cif_curve(
                    cif, tth, y, float(self.wavelength.value()),
                    only_zero=self.zero_only.isChecked(),
                    kalpha2_lam=self._target_kalpha2())
            else:
                entry = self.std_combo.currentData()
                if entry is None:
                    self._say("先选一条标样 1D 曲线")
                    return
                tth, y = _load_entry(entry)
                result = calibrate_curve(
                    str(self.std_type.currentData()), tth, y,
                    float(self.wavelength.value()),
                    only_zero=self.zero_only.isChecked(),
                    kalpha2_lam=self._target_kalpha2())
            result.kalpha2 = str(self.kalpha2.currentData())
            result.kbeta_filtered = bool(self.kbeta.currentData())
        except Exception as err:                  # noqa: BLE001
            self._say(f"拟合失败：{user_error_text(err)}")
            _log(self.window, f"1D 2θ 校准失败：{user_error_text(err)}")
            return
        self.result = result
        self.apply_btn.setEnabled(True)
        self.save_btn.setEnabled(True)
        theme.set_role(self.fit_btn, "secondary")
        theme.set_role(self.apply_btn, "primary")
        self.report.setPlainText(result.report())
        if result.method == "manual":
            self._say(f"手动 zero {result.zero_deg:+.5f}°，位移 k "
                      f"{result.displacement_deg:+.5f}°")
        else:
            self._say(f"zero {result.zero_deg:+.5f}°，位移 k "
                      f"{result.displacement_deg:+.5f}°，RMS "
                      f"{result.rms_deg:.5f}°（匹配 {len(result.matches)} 根）")
        _log(self.window,
             f"1D 2θ 校准（{result.method}）：{result.standard}，zero "
             f"{result.zero_deg:+.5f}°，k {result.displacement_deg:+.5f}°，"
             f"匹配 {len(result.matches)} 根")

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
        default = (dialog_style.last_dir("calib_curve")
                   / f"{stem}_2thcal_{stamp}.txt")
        path, _ = QFileDialog.getSaveFileName(
            self, "保存校正后的 1D 曲线", str(default), "文本 (*.txt)",
            options=QFileDialog.DontUseNativeDialog)
        if not path:
            return
        dialog_style.remember_dir("calib_curve", path)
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
                fh.write(f"# method: {self.result.method}; "
                         f"standard: {self.result.standard}; "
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
        default = (dialog_style.last_dir("calib_report")
                   / f"1d_axis_calib_{stamp}.txt")
        path, _ = QFileDialog.getSaveFileName(
            self, "保存 1D 2θ 校准报告", str(default), "文本 (*.txt)",
            options=QFileDialog.DontUseNativeDialog)
        if not path:
            return
        dialog_style.remember_dir("calib_report", path)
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
