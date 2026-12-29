"""跨页面通用的小控件行为：默认值数字框与下拉框滚轮处理。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import (
    QAbstractScrollArea, QComboBox, QDoubleSpinBox, QSpinBox)


class _DefaultSpinMixin:
    """带特殊值文本（如「默认」）的数字框：点进去直接输入即可替换。"""

    def _select_special(self):
        try:
            if self.text() == self.specialValueText():
                self.lineEdit().selectAll()
        except Exception:                          # noqa: BLE001
            pass

    def focusInEvent(self, event):                 # noqa: N802
        super().focusInEvent(event)
        self._select_special()
        QTimer.singleShot(0, self._select_special)

    def mousePressEvent(self, event):              # noqa: N802
        super().mousePressEvent(event)
        QTimer.singleShot(0, self._select_special)


class DefaultDoubleSpinBox(_DefaultSpinMixin, QDoubleSpinBox):
    """值为最小值时显示「默认」；聚焦/点击全选，可直接敲数字替换。"""

    def __init__(self, parent=None, *, special_text: str = "默认"):
        super().__init__(parent)
        self.setSpecialValueText(str(special_text))


class DefaultIntSpinBox(_DefaultSpinMixin, QSpinBox):
    """整型版本；默认特殊文本为「全部」。"""

    def __init__(self, parent=None, *, special_text: str = "全部"):
        super().__init__(parent)
        self.setSpecialValueText(str(special_text))


class _NoWheelComboFilter(QObject):
    """所有 QComboBox 禁用滚轮改值；滚轮交给最近滚动区滚动页面。"""

    def eventFilter(self, obj, event):             # noqa: N802
        if event.type() != QEvent.Type.Wheel:
            return False
        if not isinstance(obj, QComboBox):
            return False
        try:
            delta = int(event.angleDelta().y())
            parent = obj.parentWidget()
            while parent is not None:
                if isinstance(parent, QAbstractScrollArea):
                    bar = parent.verticalScrollBar()
                    if bar is not None:
                        step = max(1, int(round(bar.singleStep() or 16)))
                        lines = delta / 120.0
                        bar.setValue(int(round(bar.value() - lines * step * 3)))
                    break
                parent = parent.parentWidget()
            event.ignore()
        except Exception:                          # noqa: BLE001
            pass
        return True


def install_combo_wheel_guard(app=None) -> None:
    """给 QApplication 安装全局过滤器（只装一次）。"""
    from PySide6.QtWidgets import QApplication
    app = app or QApplication.instance()
    if app is None:
        return
    if app.property("_xrd_combo_wheel_guard"):
        return
    filt = _NoWheelComboFilter(app)
    app.installEventFilter(filt)
    app.setProperty("_xrd_combo_wheel_guard", True)
    try:
        app._xrd_combo_wheel_filter = filt
    except Exception:                              # noqa: BLE001
        pass
