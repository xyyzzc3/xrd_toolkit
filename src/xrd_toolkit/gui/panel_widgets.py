"""面板小部件：省略号标签、坐标读数、焦点省略标签。

2026-10-21 从 panels.py 原样搬出（只改结构，不动逻辑）。
panels 再导出，plot_panels 与 app 照旧经 gui_panels 取用。
"""
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QLabel, QLayout, QSizePolicy)


class FlowLayout(QLayout):
    """从左到右排列、放不下自动换行的布局（2026-12-21）。

    用于序列批处理顶部工具行：窗口缩窄或系统字体变大时，控件按组
    换到下一行，而不是被压扁、裁字或互相遮挡。
    """

    def __init__(self, parent=None, *, hspacing: int = 6,
                 vspacing: int = 6, min_col_width: int | None = None):
        super().__init__(parent)
        self._items = []
        self._h = int(hspacing)
        self._v = int(vspacing)
        # 设置后改走等宽卡片网格（2026-12-31 批处理顶部三框均分）：按
        # 可用宽度选列数，每列等宽填满整行，不够宽自动降列。
        self._min_col = (int(min_col_width)
                         if min_col_width is not None else None)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):                      # noqa: N802
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):                      # noqa: N802
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):                      # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):                # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self):                  # noqa: N802
        return True

    def heightForWidth(self, width):              # noqa: N802
        return self._do_layout(QRect(0, 0, int(width), 0), True)

    def setGeometry(self, rect):                  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):                           # noqa: N802
        return self.minimumSize()

    def minimumSize(self):                        # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(),
                      margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect, test_only):
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(),
                             -margins.right(), -margins.bottom())
        if self._min_col is not None:
            return self._do_equal_grid(area, rect, test_only, margins)
        x = area.x()
        y = area.y()
        line_height = 0
        for item in self._items:
            hint = item.sizeHint()
            w = max(hint.width(), 1)
            h = max(hint.height(), 1)
            if x + w > area.right() + 1 and line_height > 0:
                x = area.x()
                y += line_height + self._v
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += w + self._h
            line_height = max(line_height, h)
        return (y + line_height - rect.y() + margins.bottom())

    def _do_equal_grid(self, area, rect, test_only, margins):
        """等宽列网格：每行按列数均分可用宽度（最后一个不满行也保持同列宽）。"""
        n = len(self._items)
        if n <= 0:
            return 0
        gap = self._h
        cols = max(1, min(n, (area.width() + gap) // (self._min_col + gap)))
        cell = max(1, (area.width() - (cols - 1) * gap) // cols)
        y = area.y()
        for start in range(0, n, cols):
            row = self._items[start:start + cols]
            row_h = max(max(item.sizeHint().height(),
                            item.minimumSize().height())
                        for item in row)
            for col, item in enumerate(row):
                if not test_only:
                    item.setGeometry(QRect(
                        area.x() + col * (cell + gap), y, cell, row_h))
            y += row_h + self._v
        return y - self._v - rect.y() + margins.bottom()


class _BelowCombo(QComboBox):
    """下拉列表固定往下方展开，并回到列表顶部。

    几何下拉当前选中条目靠后时，Qt 会把弹出列表放到组合框上方；
    用户第一次点开看到的不是最上面的条目，容易以为选不中。这里
    统一放到下方，展开后滚到顶部，常用条目第一眼可见。
    """

    def showPopup(self):
        super().showPopup()
        popup = self.view().window()
        if popup is None:
            return
        pos = self.mapToGlobal(QPoint(0, self.height()))
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            width = max(self.width(), popup.width())
            height = min(popup.height(), max(80, area.bottom() - pos.y()))
            popup.resize(width, height)
            if pos.x() + width > area.right():
                pos.setX(max(area.left(), area.right() - width))
        popup.move(pos)
        self.view().scrollToTop()


_COORD_MIN_W = 50

# 横带里坐标读数的槽宽（px）：偏好 230（2026-10-07 用户"坐标现在显示不完全"
# 后从 180 加大：单曲线读数去掉冗余的"面板名："前缀后约 150px，瀑布的
# "165°：2θ …" 也放得下；**带文件名的对比读数**仍可能中部省略、悬停看全），
# 空间紧时允许压到 50。**下限必须留得低**：横带最小宽会顶大"窗口的最小宽度"——
# 实测下限 180 时整个窗口最小宽涨到能堵住"进校准拉宽参数坞"（1200 默认
# 宽时参数坞要能到 ~335=校准页内容宽；50 是量出来的：60 还差 4px，
# 见 calib.CALIB_PANEL_RESERVE_PX 与 TestCalibFlow 两条；2026-10-07
# 全量套件逮到 280 vs 335）
_COORD_SLOT_W = 230

class _ElideLabel(QLabel):
    """宽度受限的单行标签：文字超宽时打省略号，绝不撑宽父布局。

    用在参数坞的长名称行（编辑对象标题 / 几何配置说明 / 锚点计数 / 裁剪
    清单）与绘图区横带的实时坐标读数：窄了缩略显示，悬停有完整提示
    （tooltip 跟着文本走）；布局给多宽就显示多宽（Ignored = 不按文字宽度
    反过来要地方）。text() 仍返回完整文字（缩略只是显示层面，程序与测试
    读 text() 不受影响）。坐标读数用它，读数长短变化时右边的按钮不会被
    挤着左右跳。

    min_cap：**minimumSizeHint 的封顶值**（px）。默认 None = 按全文要宽度；
    传了值就封顶——参数坞的最小宽度是照各控件 minimumSizeHint 量的，长
    动态文本不封顶会把坞顶宽/把页面顶出滚动区（ScrollBarAlwaysOff 直接
    裁掉右缘，2026-10-08 实测：21 个锚点的计数让处理页内容 301 > 坞最小
    280）。

    2026-10-07 从 app.py 搬来（坐标读数进了绘图区横带，而横带建在
    panels——app 反过来从本模块取它，兼容导出照旧）。
    """

    def __init__(self, text: str = "", mode=Qt.ElideMiddle, parent=None,
                 min_cap: int = None):
        super().__init__(text, parent)
        self._full = text
        self._mode = mode
        self._min_cap = min_cap
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setToolTip(text)

    def minimumSizeHint(self):
        base = super().minimumSizeHint()
        if self._min_cap is None:
            return base
        return QSize(min(base.width(), self._min_cap), base.height())

    def setText(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._refresh()

    def text(self) -> str:
        return self._full

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh()

    def _refresh(self) -> None:
        if self.width() <= 0:
            super().setText(self._full)   # 布局还没定宽：先显示全量
            return
        super().setText(self.fontMetrics().elidedText(
            self._full, self._mode, self.width()))


class _WrappedLabel(QLabel):
    """自动换行、按实际宽度撑高的标签（2026-11-14）。

    `QLabel.setWordWrap(True)` 只在首个布局时算一次高度；运行中文本变长
    （W-H 卡片的 Scherrer / 参与·警告那两行灰字）时，QFormLayout 的行高
    不会跟着长，最后一行被裁——用户报"W-H 灰字显示不全"。这里在 setText /
    宽度变化时把最小高度设成 `heightForWidth(当前宽度)`，行高随文本和
    参数坞宽度一起更新；宽度仍用 Ignored，长文本不会反过来撑宽坞。
    """

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def _sync_height(self) -> None:
        if self.width() <= 0:
            return
        height = self.heightForWidth(self.width())
        if height > 0 and height != self.minimumHeight():
            self.setMinimumHeight(height)

    def setText(self, text: str) -> None:
        super().setText(text)
        self._sync_height()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_height()


class _CoordReadout(_ElideLabel):
    """横带里的坐标读数格（见 _COORD_SLOT_W 的尺寸说明）。

    **上限 230 px 已去掉（2026-10-10）**：用户"对比图的坐标显示还是有问题
    ……挪位置以前怎么没这个问题"——10-07 读数从底部状态栏（整条全宽）搬进
    绘图区横带时，给它定了固定上限 230，对比读数（文件名 + 2θ + 强度）
    必然被省略号裁掉。现在读数格**吃掉横带的剩余宽度**（行里 stretch=1），
    面板多宽就显示多宽、窄了压到 _COORD_MIN_W 才省略——一劳永逸。
    sizeHint 仍固定 = 槽宽（不随文本变）：悬停读数长短变化不会把右边的
    按钮挤着左右跳（宽度只由剩余空间决定，与文本无关）。
    """

    # 空态提示（2026-11-05）：以前悬停离开只 setText("")，读数格是一块
    # 带框的空白；现在空着时显示灰字提示。`text()` 仍返回空串（程序与
    # 测试读的是"有没有读数"，不是提示文案），只有实际显示的 QLabel
    # 文本带提示。
    PLACEHOLDER = "悬停曲线看坐标"

    def __init__(self, parent=None):
        super().__init__("", parent=parent)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.setMinimumWidth(_COORD_MIN_W)
        self._placeholder_on = None
        self._refresh()

    def sizeHint(self):
        return QSize(_COORD_SLOT_W, super().sizeHint().height())

    def minimumSizeHint(self):
        return QSize(_COORD_MIN_W, super().minimumSizeHint().height())

    def _set_placeholder(self, on: bool) -> None:
        """切换空态样式（灰字）；只在状态真的变了时重刷样式。"""
        if self._placeholder_on == on:
            return
        self._placeholder_on = on
        self.setProperty("coord_placeholder", on)
        style = self.style()
        style.unpolish(self)
        style.polish(self)

    def _refresh(self) -> None:
        if self._full:
            self._set_placeholder(False)
            super()._refresh()
            return
        self._set_placeholder(True)
        text = self.PLACEHOLDER
        if self.width() <= 0:
            QLabel.setText(self, text)
        else:
            QLabel.setText(self, self.fontMetrics().elidedText(
                text, self._mode, self.width()))

class _FocusElideLabel(_ElideLabel):
    """坞顶"编辑对象"那一行用的省略号标签：minimumSizeHint 封顶 160。

    封顶的来由（2026-10-07）：QLabel 的 minimumSizeHint 会按全文宽度要
    地方，而参数坞的最小宽度是照它量的——空态文案加了指路（31 字）之后，
    坞最小宽从 ~280 跳到 405，两条"最小宽 < 320"的测试当场红。它按设计
    会自己打省略号（坞拖宽自动多显示几个字，悬停看全），不需要全文宽度。
    2026-10-08 封顶机制上提为 _ElideLabel 的 min_cap 参数，本类保留
    原名额与 160 的取值。
    """

    def __init__(self, text: str = "", mode=Qt.ElideMiddle, parent=None):
        super().__init__(text, mode, parent, min_cap=160)

