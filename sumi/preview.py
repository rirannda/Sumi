from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtPdfWidgets import QPdfView


class PreviewView(QPdfView):
    sourceRequested = Signal(int)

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
