"""用户背景照片（2026-12-18 阶段 3；2026-12-18 晚改为全窗玻璃照片）。

把用户选的一张照片作为整个窗口的背景：
  * 主窗口底层画**模糊**照片；工具栏、文件区、参数区、日志区、状态栏、
    底部横带、欢迎卡片、面板标题条等半透明磨砂（玻璃）透出它；
  * 中央 MDI 空工作区（欢迎页 / 面板周围）画**清晰**照片（同一窗口坐标
    裁切，和窗口底图对齐；面板/画布本体不铺照片）；
  * 不再有外缘 5 px 画框叠加（之前看起来像照片溢出/没封边）。
不铺进图表画布，也不影响保存的图片和 HTML 报告（仍论文白底）。

存储与回退：
  * 选图后复制到 `ui_state.json` 同目录，命名 `theme_background.<ext>`；
    设置存在 `ui_state.json` 的 `theme` 节：
      photo         文件名（空 = 不启用；只允许纯文件名，防路径穿越）
      photo_opacity 0..1（默认 0.80）
      photo_dim     0..1（默认 0.35）
      photo_blur    0..1（默认 0.45；0=最清晰，1=最朦胧）
  * 文件丢失 / 损坏 / 读不出来 → 自动回退纯色主题（MDI_BG），不抛错；
    外观对话框会提示失效原因；
  * `photo_theme`（默认 True）：界面配色跟随照片主色调——由
    `photo_theme.py` 从照片派生日/夜两套令牌并交给 `theme` 覆盖；
    关掉则只铺照片、界面回默认品牌蓝。
"""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QImage, QImageReader, QPainter, QPainterPath, QPixmap)
from PySide6.QtWidgets import QApplication, QWidget

from xrd_toolkit.gui import theme

_DEFAULT_OPACITY = 0.80
_DEFAULT_DIM = 0.35
_DEFAULT_BLUR = 0.45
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
    style = section.get("style")
    try:
        from xrd_toolkit.gui import theme_styles
        if not isinstance(style, str) or not theme_styles.is_style(style):
            style = "default"
    except Exception:                                  # noqa: BLE001
        style = "default"
    return {
        "photo": _clean_filename(section.get("photo")),
        "photo_opacity": _clamp01(section.get("photo_opacity"),
                                  _DEFAULT_OPACITY),
        "photo_dim": _clamp01(section.get("photo_dim"), _DEFAULT_DIM),
        "photo_blur": _clamp01(section.get("photo_blur"), _DEFAULT_BLUR),
        "photo_theme": photo_theme,
        "style": style,
    }


def save_settings(*, photo: str | None = None,
                  opacity: float | None = None,
                  dim: float | None = None,
                  blur: float | None = None,
                  photo_theme: bool | None = None,
                  style: str | None = None) -> None:
    """局部更新并写回 ui_state.json（失败静默，不挡界面）。"""
    update = {}
    if photo is not None:
        update["photo"] = _clean_filename(photo)
    if opacity is not None:
        update["photo_opacity"] = _clamp01(opacity, _DEFAULT_OPACITY)
    if dim is not None:
        update["photo_dim"] = _clamp01(dim, _DEFAULT_DIM)
    if blur is not None:
        update["photo_blur"] = _clamp01(blur, _DEFAULT_BLUR)
    if photo_theme is not None:
        update["photo_theme"] = bool(photo_theme)
    if style is not None:
        try:
            from xrd_toolkit.gui import theme_styles
            style = style if theme_styles.is_style(style) else "default"
        except Exception:                              # noqa: BLE001
            style = "default"
        update["style"] = style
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
    if pair is None and st.get("style", "default") != "default":
        try:
            from xrd_toolkit.gui import theme_styles
            pair = theme_styles.style_tokens(st["style"])
        except Exception:                              # noqa: BLE001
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
def _image_brightness(image: QImage) -> float:
    """照片平均明度（0..1，采样缩小到 32px 估算，不逐像素扫描大图）。"""
    if image is None or image.isNull():
        return 0.5
    small = image.scaled(32, 32).convertToFormat(QImage.Format.Format_RGB32)
    total = 0.0
    count = 0
    for y in range(small.height()):
        for x in range(small.width()):
            c = small.pixelColor(x, y)
            total += 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()
            count += 1
    return total / count if count else 0.5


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
    # 首次设置照片时按明暗给一套合适的初始质感参数（之后用户拖滑块
    # 的选择会保留；暗色夜景少压暗一点、柔化轻一点，亮图多压一点）。
    tune = {}
    if not old:
        bright = _image_brightness(image)
        if bright < 0.36:
            tune = {"opacity": 0.92, "dim": 0.18, "blur": 0.32}
        elif bright > 0.70:
            tune = {"opacity": 0.82, "dim": 0.30, "blur": 0.45}
        else:
            tune = {"opacity": 0.88, "dim": 0.26, "blur": 0.38}
    save_settings(photo=dest.name, photo_theme=True, **tune)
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


