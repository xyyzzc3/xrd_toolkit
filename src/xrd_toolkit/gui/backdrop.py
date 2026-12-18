"""用户背景照片（2026-12-18 阶段 3）。

把用户选的一张照片作为界面背景，铺两处：
  * 空工作区 / 欢迎页（QMdiArea 的 viewport 背景；有面板时露在面板周围）；
  * 主窗口外缘（5 px 画框：上/下/左/右最外圈；鼠标穿透，不挡按钮）。
不铺进图表画布，也不影响保存的图片和 HTML 报告（那些仍由
simulation.plot_style 的论文白底接管）。

存储与回退：
  * 选图后复制到 `ui_state.json` 同目录，命名 `theme_background.<ext>`；
    设置存在 `ui_state.json` 的 `theme` 节：
      photo         文件名（空 = 不启用；只允许纯文件名，防路径穿越）
      photo_opacity 0..1（默认 0.80）
      photo_dim     0..1（默认 0.35）
  * 文件丢失 / 损坏 / 读不出来 → 自动回退纯色主题（MDI_BG），不抛错；
    外观对话框会提示失效原因；
  * `photo_theme`（默认 True）：界面配色跟随照片主色调——由
    `photo_theme.py` 从照片派生日/夜两套令牌并交给 `theme` 覆盖；
    关掉则只铺照片、界面回默认品牌蓝。
"""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QRect, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QImageReader, QPainter, QPixmap, QRegion)
from PySide6.QtWidgets import QApplication, QWidget

from xrd_toolkit.gui import theme

FRAME_PX = 5              # 主窗口外缘画框厚度（px）
_DEFAULT_OPACITY = 0.80
_DEFAULT_DIM = 0.35
_ALLOWED_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}
_STORED_PREFIX = "theme_background"
_MAX_SOURCE_SIDE = 4096   # 超大原图加载前限一下长边，防吃内存


# ── 设置读写 ────────────────────────────────────────────────────
def _store_dir() -> Path:
    """照片副本与 ui_state.json 同目录（测试把 STATE_PATH 指到临时目录）。"""
    from xrd_toolkit.gui import ui_state
    return Path(ui_state.STATE_PATH).expanduser().parent


def _clean_filename(value) -> str:
    """只接受纯文件名（不带目录）；空/非法 → 空串。"""
    if not isinstance(value, str):
        return ""
    name = value.strip()
    if not name or name in (".", ".."):
        return ""
    if Path(name).name != name or "/" in name or "\\" in name:
        return ""
    return name


