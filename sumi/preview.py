from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImageReader, QMovie, QPainter, QPixmap
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea


class PreviewView(QPdfView):
    sourceRequested = Signal(int)
    zoomRequested = Signal(float)

    def __init__(self):
        super().__init__()
        self.source_map = self.marker = None
        self.layout_key = None
        self.page_rects = []
        self.dpi_scale = QGuiApplication.primaryScreen().logicalDotsPerInch() / 72
        # A preview click must resolve before any focus-loss save reformats the source.
        self.setFocusPolicy(Qt.TabFocus)

    def set_source_map(self, source_map):
        self.source_map = source_map
        self.marker = self.layout_key = None
        self.viewport().update()

    def page_layout(self):
        """Page rectangles in QPdfView's scrollable multi-page layout, in logical pixels."""
        viewport = self.viewport().size()
        margins = self.documentMargins()
        spacing = self.pageSpacing()
        mode = self.zoomMode()
        key = (viewport, margins, spacing, mode, self.zoomFactor(), self.document().pageCount())
        if key == self.layout_key:
            return self.page_rects
        self.layout_key = key
        available = QSize(viewport.width() - margins.left() - margins.right(), viewport.height() - spacing)
        sizes = []
        for page in range(self.document().pageCount()):
            points = self.document().pagePointSize(page)
            if mode == self.ZoomMode.Custom:
                size = (points * (self.dpi_scale * self.zoomFactor())).toSize()
            else:
                size = (points * self.dpi_scale).toSize()
                if mode == self.ZoomMode.FitToWidth:
                    size *= available.width() / max(1, size.width())
                else:
                    size = size.scaled(available, Qt.KeepAspectRatio)
            sizes.append(size)
        width = max((s.width() for s in sizes), default=0) + margins.left() + margins.right()
        width = max(width, viewport.width())
        y = margins.top()
        self.page_rects = []
        for size in sizes:
            self.page_rects.append(QRectF((width - size.width()) // 2, y, size.width(), size.height()))
            y += size.height() + spacing
        return self.page_rects

    def scroll_offset(self):
        return QPointF(self.horizontalScrollBar().value(), self.verticalScrollBar().value())

    def viewport_rect(self, glyph):
        page = self.page_layout()[glyph.page]
        points = self.document().pagePointSize(glyph.page)
        sx, sy = page.width() / points.width(), page.height() / points.height()
        rect = QRectF(glyph.left * sx, glyph.top * sy,
                      (glyph.right - glyph.left) * sx, (glyph.bottom - glyph.top) * sy)
        return rect.translated(page.topLeft() - self.scroll_offset())

    def follow(self, position):
        if self.source_map is None:
            return
        self.marker = self.source_map.at_source(position)
        if self.marker is not None:
            rect = self.viewport_rect(self.marker)
            for bar, start, end, extent in (
                (self.verticalScrollBar(), rect.top(), rect.bottom(), self.viewport().height()),
                (self.horizontalScrollBar(), rect.left(), rect.right(), self.viewport().width()),
            ):
                if start < 0 or end > extent:
                    bar.setValue(bar.value() + round((start + end - extent) / 2))
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.marker is not None:
            rect = self.viewport_rect(self.marker)
            painter = QPainter(self.viewport())
            painter.fillRect(rect, QColor(55, 116, 93, 50))
            painter.fillRect(QRectF(rect.left(), rect.top(), 1.5, rect.height()), QColor("#39745b"))
            painter.end()

    def mouseReleaseEvent(self, event):
        if self.source_map is not None and event.button() == Qt.LeftButton and not event.modifiers():
            pos = event.position() + self.scroll_offset()
            for index, rect in enumerate(self.page_layout()):
                if rect.contains(pos) and not rect.isEmpty():
                    size = self.document().pagePointSize(index)
                    glyph = self.source_map.at_point(index,
                        (pos.x() - rect.x()) * size.width() / rect.width(),
                        (pos.y() - rect.y()) * size.height() / rect.height())
                    if glyph is not None:
                        self.sourceRequested.emit(glyph.offset)
                        event.accept()
                        return
                    break
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self.zoomRequested.emit(1.15 if delta > 0 else 1 / 1.15)
                event.accept()
                return
        super().wheelEvent(event)


class ImagePreview(QScrollArea):
    """Scrollable image viewer for SVG, raster images, and animated GIFs."""

    zoomRequested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setAlignment(Qt.AlignCenter)
        self.setFrameShape(QFrame.NoFrame)
        self.label = QLabel()
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setStyleSheet("background: transparent;")
        self.setWidget(self.label)
        self._pixmap = None
        self._svg = None
        self._movie = None
        self._movie_buffer = None
        self._natural_size = QSize()
        self._zoom_mode = "ページ全体"
        self._zoom_factor = 1.0

    def set_canvas_color(self, color: str):
        self.setStyleSheet(f"QScrollArea {{ border: none; background: {color}; }}")
        self.viewport().setStyleSheet(f"background: {color};")

    def clear(self):
        if self._movie is not None:
            self._movie.stop()
            self._movie.deleteLater()
            self._movie = None
        if self._movie_buffer is not None:
            self._movie_buffer.close()
            self._movie_buffer.deleteLater()
            self._movie_buffer = None
        self._pixmap = None
        self._svg = None
        self._natural_size = QSize()
        self.label.clear()

    def has_image(self) -> bool:
        return not self._natural_size.isEmpty()

    def load_file(self, path) -> tuple[bool, str]:
        self.clear()
        try:
            data = path.read_bytes()
        except OSError as exc:
            return False, str(exc)

        suffix = path.suffix.lower()
        if suffix == ".svg":
            renderer = QSvgRenderer(QByteArray(data))
            if not renderer.isValid():
                return False, "SVG ファイルを読み込めませんでした。"
            size = renderer.defaultSize()
            if size.isEmpty():
                size = QSize(640, 480)
            self._svg = renderer
            self._natural_size = size
            self._render()
            return True, f"{size.width()} × {size.height()} px"

        if suffix == ".gif":
            buf = QBuffer(self)
            buf.setData(QByteArray(data))
            buf.open(QIODevice.ReadOnly)
            movie = QMovie(buf, b"gif", self)
            if movie.isValid() and movie.frameCount() > 1:
                movie.jumpToFrame(0)
                size = movie.currentImage().size()
                if not size.isEmpty():
                    self._movie = movie
                    self._movie_buffer = buf
                    self._natural_size = size
                    self.label.setMovie(movie)
                    self._render()
                    movie.start()
                    return True, f"{size.width()} × {size.height()} px"
            buf.close()
            buf.deleteLater()
            movie.deleteLater()

        buf = QBuffer()
        buf.setData(QByteArray(data))
        buf.open(QIODevice.ReadOnly)
        reader = QImageReader(buf)
        reader.setAutoTransform(True)
        image = reader.read()
        buf.close()
        if image.isNull():
            return False, f"画像ファイルを読み込めませんでした: {reader.errorString() or path.name}"
        self._pixmap = QPixmap.fromImage(image)
        self._natural_size = self._pixmap.size()
        self._render()
        return True, f"{self._natural_size.width()} × {self._natural_size.height()} px"

    def _effective_scale(self) -> float:
        if self._natural_size.isEmpty():
            return 1.0
        if self._zoom_mode == "100%":
            return 1.0
        if self._zoom_mode == "Custom":
            return self._zoom_factor
        avail_w = max(40, self.viewport().width() - 48)
        avail_h = max(40, self.viewport().height() - 40)
        sx = avail_w / max(1, self._natural_size.width())
        if self._zoom_mode == "幅に合わせる":
            return min(sx, 4.0)
        sy = avail_h / max(1, self._natural_size.height())
        return min(sx, sy, 4.0)

    def set_zoom_mode(self, choice: str):
        self._zoom_mode = choice
        if choice == "100%":
            self._zoom_factor = 1.0
        self._render()

    def set_zoom_factor(self, factor: float) -> float:
        self._zoom_mode = "Custom"
        self._zoom_factor = max(0.1, min(8.0, float(factor)))
        self._render()
        return self._zoom_factor

    def zoom(self, factor: float) -> float:
        return self.set_zoom_factor(self._effective_scale() * factor)

    def _render(self):
        if self._natural_size.isEmpty():
            return
        scale = self._effective_scale()
        target = QSize(
            max(1, round(self._natural_size.width() * scale)),
            max(1, round(self._natural_size.height() * scale)),
        )
        if self._svg is not None:
            dpr = self.devicePixelRatioF() or 1.0
            pix = QPixmap(max(1, round(target.width() * dpr)), max(1, round(target.height() * dpr)))
            pix.setDevicePixelRatio(dpr)
            pix.fill(Qt.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            self._svg.render(painter, QRectF(0, 0, target.width(), target.height()))
            painter.end()
            self.label.setPixmap(pix)
            self.label.resize(target)
        elif self._movie is not None:
            self._movie.setScaledSize(target)
            self.label.resize(target)
        elif self._pixmap is not None:
            scaled = self._pixmap.scaled(target, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.label.setPixmap(scaled)
            self.label.resize(scaled.size())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._zoom_mode in ("幅に合わせる", "ページ全体"):
            self._render()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self.zoomRequested.emit(1.15 if delta > 0 else 1 / 1.15)
                event.accept()
                return
        super().wheelEvent(event)