# ── 模糊助手 ────────────────────────────────────────────────────
def _blur_pixmap(pixmap: QPixmap, strength: float = _DEFAULT_BLUR) -> QPixmap:
    """把照片缩到小图做 3 轮均值模糊再放大：低成本毛玻璃底图。

    strength 0..1：0 = 原图（清晰），越大底图越小越朦胧；默认 0.45 用
    约 192px 底图（保留更多城市灯光/轮廓，不再糊成一团泥）。全窗（窗口
    底 + 中央工作区 + 玻璃面板）都用同一份模糊底图，避免清晰/模糊在
    框线处被切开。
    """
    if pixmap.isNull() or pixmap.width() <= 0 or pixmap.height() <= 0:
        return QPixmap()
    s = _clamp01(strength, _DEFAULT_BLUR)
    if s <= 0.0:
        return QPixmap(pixmap)
    base = max(16, int(round(420 - 330 * s)))   # 0.45 -> 271；1.0 -> 90
    w, h = pixmap.width(), pixmap.height()
    if w >= h:
        sw = base
        sh = max(1, int(round(h * base / w)))
    else:
        sh = base
        sw = max(1, int(round(w * base / h)))
    small = pixmap.scaled(sw, sh,
                          Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
    image = small.toImage().convertToFormat(QImage.Format.Format_RGB32)
    bpl = image.bytesPerLine()
    try:
        import numpy as np
        buf = np.frombuffer(image.constBits(), dtype=np.uint8,
                            count=bpl * sh)
        arr = buf.reshape(sh, bpl)[:, :sw * 4].reshape(sh, sw, 4)
        arr = arr.astype(np.float32).copy()
        for _ in range(3):
            pad = np.pad(arr, ((1, 1), (1, 1), (0, 0)), mode="edge")
            arr = (pad[:-2, :-2] + pad[:-2, 1:-1] + pad[:-2, 2:]
                   + pad[1:-1, :-2] + pad[1:-1, 1:-1] + pad[1:-1, 2:]
                   + pad[2:, :-2] + pad[2:, 1:-1] + pad[2:, 2:]) / 9.0
        out_arr = np.clip(arr, 0, 255).astype(np.uint8)
        out = QImage(out_arr.tobytes(), sw, sh, sw * 4,
                     QImage.Format.Format_RGB32).copy()
        return QPixmap.fromImage(out)
    except Exception:                                  # noqa: BLE001
        # 极端情况下退回「缩到 16px 再放大」的软糊效果
        tiny = pixmap.scaled(16, 16,
                             Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        return QPixmap.fromImage(tiny.toImage())


def _vivid_pixmap(pixmap: QPixmap, amount: float = 0.18) -> QPixmap:
    """轻微提高照片饱和度（约 +18%）：夜景灯光更透亮，灰片不会变脏。

    只做亮度保持的饱和度增强；纯色（测试用洋红等）保持原色不变。
    """
    if pixmap.isNull():
        return pixmap
    try:
        import numpy as np
        image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB32)
        w, h = image.width(), image.height()
        if w <= 0 or h <= 0:
            return pixmap
        bpl = image.bytesPerLine()
        buf = np.frombuffer(image.constBits(), dtype=np.uint8,
                            count=bpl * h).reshape(h, bpl)[:, :w * 4] \
            .reshape(h, w, 4).astype(np.float32)
        rgb = buf[:, :, :3]
        lum = (rgb[:, :, 0] * 0.2126 + rgb[:, :, 1] * 0.7152
               + rgb[:, :, 2] * 0.0722)[:, :, None]
        rgb = np.clip(lum + (rgb - lum) * (1.0 + float(amount)), 0, 255)
        buf[:, :, :3] = rgb
        out = QImage(buf.astype(np.uint8).tobytes(), w, h, w * 4,
                     QImage.Format.Format_RGB32).copy()
        return QPixmap.fromImage(out)
    except Exception:                                  # noqa: BLE001
        return pixmap


class PhotoBackdrop(QObject):
    """一个主窗口的背景照片：窗口模糊底 + 工作区清晰底 + 玻璃面板。"""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.mdi = getattr(window, "mdi", None)
        self._viewport = (self.mdi.viewport() if self.mdi is not None
                          else None)
        self._pixmap = QPixmap()
        self._blurred = QPixmap()
        self._image_key = None
        self._photo_failed_key = None
        self.opacity = _DEFAULT_OPACITY
        self.dim = _DEFAULT_DIM
        self.blur = _DEFAULT_BLUR
        # 空工作区/欢迎页：壁纸是主角（显示清晰/微调照片）；打开图或
        # 工作台后回到柔化照片，让纸面卡片和文字更稳。玻璃栏始终用
        # 柔化底图，保持毛玻璃质感。
        self.empty_mode = True
        self.active = False
        self.filename = ""
        self.style = "default"
        if self.mdi is not None and self._viewport is not None:
            self.mdi._backdrop_managed = True
            self._viewport.installEventFilter(self)
        window.installEventFilter(self)
        self.refresh()

    # 公开状态 ------------------------------------------------------
    def _cover_rect(self, pixmap: QPixmap, window_rect: QRect) -> QRectF:
        """照片在给定窗口矩形里按 cover 居中裁切后的源矩形。"""
        pw, ph = float(pixmap.width()), float(pixmap.height())
        rw, rh = float(window_rect.width()), float(window_rect.height())
        if pw <= 0 or ph <= 0 or rw <= 0 or rh <= 0:
            return QRectF()
        target_ratio = rw / rh
        src_ratio = pw / ph
        if src_ratio > target_ratio:
            sw = ph * target_ratio
            sh = ph
            sx, sy = (pw - sw) / 2.0, 0.0
        else:
            sw = pw
            sh = pw / target_ratio
            sx, sy = 0.0, (ph - sh) / 2.0
        return QRectF(sx, sy, sw, sh)

    def paint_region(self, painter: QPainter, rect: QRectF | QRect, *,
                     window_rect: QRect | None = None,
                     offset: QPoint | None = None,
                     blurred: bool = False,
                     vivid: bool | None = None,
                     base_color: str | None = None,
                     opacity: float | None = None,
                     dim: float | None = None) -> None:
        """画照片区域：按窗口坐标取同一次 cover 裁切的对应子矩形。

        这样窗口模糊底、MDI 清晰区、玻璃卡片/面板标题条都是同一张照片
        的同一位置，不会各画各的造成错位/溢出。
        """
        if rect.isEmpty():
            return
        base = base_color or theme.tokens()["BG"]
        op = self.opacity if opacity is None else opacity
        dm = self.dim if dim is None else dim
        painter.save()
        painter.fillRect(rect, QColor(base))
        if blurred:
            if vivid is None:
                vivid = self.empty_mode
            if vivid and not self._pixmap.isNull():
                # 空态主壁纸：直接用增强后的清晰照片（玻璃栏仍传 vivid=False）
                pm = self._pixmap
            elif not self._blurred.isNull():
                pm = self._blurred
            else:
                pm = self._pixmap
        else:
            pm = self._pixmap
        if not pm.isNull() and op > 0.0:
            win_rect = window_rect if window_rect is not None else QRect(rect)
            off = offset if offset is not None else QPoint(0, 0)
            full = self._cover_rect(pm, win_rect)
            wr, wh = win_rect.width(), win_rect.height()
            if not full.isEmpty() and wr > 0 and wh > 0:
                sx = full.width() / wr
                sy = full.height() / wh
                sub = QRectF(full.x() + off.x() * sx,
                             full.y() + off.y() * sy,
                             rect.width() * sx,
                             rect.height() * sy)
                painter.setRenderHint(
                    QPainter.RenderHint.SmoothPixmapTransform, True)
                painter.setOpacity(op)
                painter.drawPixmap(QRectF(rect), pm, sub)
                painter.setOpacity(1.0)
            if dm > 0.0:
                overlay = QColor(10, 11, 13)
                overlay.setAlpha(int(round(
                    max(0.0, min(1.0, dm * op)) * 255)))
                painter.fillRect(rect, overlay)
        painter.restore()

    def paint_photo(self, painter: QPainter, rect: QRectF | QRect, *,
                    base_color: str | None = None,
                    opacity: float | None = None,
                    dim: float | None = None) -> None:
        """兼容旧接口：区域局部 cover 画清晰照片（不模糊）。"""
        self.paint_region(painter, rect, base_color=base_color,
                          opacity=opacity, dim=dim, blurred=False)

    def paint_window_background(self, painter: QPainter, rect: QRect) -> bool:
        """主窗口底层：整窗模糊照片（未启用返回 False）。"""
        if not self.active:
            return False
        self.paint_region(
            painter, rect, window_rect=rect, offset=QPoint(0, 0),
            blurred=True, vivid=self.empty_mode,
            base_color=theme.tokens()["BG"])
        return True

    def paint_frosted_widget(self, painter: QPainter, widget,
                             rect: QRectF | QRect, *, tint_hex: str,
                             tint_alpha: float = 0.72,
                             radius: float = 0.0) -> bool:
        """给叠在清晰工作区上的控件（欢迎卡/面板标题条）画毛玻璃底。"""
        if not self.active:
            return False
        try:
            off = widget.mapTo(self.window, rect.topLeft())
            win_rect = self.window.rect()
        except RuntimeError:
            return False
        painter.save()
        if radius > 0.0:
            path = QPainterPath()
            path.addRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5),
                                radius, radius)
            painter.setClipPath(path)
        self.paint_region(
            painter, rect, window_rect=win_rect, offset=off, blurred=True,
            vivid=False, base_color=theme.tokens()["BG"])
        overlay = QColor(tint_hex)
        overlay.setAlpha(int(round(
            max(0.0, min(1.0, tint_alpha)) * 255)))
        painter.fillRect(rect, overlay)
        painter.restore()
        return True

    # 刷新 ----------------------------------------------------------
    def _reload_pixmap(self) -> None:
        st = load_settings()
        self.filename = st["photo"]
        self.style = st["style"]
        self.opacity = st["photo_opacity"]
        self.dim = st["photo_dim"]
        self.blur = st["photo_blur"]
        path = stored_path(self.filename)
        photo_key = None
        if path is not None:
            try:
                stat = path.stat()
                if path.is_file():
                    photo_key = ("photo", str(path), stat.st_mtime_ns,
                                 stat.st_size)
            except OSError:
                photo_key = None
        if photo_key is not None and photo_key == self._photo_failed_key:
            photo_key = None       # 已知坏图：别再每次重读，直接走风格回退
        key = None
        source = None
        if photo_key is not None:
            key = ("photo", photo_key, round(self.blur, 3))
            source = "photo"
        elif self.style != "default":
            mode = theme.effective_mode()
            key = ("style", self.style, mode, round(self.blur, 3))
            source = "style"
        if key == self._image_key:
            return
        self._image_key = key
        self._pixmap = QPixmap()
        self._blurred = QPixmap()
        if key is None:
            return
        pm = QPixmap()
        if source == "photo" and path is not None:
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid() and max(size.width(),
                                      size.height()) > _MAX_SOURCE_SIDE:
                scale = _MAX_SOURCE_SIDE / float(
                    max(size.width(), size.height()))
                from PySide6.QtCore import QSize
                reader.setScaledSize(QSize(max(1, int(size.width() * scale)),
                                           max(1, int(size.height() * scale))))
            image = reader.read()
            if not image.isNull():
                pm = _vivid_pixmap(QPixmap.fromImage(image))
                self._photo_failed_key = None
            else:
                self._photo_failed_key = photo_key
        if pm.isNull() and self.style != "default":
            # 照片损坏/缺失时回退到内置主题风格的渐变背景
            try:
                from xrd_toolkit.gui import theme_styles
                pm = theme_styles.style_pixmap(
                    self.style, theme.effective_mode())
            except Exception:                          # noqa: BLE001
                pm = QPixmap()
        if not pm.isNull():
            self._pixmap = pm
            self._blurred = _blur_pixmap(pm, self.blur)

    def set_empty_mode(self, empty: bool) -> None:
        """空工作区（壁纸为主） vs 有图/工作台（内容为主）切换壁纸柔化。"""
        empty = bool(empty)
        if empty == self.empty_mode:
            return
        self.empty_mode = empty
        try:
            self.update_workspace()
            self.window.update()
            for child in self.window.findChildren(QWidget):
                if getattr(child, "_frosted", False):
                    child.update()
        except RuntimeError:
            pass

    def refresh(self) -> None:
        """重读设置/图片，重画工作区与窗口底图（换主题/改滑块时调用）。"""
        try:
            self._reload_pixmap()
            self.active = not self._pixmap.isNull()
            self.update_workspace()
            self.window.update()
            try:
                for child in self.window.findChildren(QWidget):
                    if getattr(child, "_frosted", False):
                        child.update()
            except RuntimeError:
                pass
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
                off = viewport.mapTo(self.window, QPoint(0, 0))
                # 中央工作区与窗口底图用同一份柔焦壁纸（2026-12-31）：
                # 不再在边框内放清晰照片、框外放模糊照片——那会让同
                # 一张壁纸被框线割开。工作台/图面板用纸面卡片浮在上面。
                self.paint_region(
                    painter, QRectF(0, 0, size.width(), size.height()),
                    window_rect=self.window.rect(), offset=off,
                    blurred=True, vivid=self.empty_mode,
                    base_color=tokens["MDI_BG"])
            finally:
                painter.end()
            self.mdi.setBackground(QBrush(pm))
            viewport.update()
        except RuntimeError:
            pass

    def eventFilter(self, obj, event):                # noqa: N802
        et = event.type()
        try:
            if obj is self.window:
                if et in (QEvent.Type.Resize, QEvent.Type.Show,
                          QEvent.Type.WindowStateChange):
                    self.update_workspace()
                    self.window.update()
            elif self._viewport is not None and obj is self._viewport:
                if et in (QEvent.Type.Resize, QEvent.Type.Show,
                          QEvent.Type.Move):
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