def _clamp01(value, default: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num:                                    # NaN
        return default
    return max(0.0, min(1.0, num))


def load_settings() -> dict:
    """读 theme 节的背景照片设置（缺失/损坏回默认，不抛错）。"""
    section = {}
    try:
        from xrd_toolkit.gui import ui_state
        raw = ui_state.load_state().get("theme")
        if isinstance(raw, dict):
            section = raw
    except Exception:                                  # noqa: BLE001
        section = {}
    raw_theme = section.get("photo_theme", True)
    photo_theme = raw_theme if isinstance(raw_theme, bool) else True
    return {
        "photo": _clean_filename(section.get("photo")),
        "photo_opacity": _clamp01(section.get("photo_opacity"),
                                  _DEFAULT_OPACITY),
        "photo_dim": _clamp01(section.get("photo_dim"), _DEFAULT_DIM),
        "photo_theme": photo_theme,
    }


def save_settings(*, photo: str | None = None,
                  opacity: float | None = None,
                  dim: float | None = None,
                  photo_theme: bool | None = None) -> None:
    """局部更新并写回 ui_state.json（失败静默，不挡界面）。"""
    update = {}
    if photo is not None:
        update["photo"] = _clean_filename(photo)
    if opacity is not None:
        update["photo_opacity"] = _clamp01(opacity, _DEFAULT_OPACITY)
    if dim is not None:
        update["photo_dim"] = _clamp01(dim, _DEFAULT_DIM)
    if photo_theme is not None:
        update["photo_theme"] = bool(photo_theme)
    if not update:
        return
    try:
        from xrd_toolkit.gui import ui_state
        ui_state.update_section("theme", update)
    except Exception:                                  # noqa: BLE001
        pass


def stored_path(filename: str | None = None) -> Path | None:
    name = _clean_filename(filename) if filename is not None else \
        load_settings()["photo"]
    if not name:
        return None
    return _store_dir() / name


def path_is_valid_image(path: Path) -> bool:
    """文件存在且 Qt 能解码出非空图像。"""
    if not path.is_file():
        return False
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    if not reader.canRead():
        return False
    image = reader.read()
    return not image.isNull()


def photo_state() -> dict:
    """给外观对话框用的状态：路径/是否启用/是否失效。"""
    st = load_settings()
    path = stored_path(st["photo"])
    valid = path_is_valid_image(path) if path is not None else False
    return {
        **st,
        "path": path,
        "exists": bool(path is not None and path.is_file()),
        "valid": valid,
        "active": bool(path is not None and valid),
    }


# ── 照片派生配色同步 ──────────────────────────────────────────
def sync_photo_tokens() -> bool:
    """按当前设置把照片派生配色交给 theme（不主动重刷界面）。

    返回覆盖令牌是否变化。照片无效/未启用/开关关闭 → 清除覆盖回默认。
    """
    from xrd_toolkit.gui import theme
    st = load_settings()
    path = stored_path(st["photo"])
    pair = None
    if st["photo"] and st["photo_theme"] and path is not None:
        if path.is_file():
            try:
                from xrd_toolkit.gui import photo_theme
                pair = photo_theme.tokens_for_file(path)
            except Exception:                          # noqa: BLE001
                pair = None
    if pair is None:
        return theme.set_photo_tokens(None, None)
    return theme.set_photo_tokens(pair["light"], pair["dark"])


def notify_photo_changed() -> None:
    """照片或「配色跟随照片」开关变了：整窗重套主题（即时生效）。"""
    from xrd_toolkit.gui import theme
    app = QApplication.instance()
    if app is None:
        sync_photo_tokens()
        return
    try:
        theme.apply_theme(app, theme.effective_mode())
    except Exception:                                  # noqa: BLE001
        sync_photo_tokens()


def set_theme_follow_photo(enabled: bool) -> None:
    """开关「界面配色跟随照片」并即时生效。"""
    save_settings(photo_theme=bool(enabled))
    notify_photo_changed()


# ── 选图 / 清除 ────────────────────────────────────────────────
def install_photo(source: str | Path) -> tuple[bool, str]:
    """校验并复制用户照片到用户目录；成功返回 (True, 说明)。"""
    src = Path(source).expanduser()
    if not src.is_file():
        return False, "找不到这张图片文件"
    ext = src.suffix.lower()
    if ext not in _ALLOWED_EXTS:
        return False, ("不支持的图片格式（支持 PNG / JPG / BMP / WebP / "
                       "TIF）")
    reader = QImageReader(str(src))
    reader.setAutoTransform(True)
    if not reader.canRead():
        return False, f"这张图片无法读取：{src.name}"
    image = reader.read()
    if image.isNull():
        return False, (f"这张图片无法读取：{src.name}"
                       + (f"（{reader.errorString()}）"
                          if reader.errorString() else ""))
    dest_dir = _store_dir()
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{_STORED_PREFIX}{ext}"
        same = False
        try:
            same = src.resolve() == dest.resolve()
        except OSError:
            same = False
        if not same:
            shutil.copyfile(src, dest)
    except OSError as err:
        return False, f"复制图片到用户目录失败：{err}"
    old = load_settings()["photo"]
    if old and old != dest.name:
        old_path = dest_dir / old
        if (old_path.is_file()
                and old_path.name.startswith(_STORED_PREFIX)):
            try:
                old_path.unlink()
            except OSError:
                pass
    save_settings(photo=dest.name, photo_theme=True)
    notify_photo_changed()
    return True, f"已设置背景照片（已复制到用户目录：{dest.name}）"


def clear_photo() -> None:
    """清除背景照片（删掉用户目录里的副本，回纯色主题）。"""
    old = load_settings()["photo"]
    if old:
        old_path = _store_dir() / old
        if (old_path.is_file()
                and old_path.name.startswith(_STORED_PREFIX)):
            try:
                old_path.unlink()
            except OSError:
                pass
    save_settings(photo="")
    notify_photo_changed()


# ── 单窗口背景控制器 ──────────────────────────────────────────
class _PhotoFrame(QWidget):
    """主窗口外缘画框：只画最外圈 FRAME_PX 像素，鼠标穿透。"""

    def __init__(self, parent, controller: "PhotoBackdrop"):
        super().__init__(parent)
        self._controller = controller
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                          True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setObjectName("photo_frame")

    def paintEvent(self, event):                      # noqa: N802
        bd = self._controller
        if not bd.active:
            return
        rect = self.rect()
        t = bd.frame_thickness(rect)
        if t <= 0:
            return
        inner = rect.adjusted(t, t, -t, -t)
        region = QRegion(rect) - QRegion(inner)
        painter = QPainter(self)
        try:
            painter.setClipRegion(region)
            bd.paint_photo(painter, rect,
                           base_color=theme.tokens()["BG"])
        finally:
            painter.end()


class PhotoBackdrop(QObject):
    """一个主窗口的背景照片：MDI 工作区背景 + 外缘画框。"""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.mdi = getattr(window, "mdi", None)
        self._viewport = (self.mdi.viewport() if self.mdi is not None
                          else None)
        self._pixmap = QPixmap()
        self._image_key = None
        self.opacity = _DEFAULT_OPACITY
        self.dim = _DEFAULT_DIM
        self.active = False
        self.filename = ""
        self.frame = _PhotoFrame(window, self)
        self.frame.setGeometry(window.rect())
        self.frame.hide()
        if self.mdi is not None and self._viewport is not None:
            self.mdi._backdrop_managed = True
            self._viewport.installEventFilter(self)
        window.installEventFilter(self)
        self.refresh()

    # 公开状态 ------------------------------------------------------
    def frame_thickness(self, rect: QRect | None = None) -> int:
        rect = rect or self.frame.rect()
        return max(0, min(FRAME_PX, rect.width() // 4, rect.height() // 4))

    def paint_photo(self, painter: QPainter, rect: QRectF | QRect, *,
                    base_color: str | None = None,
                    opacity: float | None = None,
                    dim: float | None = None) -> None:
        """按 cover 裁切铺照片 + 透明度 + 压暗（只负责 rect 区域）。"""
        if rect.isEmpty():
            return
        base = base_color or theme.tokens()["BG"]
        op = self.opacity if opacity is None else opacity
        dm = self.dim if dim is None else dim
        painter.save()
        painter.fillRect(rect, QColor(base))
        if not self._pixmap.isNull() and op > 0.0:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,
                                  True)
            painter.setOpacity(op)
            pw, ph = self._pixmap.width(), self._pixmap.height()
            rw, rh = float(rect.width()), float(rect.height())
            if pw > 0 and ph > 0 and rw > 0 and rh > 0:
                target_ratio = rw / rh
                src_ratio = pw / ph
                if src_ratio > target_ratio:
                    src_w = max(1, int(round(ph * target_ratio)))
                    sx, sy, sw, sh = (pw - src_w) // 2, 0, src_w, ph
                else:
                    src_h = max(1, int(round(pw / target_ratio)))
                    sx, sy, sw, sh = 0, (ph - src_h) // 2, pw, src_h
                painter.drawPixmap(QRectF(rect), self._pixmap,
                                   QRectF(sx, sy, sw, sh))
            painter.setOpacity(1.0)
            if dm > 0.0:
                overlay = QColor(10, 11, 13)
                overlay.setAlpha(int(round(
                    max(0.0, min(1.0, dm * op)) * 255)))
                painter.fillRect(rect, overlay)
        painter.restore()

    # 刷新 ----------------------------------------------------------
    def _reload_pixmap(self) -> None:
        st = load_settings()
        self.filename = st["photo"]
        self.opacity = st["photo_opacity"]
        self.dim = st["photo_dim"]
        path = stored_path(self.filename)
        key = None
        if path is not None:
            try:
                stat = path.stat()
                if path.is_file():
                    key = (str(path), stat.st_mtime_ns, stat.st_size)
            except OSError:
                key = None
        if key == self._image_key:
            return
        self._image_key = key
        self._pixmap = QPixmap()
        if key is None or path is None:
            return
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid() and max(size.width(), size.height()) > _MAX_SOURCE_SIDE:
            scale = _MAX_SOURCE_SIDE / float(max(size.width(), size.height()))
            from PySide6.QtCore import QSize
            reader.setScaledSize(QSize(max(1, int(size.width() * scale)),
                                       max(1, int(size.height() * scale))))
        image = reader.read()
        if not image.isNull():
            self._pixmap = QPixmap.fromImage(image)

    def refresh(self) -> None:
        """重读设置/图片，重画 MDI 背景与外缘画框（换主题/改滑块时调用）。"""
        try:
            self._reload_pixmap()
            self.active = not self._pixmap.isNull()
            self.update_workspace()
            self.update_frame()
        except RuntimeError:
            pass          # 窗口/控件已销毁

    def update_workspace(self) -> None:
        if self.mdi is None:
            return
        try:
            viewport = self.mdi.viewport()
            tokens = theme.tokens()
            if not self.active:
                self.mdi.setBackground(
                    QBrush(QColor(tokens["MDI_BG"])))
                viewport.update()
                return
            size = viewport.size()
            if size.width() <= 0 or size.height() <= 0:
                return
            dpr = float(viewport.devicePixelRatioF()
                        if hasattr(viewport, "devicePixelRatioF") else 1.0)
            dpr = dpr if dpr > 0 else 1.0
            pm = QPixmap(max(1, int(round(size.width() * dpr))),
                         max(1, int(round(size.height() * dpr))))
            pm.setDevicePixelRatio(dpr)
            painter = QPainter(pm)
            try:
                self.paint_photo(
                    painter, QRectF(0, 0, size.width(), size.height()),
                    base_color=tokens["MDI_BG"])
            finally:
                painter.end()
            self.mdi.setBackground(QBrush(pm))
            viewport.update()
        except RuntimeError:
            pass

    def update_frame(self) -> None:
        try:
            rect = self.window.rect()
            self.frame.setGeometry(rect)
            if self.active and self.frame_thickness(rect) > 0:
                self.frame.show()
                self.frame.raise_()
                self.frame.update()
            else:
                self.frame.hide()
        except RuntimeError:
            pass

    def eventFilter(self, obj, event):                # noqa: N802
        et = event.type()
        try:
            if obj is self.window:
                if et in (QEvent.Type.Resize, QEvent.Type.Show,
                          QEvent.Type.WindowStateChange):
                    self.update_frame()
                    if et == QEvent.Type.Resize:
                        self.update_workspace()
            elif self._viewport is not None and obj is self._viewport:
                if et in (QEvent.Type.Resize, QEvent.Type.Show):
                    self.update_workspace()
        except RuntimeError:
            return False
        return False


def attach_backdrop(window) -> PhotoBackdrop:
    """给主窗口挂背景照片控制器（create_window 收尾时调用）。"""
    return PhotoBackdrop(window)


def controllers(app=None) -> list:
    app = app or QApplication.instance()
    if app is None:
        return []
    out = []
    try:
        for w in app.allWidgets():
            bd = getattr(w, "_photo_backdrop", None)
            if isinstance(bd, PhotoBackdrop):
                out.append(bd)
    except RuntimeError:
        pass
    return out


def refresh_all(app=None) -> None:
    """设置变了以后刷新所有窗口（一般一个主窗口；测试里可能多个）。"""
    for bd in controllers(app):
        bd.refresh()
