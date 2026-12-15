"""Toggleable multi-tab reference viewer panel for textbooks (PDF) and reference images with zoom."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMargins, QPointF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .core import ASSETS
from .preview import ImagePreview, PreviewView
from .style import CANVAS

REFERENCE_IMAGE_EXTENSIONS = {".svg", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
REFERENCE_PDF_EXTENSIONS = {".pdf"}
REFERENCE_EXTENSIONS = REFERENCE_IMAGE_EXTENSIONS | REFERENCE_PDF_EXTENSIONS


def _icon(name: str) -> QIcon:
    return QIcon(str(ASSETS / "icons" / f"{name}.svg"))


class ReferenceTab(QWidget):
    """Single opened PDF or reference image tab with independent page & zoom state."""

    pageChanged = Signal(int)
    zoomChanged = Signal(str)

    def __init__(self, path: Path, canvas_color: str = CANVAS, initial_zoom: str = "幅に合わせる", parent=None):
        super().__init__(parent)
        self.setObjectName("preview")
        self.path = path.resolve()
        self.mode: str | None = None
        self.detail: str = ""
        self.zoom_label: str = initial_zoom
        self._canvas_color = canvas_color
        self._current_page = 1
        self._pdf_buffer: QBuffer | None = None
        self.pdf: QPdfDocument | None = None
        self.pdf_view: PreviewView | None = None
        self.image_view: ImagePreview | None = None

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

    def load(self) -> tuple[bool, str]:
        suffix = self.path.suffix.lower()
        if suffix in REFERENCE_PDF_EXTENSIONS:
            return self._load_pdf()
        if suffix in REFERENCE_IMAGE_EXTENSIONS:
            return self._load_image()
        return False, f"未対応の資料形式です: {self.path.name}"

    def _load_pdf(self) -> tuple[bool, str]:
        try:
            data = self.path.read_bytes()
        except OSError as exc:
            return False, str(exc)

        pdf = QPdfDocument(self)
        buf = QBuffer(self)
        buf.setData(QByteArray(data))
        buf.open(QIODevice.ReadOnly)
        pdf.load(buf)
        if pdf.error() != QPdfDocument.Error.None_:
            pdf.close()
            buf.close()
            buf.deleteLater()
            pdf.deleteLater()
            return False, f"PDF を読み込めませんでした: {self.path.name}"

        view = PreviewView()
        view.setPageMode(QPdfView.PageMode.MultiPage)
        view.setDocumentMargins(QMargins(20, 16, 20, 16))
        view.setPageSpacing(12)
        view.setDocument(pdf)
        view.zoomRequested.connect(self.zoom)
        view.pageNavigator().currentPageChanged.connect(self._on_navigator_page_changed)

        self.pdf = pdf
        self._pdf_buffer = buf
        self.pdf_view = view
        self.mode = "pdf"
        self._current_page = 1
        count = max(1, pdf.pageCount())
        self.detail = f"{count} ページ"
        self._layout.addWidget(view)
        self.set_canvas_color(self._canvas_color)
        self.set_zoom(self.zoom_label)
        return True, self.detail

    def _load_image(self) -> tuple[bool, str]:
        view = ImagePreview(self)
        view.set_canvas_color(self._canvas_color)
        view.zoomRequested.connect(self.zoom)
        ok, detail = view.load_file(self.path)
        if not ok:
            view.deleteLater()
            return False, detail

        self.image_view = view
        self.mode = "image"
        self.detail = detail
        self._layout.addWidget(view)
        self.set_zoom(self.zoom_label)
        return True, detail

    def set_canvas_color(self, color: str):
        self._canvas_color = color
        if self.pdf_view is not None:
            self.pdf_view.setStyleSheet(f"QPdfView {{ border: none; background: {color}; }}")
            palette = self.pdf_view.palette()
            palette.setColor(QPalette.Dark, QColor(color))
            self.pdf_view.setPalette(palette)
        if self.image_view is not None:
            self.image_view.set_canvas_color(color)

    def page_count(self) -> int:
        if self.mode == "pdf" and self.pdf is not None:
            return self.pdf.pageCount()
        return 0

    def current_page(self) -> int:
        return self._current_page

    def go_to_page(self, page_1based: int) -> int:
        if self.mode != "pdf" or self.pdf is None or self.pdf_view is None or not self.pdf.pageCount():
            return 1
        clamped = max(1, min(self.pdf.pageCount(), int(page_1based)))
        self._current_page = clamped
        self.pdf_view.pageNavigator().jump(clamped - 1, QPointF())
        return clamped

    def _on_navigator_page_changed(self, page_index: int):
        if self.mode == "pdf" and self.pdf is not None and 0 <= page_index < self.pdf.pageCount():
            self._current_page = page_index + 1
            self.pageChanged.emit(self._current_page)

    def zoom(self, factor: float) -> str:
        if self.mode == "image" and self.image_view is not None and self.image_view.has_image():
            scale = self.image_view.zoom(factor)
            self.zoom_label = f"{scale:.0%}"
            self.zoomChanged.emit(self.zoom_label)
            return self.zoom_label
        if self.mode == "pdf" and self.pdf_view is not None and self.pdf is not None:
            mode = self.pdf_view.zoomMode()
            value = self.pdf_view.zoomFactor()
            if mode != QPdfView.ZoomMode.Custom and self.pdf.pageCount():
                size = self.pdf.pagePointSize(0)
                scale = self.pdf_view.logicalDpiY() / 72
                value = (self.pdf_view.viewport().width() - 40) / max(1.0, size.width() * scale)
                if mode == QPdfView.ZoomMode.FitInView:
                    value = min(value, (self.pdf_view.viewport().height() - 36) / max(1.0, size.height() * scale))
            self.pdf_view.setZoomMode(QPdfView.ZoomMode.Custom)
            self.pdf_view.setZoomFactor(max(0.2, min(5.0, value * factor)))
            self.zoom_label = f"{self.pdf_view.zoomFactor():.0%}"
            self.zoomChanged.emit(self.zoom_label)
            return self.zoom_label
        return self.zoom_label

    def set_zoom(self, choice: str) -> str:
        if choice == "幅に合わせる":
            if self.pdf_view is not None:
                self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
            if self.image_view is not None:
                self.image_view.set_zoom_mode(choice)
        elif choice == "ページ全体":
            if self.pdf_view is not None:
                self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitInView)
            if self.image_view is not None:
                self.image_view.set_zoom_mode(choice)
        elif choice.endswith("%"):
            try:
                factor = max(0.2, min(5.0, int(choice[:-1]) / 100.0))
            except ValueError:
                return self.zoom_label
            if self.pdf_view is not None:
                self.pdf_view.setZoomMode(QPdfView.ZoomMode.Custom)
                self.pdf_view.setZoomFactor(factor)
            if self.image_view is not None:
                if choice == "100%":
                    self.image_view.set_zoom_mode("100%")
                else:
                    self.image_view.set_zoom_factor(factor)
        else:
            return self.zoom_label
        self.zoom_label = choice
        self.zoomChanged.emit(self.zoom_label)
        return self.zoom_label

    def cleanup(self):
        if self.pdf is not None:
            self.pdf.close()
        if self._pdf_buffer is not None:
            self._pdf_buffer.close()
            self._pdf_buffer.deleteLater()
            self._pdf_buffer = None
        if self.image_view is not None:
            self.image_view.clear()


class ReferencePanel(QWidget):
    """Multi-tab independent PDF/image reference viewer for textbooks and handouts."""

    fileLoaded = Signal(str)
    tabsChanged = Signal(list, int)
    statusMessage = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("preview")
        self.setAcceptDrops(True)
        self.default_dir: Path | None = None
        self._canvas_color = CANVAS
        self._default_zoom = "幅に合わせる"
        self._syncing_page = False
        self._empty_pdf = QPdfDocument(self)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Slim control bar for the active tab
        bar_widget = QWidget(self)
        bar_widget.setObjectName("paneHead")
        bar_widget.setFixedHeight(34)
        bar = QHBoxLayout(bar_widget)
        bar.setContentsMargins(8, 0, 8, 0)
        bar.setSpacing(4)

        self.open_btn = QToolButton(bar_widget)
        self.open_btn.setIcon(_icon("folder-open"))
        self.open_btn.setIconSize(QSize(15, 15))
        self.open_btn.setToolTip("資料ファイルをタブで開く (PDF・画像)")
        self.open_btn.clicked.connect(self.open_dialog)
        bar.addWidget(self.open_btn)

        self.file_label = QLabel("未選択", bar_widget)
        self.file_label.setObjectName("sub")
        self.file_label.setTextFormat(Qt.PlainText)
        bar.addWidget(self.file_label, 1)

        # PDF page navigation controls
        self.page_nav = QWidget(bar_widget)
        nav_layout = QHBoxLayout(self.page_nav)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(2)
        self.prev_page_btn = QToolButton(self.page_nav)
        self.prev_page_btn.setText("◀")
        self.prev_page_btn.setToolTip("前のページ")
        self.prev_page_btn.clicked.connect(lambda: self.step_page(-1))
        nav_layout.addWidget(self.prev_page_btn)

        self.page_spin = QSpinBox(self.page_nav)
        self.page_spin.setMinimum(1)
        self.page_spin.setMaximum(1)
        self.page_spin.setFixedWidth(54)
        self.page_spin.valueChanged.connect(self._on_page_spin_changed)
        nav_layout.addWidget(self.page_spin)

        self.page_total_label = QLabel("/ 1", self.page_nav)
        self.page_total_label.setObjectName("sub")
        nav_layout.addWidget(self.page_total_label)

        self.next_page_btn = QToolButton(self.page_nav)
        self.next_page_btn.setText("▶")
        self.next_page_btn.setToolTip("次のページ")
        self.next_page_btn.clicked.connect(lambda: self.step_page(1))
        nav_layout.addWidget(self.next_page_btn)
        self.page_nav.hide()
        bar.addWidget(self.page_nav)

        # Zoom controls
        self.zoom_out_btn = QToolButton(bar_widget)
        self.zoom_out_btn.setIcon(_icon("minus"))
        self.zoom_out_btn.setIconSize(QSize(15, 15))
        self.zoom_out_btn.setToolTip("縮小")
        self.zoom_out_btn.clicked.connect(lambda: self.zoom(1 / 1.15))
        bar.addWidget(self.zoom_out_btn)

        self.zoom_btn = QToolButton(bar_widget)
        self.zoom_btn.setText(self._default_zoom)
        self.zoom_btn.setPopupMode(QToolButton.InstantPopup)
        zoom_menu = QMenu(self.zoom_btn)
        for choice in ("幅に合わせる", "ページ全体", "50%", "75%", "100%", "125%", "150%", "200%"):
            zoom_menu.addAction(choice, lambda c=choice: self.set_zoom(c))
        self.zoom_btn.setMenu(zoom_menu)
        bar.addWidget(self.zoom_btn)

        self.zoom_in_btn = QToolButton(bar_widget)
        self.zoom_in_btn.setIcon(_icon("plus"))
        self.zoom_in_btn.setIconSize(QSize(15, 15))
        self.zoom_in_btn.setToolTip("拡大")
        self.zoom_in_btn.clicked.connect(lambda: self.zoom(1.15))
        bar.addWidget(self.zoom_in_btn)

        self.clear_btn = QToolButton(bar_widget)
        self.clear_btn.setText("×")
        self.clear_btn.setToolTip("すべての資料タブを閉じる")
        self.clear_btn.clicked.connect(self.clear)
        bar.addWidget(self.clear_btn)
        outer.addWidget(bar_widget)

        # Content stack: 0 = empty placeholder, 1 = multi-tab widget
        self.stack = QStackedWidget(self)
        outer.addWidget(self.stack, 1)

        empty = QWidget(self.stack)
        empty.setObjectName("preview")
        el = QVBoxLayout(empty)
        el.addStretch()
        hint = QLabel(
            "教科書 PDF や参考画像を複数タブで開いて切り替えられます\n"
            "（ドラッグ＆ドロップまたは下のボタンから追加できます）",
            empty,
        )
        hint.setObjectName("sub")
        hint.setAlignment(Qt.AlignCenter)
        hint.setWordWrap(True)
        el.addWidget(hint)
        open_cta = QPushButton("資料ファイルを開く…", empty)
        open_cta.clicked.connect(self.open_dialog)
        el.addWidget(open_cta, 0, Qt.AlignCenter)
        el.addStretch()
        self.stack.addWidget(empty)

        self.tabs = QTabWidget(self.stack)
        self.tabs.setObjectName("referenceTabs")
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.ElideMiddle)
        self.tabs.currentChanged.connect(self._on_current_tab_changed)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.tabBar().tabMoved.connect(lambda *_: self._emit_tabs_changed())
        self.tabs.tabBar().setContextMenuPolicy(Qt.CustomContextMenu)
        self.tabs.tabBar().customContextMenuRequested.connect(self._tab_context_menu)

        self.add_tab_btn = QToolButton(self.tabs)
        self.add_tab_btn.setIcon(_icon("plus"))
        self.add_tab_btn.setIconSize(QSize(14, 14))
        self.add_tab_btn.setToolTip("新しいタブで資料を開く")
        self.add_tab_btn.clicked.connect(self.open_dialog)
        self.tabs.setCornerWidget(self.add_tab_btn, Qt.TopRightCorner)
        self.stack.addWidget(self.tabs)

    @property
    def path(self) -> Path | None:
        tab = self.current_tab()
        return tab.path if tab is not None else None

    @property
    def mode(self) -> str | None:
        tab = self.current_tab()
        return tab.mode if tab is not None else None

    @property
    def pdf(self) -> QPdfDocument:
        tab = self.current_tab()
        if tab is not None and tab.pdf is not None:
            return tab.pdf
        return self._empty_pdf

    @property
    def pdf_view(self) -> PreviewView | None:
        tab = self.current_tab()
        return tab.pdf_view if tab is not None else None

    @property
    def image_view(self) -> ImagePreview | None:
        tab = self.current_tab()
        return tab.image_view if tab is not None else None

    def current_tab(self) -> ReferenceTab | None:
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, ReferenceTab) else None

    def tab_at(self, index: int) -> ReferenceTab | None:
        widget = self.tabs.widget(index)
        return widget if isinstance(widget, ReferenceTab) else None

    def tab_count(self) -> int:
        return self.tabs.count()

    def open_paths(self) -> list[Path]:
        paths: list[Path] = []
        for i in range(self.tabs.count()):
            tab = self.tab_at(i)
            if tab is not None:
                paths.append(tab.path)
        return paths

    def _find_tab_by_path(self, target: Path) -> int:
        for i in range(self.tabs.count()):
            tab = self.tab_at(i)
            if tab is not None and tab.path == target:
                return i
        return -1

    def _refresh_tab_titles(self):
        tabs = [tab for i in range(self.tabs.count()) if (tab := self.tab_at(i)) is not None]
        counts = Counter(tab.path.name for tab in tabs)
        for i, tab in enumerate(tabs):
            if counts[tab.path.name] > 1 and tab.path.parent.name:
                title = f"{tab.path.parent.name}/{tab.path.name}"
            else:
                title = tab.path.name
            self.tabs.setTabText(i, title)
            self.tabs.setTabToolTip(i, f"{tab.path} ({tab.detail})" if tab.detail else str(tab.path))

    def _sync_controls_to_current(self):
        tab = self.current_tab()
        if tab is None:
            self.page_nav.hide()
            self.file_label.setText("未選択")
            self.file_label.setToolTip("")
            self.zoom_btn.setText(self._default_zoom)
            self.stack.setCurrentIndex(0)
            return

        self.stack.setCurrentIndex(1)
        self.file_label.setText(tab.path.name)
        self.file_label.setToolTip(f"{tab.path} ({tab.detail})" if tab.detail else str(tab.path))
        self.zoom_btn.setText(tab.zoom_label)
        if tab.mode == "pdf":
            count = max(1, tab.page_count())
            self._syncing_page = True
            self.page_spin.setRange(1, count)
            self.page_spin.setValue(min(tab.current_page(), count))
            self.page_total_label.setText(f"/ {count}")
            self._syncing_page = False
            self.page_nav.show()
        else:
            self.page_nav.hide()

    def _emit_tabs_changed(self):
        paths = [str(p) for p in self.open_paths()]
        idx = self.tabs.currentIndex() if paths else -1
        active = paths[idx] if 0 <= idx < len(paths) else ""
        self.fileLoaded.emit(active)
        self.tabsChanged.emit(paths, idx)

    def _on_current_tab_changed(self, _index: int):
        self._sync_controls_to_current()
        self._emit_tabs_changed()

    def _on_tab_page_changed(self, tab: ReferenceTab, page_1based: int):
        if tab is self.current_tab():
            self._syncing_page = True
            self.page_spin.setValue(page_1based)
            self._syncing_page = False

    def _on_tab_zoom_changed(self, tab: ReferenceTab, zoom_label: str):
        if tab is self.current_tab():
            self.zoom_btn.setText(zoom_label)

    def _tab_context_menu(self, pos):
        index = self.tabs.tabBar().tabAt(pos)
        if index < 0:
            return
        menu = QMenu(self)
        menu.addAction("このタブを閉じる", lambda: self.close_tab(index))
        if self.tabs.count() > 1:
            menu.addAction("他のタブをすべて閉じる", lambda: self.close_other_tabs(index))
        menu.addSeparator()
        menu.addAction("すべてのタブを閉じる", self.clear)
        menu.exec(self.tabs.tabBar().mapToGlobal(pos))

    def set_canvas_color(self, color: str):
        self._canvas_color = color
        for i in range(self.tabs.count()):
            tab = self.tab_at(i)
            if tab is not None:
                tab.set_canvas_color(color)

    def open_dialog(self):
        cur = self.path
        start_dir = str(cur.parent if cur else (self.default_dir or Path.home()))
        filters = "資料ファイル (*.pdf *.svg *.png *.jpg *.jpeg *.gif *.bmp *.webp);;PDF (*.pdf);;画像 (*.svg *.png *.jpg *.jpeg *.gif *.bmp *.webp)"
        selected, _ = QFileDialog.getOpenFileNames(self, "資料ファイルを開く", start_dir, filters)
        if selected:
            self.load_files([Path(p) for p in selected])

    def load_file(self, path: Path | str) -> bool:
        target = Path(path).resolve()
        if not target.is_file():
            self.statusMessage.emit(f"資料ファイルが見つかりません: {target.name}")
            return False

        existing = self._find_tab_by_path(target)
        if existing >= 0:
            self.tabs.setCurrentIndex(existing)
            self.stack.setCurrentIndex(1)
            self.statusMessage.emit(f"資料タブを切り替えました: {target.name}")
            return True

        tab = ReferenceTab(target, canvas_color=self._canvas_color, initial_zoom=self._default_zoom, parent=self.tabs)
        ok, detail = tab.load()
        if not ok:
            tab.cleanup()
            tab.deleteLater()
            self.statusMessage.emit(detail)
            return False

        tab.pageChanged.connect(lambda page, t=tab: self._on_tab_page_changed(t, page))
        tab.zoomChanged.connect(lambda label, t=tab: self._on_tab_zoom_changed(t, label))

        self.tabs.blockSignals(True)
        index = self.tabs.addTab(tab, target.name)
        self.tabs.setCurrentIndex(index)
        self.tabs.blockSignals(False)
        self._refresh_tab_titles()
        self._sync_controls_to_current()
        self._emit_tabs_changed()
        self.statusMessage.emit(f"資料を開きました: {target.name} ({detail})")
        return True

    def load_files(self, paths: list[Path | str], active_index: int | None = None) -> int:
        loaded = 0
        for item in paths:
            if self.load_file(item):
                loaded += 1
        if active_index is not None and 0 <= active_index < self.tabs.count():
            self.tabs.setCurrentIndex(active_index)
        return loaded

    def close_tab(self, index: int):
        if not 0 <= index < self.tabs.count():
            return
        tab = self.tab_at(index)
        self.tabs.blockSignals(True)
        self.tabs.removeTab(index)
        self.tabs.blockSignals(False)
        if tab is not None:
            tab.cleanup()
            tab.deleteLater()
        self._refresh_tab_titles()
        self._sync_controls_to_current()
        self._emit_tabs_changed()

    def close_other_tabs(self, keep_index: int):
        if not 0 <= keep_index < self.tabs.count():
            return
        keep_tab = self.tab_at(keep_index)
        self.tabs.blockSignals(True)
        for i in range(self.tabs.count() - 1, -1, -1):
            tab = self.tab_at(i)
            if tab is keep_tab:
                continue
            self.tabs.removeTab(i)
            if tab is not None:
                tab.cleanup()
                tab.deleteLater()
        self.tabs.setCurrentIndex(0)
        self.tabs.blockSignals(False)
        self._refresh_tab_titles()
        self._sync_controls_to_current()
        self._emit_tabs_changed()

    def clear(self):
        self.tabs.blockSignals(True)
        while self.tabs.count():
            tab = self.tab_at(0)
            self.tabs.removeTab(0)
            if tab is not None:
                tab.cleanup()
                tab.deleteLater()
        self.tabs.blockSignals(False)
        self._sync_controls_to_current()
        self._emit_tabs_changed()

    def go_to_page(self, page_1based: int):
        tab = self.current_tab()
        if tab is None or tab.mode != "pdf" or not tab.page_count():
            return
        clamped = tab.go_to_page(page_1based)
        self._syncing_page = True
        self.page_spin.setValue(clamped)
        self._syncing_page = False

    def step_page(self, delta: int):
        tab = self.current_tab()
        if tab is not None and tab.mode == "pdf":
            self.go_to_page(self.page_spin.value() + delta)

    def _on_page_spin_changed(self, value: int):
        tab = self.current_tab()
        if not self._syncing_page and tab is not None and tab.mode == "pdf":
            tab.go_to_page(value)

    def zoom(self, factor: float):
        tab = self.current_tab()
        if tab is None:
            return
        label = tab.zoom(factor)
        self.zoom_btn.setText(label)

    def set_zoom(self, choice: str):
        self._default_zoom = choice
        tab = self.current_tab()
        if tab is not None:
            label = tab.set_zoom(choice)
            self.zoom_btn.setText(label)
        else:
            self.zoom_btn.setText(choice)

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in REFERENCE_EXTENSIONS:
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event):
        mime = event.mimeData()
        if mime.hasUrls():
            candidates = [
                Path(url.toLocalFile())
                for url in mime.urls()
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in REFERENCE_EXTENSIONS
            ]
            if candidates:
                self.load_files(candidates)
                event.acceptProposedAction()
                return
        super().dropEvent(event)
