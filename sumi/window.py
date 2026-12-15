from __future__ import annotations

from contextlib import contextmanager
from datetime import date
import json
import os
import re
import shutil
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import (Qt, QBuffer, QByteArray, QDate, QIODevice, QMimeData, QSettings, QSize, QMargins,
                            QTimer, QStandardPaths, QUrl)
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QIcon, QPalette, QKeySequence, QShortcut, QTextCursor
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDateEdit, QDockWidget, QFileDialog,
    QFileIconProvider, QFileSystemModel, QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLabel, QListWidget,
    QListWidgetItem, QLineEdit, QMainWindow, QMenu, QMenuBar, QMessageBox, QPlainTextEdit, QPushButton,
    QStackedWidget, QTabWidget, QToolButton, QTreeView, QVBoxLayout, QWidget)

from .core import ASSETS, Formatter, atomic_write, copy_entry, install_highlighter, math_span, move_entry, new_source
from .dialogs import DEFAULTS, EquationDialog, SettingsDialog, TableDialog, ThemeDialog
from .editor import Editor
from .find_replace import FindReplaceBar
from .git_panel import GitPanel
from .jobs import RenderQueue
from .notes import (PERIODS, create_note, format_note_commit_message, infer_note_metadata,
                    jst_today, load_presets, note_paths)
from .preview import ImagePreview, PreviewView
from .reference_panel import REFERENCE_EXTENSIONS, ReferencePanel
from .style import CANVAS, PAPERS, THEMES, apply_theme, make_font
from .project import DEFAULT_SHORTCUTS, project_preferences, validate_shortcuts
from .tables import table_span
from .desktop_entry_dialog import DesktopEntryDialog
from .update_dialog import UpdateDialog
from .sketch.dialog import SketchDialog
from .sketch.pen_buttons import PenButtons
from .sketch.preferences import Preferences
from .sketch.storage import image_target


def note_filename(directory, day=None):
    prefix = (day or date.today()).isoformat()
    index = 1
    while (directory / f"{prefix}-{index:02d}.typ").exists():
        index += 1
    return f"{prefix}-{index:02d}.typ"


def icon(name):
    return QIcon(str(ASSETS / "icons" / (name + ".svg")))


def row(name, height, margin=8):
    widget = QWidget()
    widget.setObjectName(name)
    widget.setFixedHeight(height)
    layout = QHBoxLayout(widget)
    layout.setContentsMargins(margin, 0, margin, 0)
    layout.setSpacing(5)
    return widget, layout


def pane(name):
    widget = QWidget()
    widget.setObjectName(name)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    return widget, layout


def label(text, role=""):
    item = QLabel(text)
    item.setObjectName(role)
    item.setTextFormat(Qt.PlainText)
    return item


def tool(layout, name, title, callback, caption=""):
    btn = QToolButton()
    btn.setIcon(icon(name))
    btn.setIconSize(QSize(17, 17))
    btn.setAccessibleName(title)
    btn.setToolTip(title)
    if caption:
        btn.setText(caption)
        btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    btn.clicked.connect(lambda checked=False: callback())
    layout.addWidget(btn)
    return btn


def divider(layout):
    line = QFrame()
    line.setObjectName("divider")
    line.setFixedSize(1, 20)
    layout.addSpacing(4)
    layout.addWidget(line)
    layout.addSpacing(4)


IMAGE_EXTENSIONS = {".svg", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
PDF_EXTENSIONS = {".pdf"}


class FileIcons(QFileIconProvider):
    def icon(self, item):
        if hasattr(item, "isDir"):
            if item.isDir():
                return icon("folder")
            suffix = ("." + item.suffix().lower()) if item.suffix() else ""
            return icon("image" if suffix in IMAGE_EXTENSIONS or suffix in PDF_EXTENSIONS else "file-text")
        return super().icon(item)


class Window(QMainWindow):
    def __init__(self, initial=None):
        super().__init__()
        self.setWindowTitle("Sumi — Typst Editor")
        self.setWindowIcon(QIcon(str(ASSETS / "mark.svg")))
        self.settings = QSettings("Sumi", "TypstEditor")
        if not self.settings.contains("appearance/dark-default"):
            if self.settings.value("prefs/paper") == "生成り":
                self.settings.remove("prefs/paper")
            self.settings.setValue("appearance/dark-default", True)
        self.prefs = {k: self.settings.value("prefs/" + k, v, type=type(v)) for k, v in DEFAULTS.items()}
        self.prefs["shortcuts"] = self._load_shortcuts()
        self.global_prefs = {**self.prefs, "shortcuts": dict(self.prefs["shortcuts"])}
        self.overrides = {}
        self.path = self.root = self.original = self.formatter = None
        self.file_mode = None
        self.loading = self.saving = self.editing_dialog = self.deferred_save = False
        self.pdf_data = b""
        self.pdf_buffer = None
        self.latest = None
        self.exports = {}
        self.queue = RenderQueue(self, map_source=True)
        self.queue.done.connect(self.rendered)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.compile)
        self.outline_timer = QTimer(self, singleShot=True, interval=180)
        self.outline_timer.timeout.connect(self.outline_update)
        self.build()
        self.open_pen_button = ""
        self.editor_buttons = PenButtons(self.editor.viewport(), self.pen_open_action)
        self.apply_prefs()
        self.resize(1340, 840)
        if geometry := self.settings.value("geometry"):
            self.restoreGeometry(geometry)
        if dock_state := self.settings.value("dock_state"):
            self.restoreState(dock_state)
        saved_refs = self._load_reference_files()
        if saved_refs:
            active_idx = self.settings.value("reference/active_index", -1, type=int)
            self.reference_panel.load_files(saved_refs, active_index=active_idx)
        start = Path(initial).resolve() if initial else None
        last = self.settings.value("root", "")
        if not start and last and Path(last).is_dir():
            last_file = Path(self.settings.value("file", ""))
            start = last_file if last_file.is_file() and last_file.is_relative_to(Path(last)) else Path(last)
        if not start or not start.exists():
            start = Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)) / "Field Notes"
            if not start.exists():
                start.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(ASSETS / "example", start)
        root = Path(last) if not initial and last and start.is_relative_to(Path(last)) else start if start.is_dir() else start.parent
        self.set_project(root, start if start.is_file() else None)
        QApplication.instance().applicationStateChanged.connect(self.app_state)

    def _make_dock(self, title: str, object_name: str, widget: QWidget) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(object_name)
        dock.setFeatures(
            QDockWidget.DockWidgetMovable
            | QDockWidget.DockWidgetClosable
            | QDockWidget.DockWidgetFloatable
        )
        dock.setAllowedAreas(Qt.AllDockWidgetAreas)
        dock.setWidget(widget)
        return dock

    def build(self):
        self.zen_mode = False
        self._zen_dock_state: dict[QDockWidget, bool] = {}
        self.setDockOptions(
            QMainWindow.AnimatedDocks
            | QMainWindow.AllowNestedDocks
            | QMainWindow.AllowTabbedDocks
            | QMainWindow.GroupedDragging
        )
        self.setTabPosition(Qt.AllDockWidgetAreas, QTabWidget.North)

        top_wrap, top_layout = pane("base")
        self.top_bar, band = row("top", 44, 12)
        top_layout.addWidget(self.top_bar)
        mark = QLabel()
        mark.setPixmap(self.windowIcon().pixmap(22, 22))
        band.addWidget(mark)
        band.addWidget(label("Sumi", "brand"))
        band.addSpacing(10)
        self.menu = QMenuBar()
        self.menu.setNativeMenuBar(False)
        band.addWidget(self.menu, 0, Qt.AlignVCenter)
        divider(band)
        for glyph, title, fn in [
            ("save", "保存 (Ctrl+S)", self.save),
            ("undo-2", "元に戻す", lambda: self.editor.undo()),
            ("redo-2", "やり直す", lambda: self.editor.redo()),
        ]:
            tool(band, glyph, title, fn)
        divider(band)
        for glyph, title, fn in [
            ("heading-1", "見出しを挿入", self.heading),
            ("sigma", "数式エディター (Alt+M)", self.math),
            ("table-2", "表を作成 (Alt+T)", self.table),
            ("image", "画像を挿入", self.image_file),
            ("pencil", "手書き図を挿入 (Alt+D)", self.sketch),
        ]:
            tool(band, glyph, title, fn)
        band.addStretch()
        self.reference_btn = tool(band, "book-open", "資料ビューアー (Ctrl+Shift+R)", self.toggle_reference_pane)
        tool(band, "play", "コンパイル (F5)", self.compile)
        tool(band, "settings", "環境設定 (Ctrl+,)", self.preferences)
        self.update_btn = tool(band, "refresh-cw", "更新を確認", self.check_updates, caption="更新を確認")
        self.zen_btn = QPushButton("Zen")
        self.zen_btn.setObjectName("ghost")
        self.zen_btn.setToolTip("Zen モード (F11)")
        self.zen_btn.clicked.connect(self.toggle_zen_mode)
        band.addWidget(self.zen_btn)
        export = QPushButton("PDF 書き出し")
        export.setObjectName("export")
        export.clicked.connect(self.export_pdf)
        band.addWidget(export)

        self.zen_bar, zbar = row("zenBar", 28, 16)
        self.zen_filename = label("ソース", "sub")
        zbar.addWidget(self.zen_filename)
        zbar.addStretch()
        zen_preview = QPushButton("プレビュー")
        zen_preview.setObjectName("ghost")
        zen_preview.clicked.connect(self.toggle_preview_pane)
        zbar.addWidget(zen_preview)
        zen_ref = QPushButton("資料")
        zen_ref.setObjectName("ghost")
        zen_ref.clicked.connect(self.toggle_reference_pane)
        zbar.addWidget(zen_ref)
        zen_exit = QPushButton("Zen 終了 (F11)")
        zen_exit.setObjectName("ghost")
        zen_exit.clicked.connect(lambda: self.set_zen_mode(False))
        zbar.addWidget(zen_exit)
        self.zen_bar.hide()
        top_layout.addWidget(self.zen_bar)
        self.setMenuWidget(top_wrap)

        # Central editor pane
        middle, mid = pane("base")
        self.setCentralWidget(middle)
        self.editor_head, h = row("paneHead", 34, 10)
        tool(h, "panel-left", "エクスプローラーを切り替え", self.toggle_side)
        self.filename = label("ソース", "section")
        h.addWidget(self.filename, 1)
        self.save_state = label("", "sub")
        h.addWidget(self.save_state)
        mid.addWidget(self.editor_head)
        self.editor = Editor()
        self.editor.setObjectName("source")
        self.find_bar = FindReplaceBar(self.editor, middle)
        self.find_bar.statusMessage.connect(lambda msg: self.info.setText(msg))
        mid.addWidget(self.find_bar)
        mid.addWidget(self.editor, 1)
        self.editor.textChanged.connect(self.changed)
        self.editor.cursorPositionChanged.connect(self.cursor_update)
        self.editor.imagePasted.connect(self.paste_image)
        self.editor.editMath.connect(lambda: self.math(edit=True))
        self.editor.editSketch.connect(lambda: self.sketch(edit=True))
        self.editor.sketch_target = self.sketch_target
        self.editor.editTable.connect(lambda: self.table(edit=True))
        self.editor.lostFocus.connect(self.blur_save)

        # Explorer dock
        explorer_page, exp = pane("side")
        explorer_page.setMinimumWidth(180)
        project, h = row("projectHead", 32, 10)
        tool(h, "folder-open", "プロジェクトを切り替え", self.open_folder)
        self.project_name = label("", "section")
        h.addWidget(self.project_name, 1)
        tool(h, "file-plus", "ファイルを作成", self.new_file)
        exp.addWidget(project)
        self.model = QFileSystemModel(self)
        self.icon_provider = FileIcons()
        self.model.setIconProvider(self.icon_provider)
        self.tree = QTreeView()
        self.tree.setModel(self.model)
        self.tree.setHeaderHidden(True)
        for col in range(1, 4):
            self.tree.hideColumn(col)
        self.tree.setIndentation(14)
        self.tree.clicked.connect(self.tree_click)
        self.tree.activated.connect(self.tree_click)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.tree_menu)
        self._tree_clipboard: tuple[str, Path] | None = None
        for seq, fn in [
            (QKeySequence.Copy, self.copy_selected_tree_path),
            (QKeySequence.Cut, self.cut_selected_tree_path),
            (QKeySequence.Paste, self.paste_into_selected_tree_dir),
            ("Ctrl+D", self.duplicate_selected_tree_path),
            ("F2", self.rename_selected_tree_path),
            (QKeySequence.Delete, self.delete_selected_tree_path),
        ]:
            shortcut = QShortcut(QKeySequence(seq), self.tree)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(fn)
        exp.addWidget(self.tree, 1)
        self.explorer_dock = self._make_dock("エクスプローラー", "dock_explorer", explorer_page)
        self.sidebar = self.explorer_dock

        # Outline dock
        self.outline = QListWidget()
        self.outline.itemClicked.connect(self.jump_heading)
        self.outline_dock = self._make_dock("アウトライン", "dock_outline", self.outline)

        # Git dock
        self.git_panel = GitPanel(self)
        self.git_panel.noteCommitFillRequested.connect(self.fill_note_commit_message)
        self.git_panel.statusMessage.connect(lambda msg: self.info.setText(msg))
        self.git_dock = self._make_dock("Git", "dock_git", self.git_panel)
        self.git_dock.visibilityChanged.connect(lambda visible: self.git_panel.refresh() if visible else None)

        # Preview dock
        preview_widget, prev = pane("preview")
        self.preview_head, h = row("paneHead", 34, 10)
        tool(h, "eye", "プレビューを更新", self.compile)
        h.addWidget(label("プレビュー", "section"))
        h.addStretch()
        tool(h, "minus", "縮小", lambda: self.zoom(1 / 1.15))
        self.zoom_btn = QToolButton()
        self.zoom_btn.setText("幅に合わせる")
        self.zoom_btn.clicked.connect(lambda: self.set_zoom("幅に合わせる"))
        h.addWidget(self.zoom_btn)
        tool(h, "plus", "拡大", lambda: self.zoom(1.15))
        prev.addWidget(self.preview_head)
        self.pdf = QPdfDocument(self)
        self.view = PreviewView()
        self.view.sourceRequested.connect(self.jump_to_source)
        self.view.zoomRequested.connect(self.zoom)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setDocumentMargins(QMargins(24, 20, 24, 20))
        self.view.setPageSpacing(14)
        self.view.setStyleSheet(f"QPdfView {{border: none; background: {CANVAS};}}")
        palette = self.view.palette()
        palette.setColor(QPalette.Dark, QColor(CANVAS))
        self.view.setPalette(palette)
        self.view.setDocument(self.pdf)
        self.image_preview = ImagePreview(self)
        self.image_preview.set_canvas_color(CANVAS)
        self.image_preview.zoomRequested.connect(self.zoom)
        self.preview_stack = QStackedWidget()
        self.preview_stack.addWidget(self.view)
        self.preview_stack.addWidget(self.image_preview)
        prev.addWidget(self.preview_stack, 1)
        self.error = QPlainTextEdit()
        self.error.setReadOnly(True)
        self.error.setMaximumHeight(125)
        self.error.setObjectName("error")
        self.error.hide()
        prev.addWidget(self.error)
        self.preview_dock = self._make_dock("プレビュー", "dock_preview", preview_widget)
        self.preview_pane = self.preview_dock

        # Reference material viewer dock (textbooks, PDFs, reference images)
        self.reference_panel = ReferencePanel(self)
        self.reference_panel.statusMessage.connect(lambda msg: self.info.setText(msg))
        self.reference_panel.tabsChanged.connect(self._save_reference_tabs)
        self.reference_dock = self._make_dock("資料ビューアー", "dock_reference", self.reference_panel)

        self.all_docks = [
            self.explorer_dock,
            self.git_dock,
            self.outline_dock,
            self.preview_dock,
            self.reference_dock,
        ]
        self.reset_layout()

        self.info = label("準備中", "sub")
        self.position = label("", "sub")
        self.pages = label("", "sub")
        self.statusBar().addWidget(self.info, 1)
        for widget in (self.position, self.pages):
            self.statusBar().addPermanentWidget(widget)
        self.menus()

    def reset_layout(self):
        for dock in self.all_docks:
            dock.setFloating(False)
            self.removeDockWidget(dock)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.explorer_dock)
        self.splitDockWidget(self.explorer_dock, self.outline_dock, Qt.Vertical)
        self.tabifyDockWidget(self.explorer_dock, self.git_dock)
        self.addDockWidget(Qt.RightDockWidgetArea, self.preview_dock)
        self.splitDockWidget(self.preview_dock, self.reference_dock, Qt.Vertical)
        self.explorer_dock.show()
        self.git_dock.show()
        self.outline_dock.show()
        self.preview_dock.show()
        self.reference_dock.hide()
        self.explorer_dock.raise_()
        self.resizeDocks([self.explorer_dock, self.preview_dock], [220, 560], Qt.Horizontal)
        self.resizeDocks([self.explorer_dock, self.outline_dock], [480, 240], Qt.Vertical)

    def _load_shortcuts(self):
        try:
            raw = json.loads(self.settings.value("prefs/shortcuts", "{}"))
        except (TypeError, ValueError):
            raw = {}
        valid, _ = validate_shortcuts(raw)
        return DEFAULT_SHORTCUTS | valid

    def _merged_prefs(self):
        merged = self.global_prefs | self.overrides
        merged["shortcuts"] = (
            DEFAULT_SHORTCUTS
            | self.global_prefs.get("shortcuts", {})
            | self.overrides.get("shortcuts", {})
        )
        return merged

    def menus(self):
        self.theme_actions = {}
        self.menu_actions = {}
        groups = {
            "ファイル": [
                ("new_file", "新規ファイル…", self.new_file),
                ("open_file", "ファイルを開く…", self.open_file),
                ("open_folder", "フォルダーを開く…", self.open_folder),
                ("save", "保存", self.save),
                ("export_pdf", "PDF 書き出し…", self.export_pdf),
                ("quit", "終了", self.close),
            ],
            "編集": [
                ("undo", "元に戻す", self.editor.undo),
                ("redo", "やり直す", self.editor.redo),
                ("find", "検索…", self.find),
                ("replace", "置換…", self.replace),
                ("format", "文書を整形", self.format_document),
                ("preferences", "環境設定…", self.preferences),
            ],
            "挿入": [
                (None, "見出し", self.heading),
                ("bold", "太字", lambda: self.wrap("*")),
                ("italic", "斜体", lambda: self.wrap("_")),
                ("math", "数式…", self.math),
                ("table", "表…", self.table),
                (None, "画像…", self.image_file),
                (None, "手書き図…", self.sketch),
            ],
            "表示": [
                ("toggle_side", "エクスプローラー", self.toggle_side),
                ("toggle_outline", "アウトライン", self.toggle_outline_pane),
                ("toggle_git", "Git", self.toggle_git_pane),
                ("toggle_preview", "プレビュー", self.toggle_preview_pane),
                ("toggle_reference", "資料ビューアー", self.toggle_reference_pane),
                ("zen_mode", "Zen モード", self.toggle_zen_mode),
                (None, "レイアウトをリセット", self.reset_layout),
                (None, "幅に合わせる", lambda: self.set_zoom("幅に合わせる")),
                (None, "ページ全体", lambda: self.set_zoom("ページ全体")),
            ],
            "文書": [
                ("compile", "コンパイル", self.compile),
                (None, "typ-hl テーマ設定…", self.hl_theme),
            ],
            "ヘルプ": [
                (None, "更新を確認…", self.check_updates),
                (None, "アプリランチャーに登録…", self.register_app),
            ],
        }
        for name, entries in groups.items():
            menu = self.menu.addMenu(name)
            for key, title, fn in entries:
                action = QAction(title, self)
                if fn == self.sketch:
                    self.sketch_action = action
                if key is not None:
                    self.menu_actions[key] = action
                    seq = self.prefs["shortcuts"].get(key, DEFAULT_SHORTCUTS[key])
                    if seq:
                        action.setShortcut(QKeySequence(seq))
                action.triggered.connect(lambda checked=False, callback=fn: callback())
                menu.addAction(action)
                self.addAction(action)
            if name == "表示":
                menu.addSeparator()
                palette_menu = menu.addMenu("カラーパレット")
                group = QActionGroup(self)
                group.setExclusive(True)
                for theme_name in THEMES:
                    action = QAction(theme_name, self, checkable=True)
                    action.triggered.connect(lambda checked=False, t=theme_name: self.set_theme(t))
                    group.addAction(action)
                    palette_menu.addAction(action)
                    self.theme_actions[theme_name] = action

    def message(self, text):
        QMessageBox.warning(self, "Sumi", str(text))

    def set_theme(self, theme_name):
        if theme_name not in THEMES:
            return
        self.global_prefs["theme"] = theme_name
        self.settings.setValue("prefs/theme", theme_name)
        self.prefs = self._merged_prefs()
        self.prefs["theme"] = theme_name
        self.apply_prefs()

    def toggle_zen_mode(self):
        self.set_zen_mode(not self.zen_mode)

    def set_zen_mode(self, enabled):
        enabled = bool(enabled)
        if enabled == self.zen_mode:
            return
        self.zen_mode = enabled
        if enabled:
            self._zen_dock_state = {dock: not dock.isHidden() for dock in self.all_docks}
            self._zen_active_docks = [dock for dock in self.all_docks if self._is_dock_active(dock)]
            self.top_bar.hide()
            self.editor_head.hide()
            self.preview_head.hide()
            self.statusBar().hide()
            for dock in (self.explorer_dock, self.git_dock, self.outline_dock, self.reference_dock):
                dock.hide()
            self.zen_bar.show()
            self.editor.zen_padding = 48
        else:
            self.zen_bar.hide()
            self.top_bar.show()
            self.editor_head.show()
            self.preview_head.show()
            self.statusBar().show()
            for dock, was_visible in self._zen_dock_state.items():
                dock.setVisible(was_visible)
            for dock in getattr(self, "_zen_active_docks", ()):
                if not dock.isHidden():
                    dock.raise_()
            self.editor.zen_padding = 0
        self.editor.update_gutter()
        self.editor.setFocus()

    def _is_dock_active(self, dock: QDockWidget) -> bool:
        if dock.isHidden():
            return False
        if self.isVisible() and self.tabifiedDockWidgets(dock):
            return not dock.visibleRegion().isEmpty()
        return True

    def _toggle_dock(self, dock: QDockWidget) -> bool:
        if self._is_dock_active(dock):
            dock.hide()
            return False
        dock.show()
        dock.raise_()
        return True

    def toggle_side(self):
        self._toggle_dock(self.explorer_dock)

    def toggle_outline_pane(self):
        self._toggle_dock(self.outline_dock)

    def toggle_preview_pane(self):
        self._toggle_dock(self.preview_dock)

    def toggle_reference_pane(self):
        self._toggle_dock(self.reference_dock)

    def open_in_reference(self, path: Path):
        if self.reference_panel.load_file(path):
            self.reference_dock.show()
            self.reference_dock.raise_()

    def _load_reference_files(self) -> list[Path]:
        raw = self.settings.value("reference/files", "")
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [Path(p) for p in parsed if isinstance(p, str) and Path(p).is_file()]
            except (TypeError, ValueError):
                pass
        legacy = self.settings.value("reference/file", "")
        if legacy and Path(legacy).is_file():
            return [Path(legacy)]
        return []

    def _save_reference_tabs(self, paths: list[str], active_index: int):
        self.settings.setValue("reference/files", json.dumps(paths, ensure_ascii=False))
        self.settings.setValue("reference/active_index", int(active_index))
        active_path = paths[active_index] if 0 <= active_index < len(paths) else ""
        self.settings.setValue("reference/file", active_path)

    def set_side_mode(self, mode):
        is_git = mode == "git"
        target = self.git_dock if is_git else self.explorer_dock
        target.show()
        target.raise_()
        if is_git:
            self.git_panel.refresh()

    def toggle_git_pane(self):
        if self._toggle_dock(self.git_dock):
            self.git_panel.refresh()

    def _note_metadata_map(self):
        try:
            raw = json.loads(self.settings.value("notes/metadata", "{}"))
            return raw if isinstance(raw, dict) else {}
        except (TypeError, ValueError):
            return {}

    def _record_note_metadata(self, path: Path, *, subject_slug: str, subject_name: str, note_date: date, period: int):
        data = self._note_metadata_map()
        data[str(path.resolve())] = {
            "subject": subject_slug,
            "subject_name": subject_name,
            "date": note_date.isoformat(),
            "period": period,
        }
        self.settings.setValue("notes/metadata", json.dumps(data, ensure_ascii=False))

    def update_git_note_mode(self):
        note_mode = bool(self.sketch_preferences().values.get("note_mode", False))
        self.git_panel.set_note_mode(note_mode, self.path is not None)

    def fill_note_commit_message(self):
        if not self.path:
            return
        stored = self._note_metadata_map().get(str(self.path.resolve()))
        note_date, period = infer_note_metadata(self.path, self.editor.toPlainText(), stored)
        self.git_panel.set_commit_message(format_note_commit_message(note_date, period))

    def set_project(self, root, path=None, *, check_changes=True):
        root = Path(root).resolve()
        if check_changes and not self.leave():
            return
        preferred = root / "main.typ"
        path = path or (preferred if preferred.is_file() else next(iter(sorted(root.glob("*.typ"))), None))
        if not self.load_file(path, root=root):
            return
        self.project_name.setText(root.name)
        self.project_name.setToolTip(str(root))
        self.tree.setRootIndex(self.model.setRootPath(str(root)))
        self.settings.setValue("root", str(root))
        if path:
            self.tree.setCurrentIndex(self.model.index(str(path)))
        self.git_panel.set_root(root)
        self.reference_panel.default_dir = root
        self.update_git_note_mode()

    def _is_editable_file(self) -> bool:
        return self.path is not None and self.file_mode in ("typst", "text")

    def _is_typst_file(self) -> bool:
        return self.path is not None and self.file_mode == "typst"

    def load_file(self, path, root=None):
        path = Path(path).resolve() if path else None
        mode = None
        data, text = None, ""
        if path:
            suffix = path.suffix.lower()
            if suffix in IMAGE_EXTENSIONS:
                mode = "image"
            elif suffix in PDF_EXTENSIONS:
                mode = "pdf"
                try:
                    data = path.read_bytes()
                except OSError as exc:
                    self.message(exc)
                    return False
            else:
                try:
                    data = path.read_bytes()
                    if b"\x00" in data:
                        raise UnicodeError("このバイナリファイルは編集またはプレビューできません。")
                    text = data.decode("utf-8-sig")
                except UnicodeError:
                    self.message(f"{path.name} はテキスト文書として開けませんでした。")
                    return False
                except OSError as exc:
                    self.message(exc)
                    return False
                mode = "typst" if suffix == ".typ" else "text"

        if root is not None:
            self.root = root
            self.overrides, errors = project_preferences(root, DEFAULTS)
            self.prefs = self._merged_prefs()
            self.apply_prefs()
            if errors:
                self.message("sumi.json の設定を読み込めませんでした: " + ", ".join(errors))

        if mode == "image":
            ok, detail = self.image_preview.load_file(path)
            if not ok:
                self.message(detail)
                return False
        else:
            detail = ""

        self.editor.path, self.editor.root = path, self.root
        self.path, self.original, self.file_mode = path, data, mode
        self.loading = True
        self.editor.set_typst_mode(mode == "typst")
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        self.editor.setReadOnly(mode not in ("typst", "text"))
        if mode == "image":
            self.editor.setPlaceholderText(f"画像ファイル ({path.name}) をプレビューしています。")
        elif mode == "pdf":
            self.editor.setPlaceholderText(f"PDF ファイル ({path.name}) をプレビューしています。")
        else:
            self.editor.setPlaceholderText("新規ファイルを作成するか、ファイルを開いてください。")
        self.loading = False
        self.timer.stop()
        if mode != "image":
            self.clear_preview()
        else:
            self.latest = None
            self.view.set_source_map(None)
            self.pdf.close()
            self.pdf_data = b""
            if self.pdf_buffer:
                self.pdf_buffer.deleteLater()
                self.pdf_buffer = None
            self.error.hide()

        title = path.name if path else "ソース"
        self.filename.setText(title)
        self.zen_filename.setText(title)
        self.setWindowTitle(f"{path.name if path else self.root.name} — Sumi")

        if path:
            self.settings.setValue("file", str(path))
            self.tree.setCurrentIndex(self.model.index(str(path)))

        if mode == "typst":
            self.preview_stack.setCurrentIndex(0)
            self.save_state.setText("保存済み")
            self.compile()
        elif mode == "text":
            self.preview_stack.setCurrentIndex(0)
            self.save_state.setText("保存済み")
            self.info.setText(f"テキスト編集中  {path.name}")
        elif mode == "image":
            self.preview_pane.show()
            self.preview_stack.setCurrentIndex(1)
            self.image_preview.set_zoom_mode(self.prefs["zoom"])
            self.zoom_btn.setText(self.prefs["zoom"])
            self.save_state.setText("画像プレビュー")
            self.info.setText(f"画像プレビュー  {path.name}")
            self.pages.setText(f"{detail}   ")
        elif mode == "pdf":
            self.preview_pane.show()
            self.preview_stack.setCurrentIndex(0)
            self.pdf_data = data
            self.pdf_buffer = QBuffer(self)
            self.pdf_buffer.setData(QByteArray(data))
            self.pdf_buffer.open(QIODevice.ReadOnly)
            self.pdf.load(self.pdf_buffer)
            if self.pdf.error() != QPdfDocument.Error.None_:
                self.clear_preview()
                self.save_state.setText("読み込みエラー")
                self.info.setText("PDF ファイルを読み込めませんでした")
            else:
                self.save_state.setText("PDF プレビュー")
                self.info.setText(f"PDF プレビュー  {path.name}")
                self.pages.setText(f"{self.pdf.pageCount()} ページ   ")
        else:
            self.preview_stack.setCurrentIndex(0)
            self.save_state.setText("")
            self.info.setText("文書を開いてください")

        self.outline_update()
        self.update_git_note_mode()
        if self.find_bar.isVisible():
            self.find_bar.refresh_matches(jump=False)
        return True

    def leave(self):
        if not self._is_editable_file() or not self.editor.document().isModified():
            return True
        if self.prefs["autosave"]:
            return self.save()
        choice = QMessageBox.question(self, "未保存の変更", f"{self.path.name} を保存しますか？",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        return choice == QMessageBox.Discard or (choice == QMessageBox.Save and self.save())

    def tree_click(self, index):
        path = Path(self.model.filePath(index)).resolve()
        if path != self.path and path.is_file() and self.leave():
            self.load_file(path)

    def _selected_tree_path(self) -> Path | None:
        index = self.tree.currentIndex()
        if not index.isValid():
            return None
        raw = self.model.filePath(index)
        return Path(raw).resolve() if raw else None

    def _clipboard_file_paths(self) -> list[Path]:
        mime = QApplication.clipboard().mimeData()
        if mime is None or not mime.hasUrls():
            return []
        paths = []
        for url in mime.urls():
            if url.isLocalFile():
                local = Path(url.toLocalFile())
                if local.exists():
                    paths.append(local.resolve())
        return paths

    def _has_pasteable_files(self) -> bool:
        if self._tree_clipboard is not None and self._tree_clipboard[1].exists():
            return True
        return bool(self._clipboard_file_paths())

    def _select_tree_path(self, path: Path):
        if path.parent.exists():
            self.tree.expand(self.model.index(str(path.parent)))
        idx = self.model.index(str(path))
        if idx.isValid():
            self.tree.setCurrentIndex(idx)

    def _refresh_after_fs_change(self):
        if self.git_dock.isVisible():
            self.git_panel.refresh()

    def tree_menu(self, pos):
        index = self.tree.indexAt(pos)
        path = Path(self.model.filePath(index)).resolve() if index.isValid() else self.root
        parent = path if path.is_dir() else path.parent
        menu = QMenu(self)
        menu.addAction("新規ファイル…", lambda: self.new_file(parent))
        menu.addAction("新規フォルダー…", lambda: self.new_folder(parent))
        if index.isValid() and path.is_file() and path.suffix.lower() in REFERENCE_EXTENSIONS:
            menu.addSeparator()
            menu.addAction("資料ビューアーで開く", lambda: self.open_in_reference(path))
        menu.addSeparator()
        if index.isValid():
            menu.addAction("コピー\tCtrl+C", lambda: self.copy_path(path))
            menu.addAction("切り取り\tCtrl+X", lambda: self.cut_path(path))
            menu.addAction("複製\tCtrl+D", lambda: self.duplicate_path(path))
        paste_action = menu.addAction("貼り付け\tCtrl+V", lambda: self.paste_path(parent))
        paste_action.setEnabled(self._has_pasteable_files())
        if index.isValid():
            menu.addSeparator()
            menu.addAction("名前を変更…\tF2", lambda: self.rename_path(path))
            menu.addAction("相対パスをコピー", lambda: self.copy_relative_path(path))
            menu.addAction("削除…\tDelete", lambda: self.delete_path(path))
        menu.addSeparator()
        menu.addAction("ファイルマネージャーで表示", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(parent))))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def copy_selected_tree_path(self):
        if path := self._selected_tree_path():
            self.copy_path(path)

    def cut_selected_tree_path(self):
        if path := self._selected_tree_path():
            self.cut_path(path)

    def paste_into_selected_tree_dir(self):
        path = self._selected_tree_path() or self.root
        if path is not None:
            self.paste_path(path if path.is_dir() else path.parent)

    def duplicate_selected_tree_path(self):
        if path := self._selected_tree_path():
            self.duplicate_path(path)

    def rename_selected_tree_path(self):
        if path := self._selected_tree_path():
            self.rename_path(path)

    def delete_selected_tree_path(self):
        if path := self._selected_tree_path():
            self.delete_path(path)

    def _set_file_clipboard(self, mode: str, path: Path):
        resolved = path.resolve()
        self._tree_clipboard = (mode, resolved)
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(resolved))])
        QApplication.clipboard().setMimeData(mime)

    def copy_path(self, path: Path):
        if not path.exists():
            return
        self._set_file_clipboard("copy", path)
        self.info.setText(f"コピーしました: {path.name}")

    def cut_path(self, path: Path):
        if not path.exists() or (self.root and path.resolve() == self.root):
            return
        self._set_file_clipboard("cut", path)
        self.info.setText(f"切り取りました: {path.name}")

    def paste_path(self, directory: Path):
        dest_dir = directory.resolve()
        if not dest_dir.is_dir():
            return
        try:
            if self._tree_clipboard is not None and self._tree_clipboard[1].exists():
                mode, src = self._tree_clipboard
                if mode == "cut":
                    current = self.path.resolve() if self.path is not None else None
                    active = current is not None and current.is_relative_to(src)
                    if active and not self.leave():
                        return
                    dest = move_entry(src, dest_dir)
                    self._tree_clipboard = None
                    if active and dest != src:
                        moved = dest / current.relative_to(src)
                        self.load_file(moved if moved.is_file() else None)
                    elif self._is_typst_file():
                        self.compile()
                    self._select_tree_path(dest)
                    self.info.setText(f"移動しました: {dest.name}")
                else:
                    dest = copy_entry(src, dest_dir)
                    self._select_tree_path(dest)
                    self.info.setText(f"貼り付けました: {dest.name}")
                self._refresh_after_fs_change()
                return

            external = self._clipboard_file_paths()
            if not external:
                return
            last = None
            for src in external:
                last = copy_entry(src, dest_dir)
            if last is not None:
                self._select_tree_path(last)
                self.info.setText(f"貼り付けました: {last.name}")
            self._refresh_after_fs_change()
        except (OSError, ValueError) as exc:
            self.message(exc)

    def duplicate_path(self, path: Path):
        if not path.exists() or (self.root and path.resolve() == self.root):
            return
        try:
            dest = copy_entry(path, path.parent)
            self._select_tree_path(dest)
            self.info.setText(f"複製しました: {dest.name}")
            self._refresh_after_fs_change()
        except (OSError, ValueError) as exc:
            self.message(exc)

    def copy_relative_path(self, path: Path):
        resolved = path.resolve()
        rel = resolved.relative_to(self.root).as_posix() if self.root and resolved.is_relative_to(self.root) else resolved.name
        QApplication.clipboard().setText(rel)
        self.info.setText(f"パスをコピーしました: {rel}")

    def delete_path(self, path: Path):
        resolved = path.resolve()
        if not resolved.exists() or (self.root and resolved == self.root):
            return
        choice = QMessageBox.question(
            self,
            "削除の確認",
            f"{resolved.name} を削除しますか？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if choice != QMessageBox.Yes:
            return
        current = self.path.resolve() if self.path is not None else None
        active = current is not None and current.is_relative_to(resolved)
        try:
            if active:
                self.editor.document().setModified(False)
                self.load_file(None)
            if resolved.is_dir():
                shutil.rmtree(resolved)
            else:
                resolved.unlink()
            if self._tree_clipboard is not None and self._tree_clipboard[1].is_relative_to(resolved):
                self._tree_clipboard = None
            if self._is_typst_file():
                self.compile()
            self.info.setText(f"削除しました: {resolved.name}")
            self._refresh_after_fs_change()
        except OSError as exc:
            self.message(exc)

    def rename_path(self, path):
        resolved = Path(path).resolve()
        name, ok = QInputDialog.getText(self, "名前を変更", "新しい名前", text=resolved.name)
        if not ok or name == resolved.name:
            return
        if not name or name in (".", "..") or Path(name).name != name:
            self.message("ファイル名を入力してください。")
            return
        dest = resolved.with_name(name)
        if dest.exists():
            self.message("同名のファイルがあります。")
            return
        current = self.path.resolve() if self.path is not None else None
        active = current is not None and current.is_relative_to(resolved)
        if active and not self.leave():
            return
        try:
            resolved.rename(dest)
            if active:
                moved = dest / current.relative_to(resolved)
                self.load_file(moved if moved.is_file() else None)
            elif self._is_typst_file():
                self.compile()
            self._refresh_after_fs_change()
        except OSError as exc:
            self.message(exc)

    def new_folder(self, directory):
        name, ok = QInputDialog.getText(self, "新規フォルダー", "フォルダー名")
        if ok and name and name not in (".", "..") and Path(name).name == name:
            try:
                (directory / name).mkdir()
                self.tree.expand(self.model.index(str(directory)))
            except OSError as exc:
                self.message(exc)

    def open_folder(self):
        path = QFileDialog.getExistingDirectory(self, "プロジェクトフォルダーを開く", str(self.root))
        if path:
            self.set_project(Path(path))

    def open_file(self):
        filters = (
            "すべてのファイル (*);;"
            "Typst (*.typ);;"
            "テキスト文書 (*.txt *.md *.json *.toml *.yaml *.yml *.csv);;"
            "画像・PDF (*.svg *.png *.jpg *.jpeg *.gif *.bmp *.webp *.pdf)"
        )
        path, _ = QFileDialog.getOpenFileName(self, "ファイルを開く", str(self.root), filters)
        if path:
            path = Path(path).resolve()
            self.set_project(self.root if path.is_relative_to(self.root) else path.parent, path)

    def new_file(self, directory=None):
        dialog = QFileDialog(self, "新規 Typst ファイル", str(directory or self.root), "Typst (*.typ)")
        dialog.setOption(QFileDialog.DontUseNativeDialog)
        dialog.setOption(QFileDialog.DontConfirmOverwrite)
        dialog.setAcceptMode(QFileDialog.AcceptSave)
        dialog.setDefaultSuffix("typ")
        box = QCheckBox("typ-hl を導入する")
        box.setChecked(self.prefs["hl"])
        layout = dialog.layout()
        layout.addWidget(box, layout.rowCount(), 0, 1, layout.columnCount())
        template = QCheckBox("プロジェクトの文書テンプレートを使う")
        template.setChecked((self.root / "template.typ").is_file())
        layout.addWidget(template, layout.rowCount(), 0, 1, layout.columnCount())
        sketch_prefs = self.sketch_preferences()
        note = QCheckBox("ノートモード")
        layout.addWidget(note, layout.rowCount(), 0, 1, layout.columnCount())

        note_panel = QWidget(dialog)
        note_panel.setObjectName("noteOptionsPanel")
        note_form = QFormLayout(note_panel)
        note_form.setContentsMargins(16, 4, 4, 4)
        note_form.setSpacing(6)

        presets, preset_error = load_presets(self.root)
        subject_combo = QComboBox(note_panel)
        subject_combo.setObjectName("noteSubjectCombo")
        for preset in presets:
            subject_combo.addItem(preset.display, preset)
        note_form.addRow("科目 (必須)", subject_combo)

        period_combo = QComboBox(note_panel)
        period_combo.setObjectName("notePeriodCombo")
        for p in PERIODS:
            period_combo.addItem(f"{p}限", p)
        note_form.addRow("時限 (必須)", period_combo)

        today = jst_today()
        date_edit = QDateEdit(QDate(today.year, today.month, today.day), note_panel)
        date_edit.setObjectName("noteDateEdit")
        date_edit.setCalendarPopup(True)
        date_edit.setDisplayFormat("yyyy-MM-dd")
        note_form.addRow("日付 (必須)", date_edit)

        note_preview = label("", "sub")
        note_preview.setWordWrap(True)
        note_form.addRow("作成先", note_preview)

        layout.addWidget(note_panel, layout.rowCount(), 0, 1, layout.columnCount())
        note_panel.hide()

        filename = dialog.findChild(QLineEdit, "fileNameEdit")
        suggested = ""

        def selected_date():
            qdate = date_edit.date()
            return date(qdate.year(), qdate.month(), qdate.day())

        def sync_note_ui(*_):
            nonlocal suggested
            enabled = note.isChecked()
            note_panel.setVisible(enabled)
            if enabled:
                preset = subject_combo.currentData()
                if preset is not None:
                    _, _, target_file = note_paths(self.root, preset.slug, selected_date())
                    rel = target_file.relative_to(self.root).as_posix()
                    note_preview.setText(f"{rel}（assets/ を同時作成）")
                    next_name = target_file.name
                else:
                    note_preview.setText(preset_error or "presets.json に科目を登録してください。")
                    next_name = "note.typ"
                if not filename.text() or filename.text() == suggested:
                    suggested = next_name
                    filename.setText(suggested)
            else:
                if filename.text() == suggested:
                    filename.setText("")
                suggested = ""
            dialog.adjustSize()

        note.toggled.connect(sync_note_ui)
        subject_combo.currentIndexChanged.connect(sync_note_ui)
        date_edit.dateChanged.connect(sync_note_ui)
        note.setChecked(sketch_prefs.values["note_mode"])
        sync_note_ui()

        accepted = dialog.exec()
        sketch_prefs.set("note_mode", note.isChecked())
        self.update_git_note_mode()
        if not accepted:
            return
        if not self.leave():
            return

        if note.isChecked():
            preset = subject_combo.currentData()
            if preset is None:
                self.message(preset_error or "科目を選択してください。")
                return
            period = period_combo.currentData()
            note_date = selected_date()
            try:
                body = None
                if template.isChecked():
                    template_path = self.root / "template.typ"
                    if not template_path.is_file():
                        raise ValueError("プロジェクトルートに template.typ がありません。")
                    body = template_path.read_text(encoding="utf-8-sig")
                path = create_note(
                    self.root,
                    subject=preset,
                    period=period,
                    note_date=note_date,
                    template=body,
                    use_hl=box.isChecked(),
                )
                self._record_note_metadata(
                    path,
                    subject_slug=preset.slug,
                    subject_name=preset.name,
                    note_date=note_date,
                    period=period,
                )
                self.set_project(self.root, path, check_changes=False)
                self.tree.expand(self.model.index(str(path.parent.parent)))
                self.tree.expand(self.model.index(str(path.parent)))
            except (OSError, ValueError) as exc:
                self.message(exc)
            return

        path = Path(dialog.selectedFiles()[0]).resolve()
        root = self.root if path.is_relative_to(self.root) else path.parent
        try:
            if path.exists():
                raise FileExistsError("同名のファイルがあります。別の名前を指定してください。")
            body = None
            if template.isChecked():
                template_path = root / "template.typ"
                if not template_path.is_file():
                    raise ValueError("プロジェクトルートに template.typ がありません。")
                body = template_path.read_text(encoding="utf-8-sig")
            if box.isChecked():
                install_highlighter(root)
            with path.open("x", encoding="utf-8") as stream:
                stream.write(new_source(box.isChecked(), body))
            self.set_project(root, path, check_changes=False)
        except (OSError, ValueError) as exc:
            self.message(exc)

    def changed(self):
        if self.loading or not self._is_editable_file():
            return
        self.latest = None
        self.view.set_source_map(None)
        self.info.setText("編集中")
        self.save_state.setText("編集中")
        if self._is_typst_file():
            self.outline_timer.start()
            if self.prefs["live"]:
                self.timer.start(self.prefs["delay"])

    def format_document(self):
        if not self._is_typst_file():
            return
        if not self.formatter:
            self.formatter = Formatter()
        before = self.editor.toPlainText()
        after = self.formatter.format(before, self.prefs["width"])
        if before != after:
            cur = self.editor.textCursor()
            doc = self.editor.document()
            def location(pos):
                block = doc.findBlock(pos)
                return block.blockNumber(), pos - block.position()
            anchor, caret = location(cur.anchor()), location(cur.position())
            cur.select(QTextCursor.Document)
            cur.insertText(after)
            def position(where):
                line, col = where
                block = doc.findBlockByNumber(min(line, doc.blockCount() - 1))
                return block.position() + min(col, block.length() - 1)
            cur.setPosition(position(anchor))
            cur.setPosition(position(caret), QTextCursor.KeepAnchor)
            self.editor.setTextCursor(cur)

    def save(self, automatic=False):
        if not self._is_editable_file() or self.saving:
            return False
        self.saving = True
        try:
            disk = self.path.read_bytes() if self.path.exists() else None
            if disk != self.original:
                self.info.setText("外部で変更されています。Ctrl+S で確認してください。")
                if automatic or QMessageBox.question(self, "外部の変更", "ディスク上の変更を現在の内容で上書きしますか？",
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return False
            format_error = ""
            if self._is_typst_file() and self.prefs["format"]:
                try:
                    self.format_document()
                except Exception as exc:
                    format_error = str(exc)
            text = self.editor.toPlainText()
            if self.original and b"\r\n" in self.original:
                text = text.replace("\n", "\r\n")
            data = text.encode("utf-8-sig" if self.original and self.original.startswith(b"\xef\xbb\xbf") else "utf-8")
            if disk != data:
                atomic_write(self.path, data)
            self.original = data
            self.editor.document().setModified(False)
            self.save_state.setText("保存済み" if not format_error else "保存済み・整形エラー")
            self.save_state.setToolTip(format_error)
            if self._is_typst_file() and self.prefs["compile"]:
                self.compile()
            elif not self._is_typst_file():
                self.info.setText(f"保存しました  {self.path.name}")
            if self.git_dock.isVisible():
                self.git_panel.refresh()
            return True
        except OSError as exc:
            self.info.setText(f"保存失敗  {exc}")
            if not automatic:
                self.message(exc)
            return False
        finally:
            self.saving = False

    @contextmanager
    def edit_transaction(self):
        revision = self.editor.document().revision()
        self.editing_dialog = True
        try:
            yield
        finally:
            self.editing_dialog = False
            if self.deferred_save:
                self.deferred_save = False
                if revision != self.editor.document().revision():
                    self.blur_save()

    def blur_save(self):
        if self.editing_dialog:
            self.deferred_save = True
            return
        if self._is_editable_file() and not self.loading and self.prefs["autosave"] and self.editor.document().isModified():
            self.save(automatic=True)

    def app_state(self, state):
        if state == Qt.ApplicationInactive:
            self.blur_save()

    def clear_preview(self):
        self.latest = None
        self.view.set_source_map(None)
        self.pdf.close()
        self.pdf_data = b""
        if self.pdf_buffer:
            self.pdf_buffer.deleteLater()
            self.pdf_buffer = None
        self.image_preview.clear()
        self.pages.setText("")
        self.error.hide()

    def compile(self):
        self.timer.stop()
        if self._is_typst_file():
            self.info.setText("コンパイル中…")
            self.latest = self.queue.submit(str(self.root), str(self.path), self.editor.toPlainText())
        elif self.file_mode in ("image", "pdf") and self.path and self.path.is_file():
            self.load_file(self.path)

    def rendered(self, seq, data, error, source_map):
        if seq != self.latest:
            return
        if not data and error:
            self.info.setText("コンパイルエラー")
            self.error.setPlainText(error)
            self.error.show()
            return
        scroll = self.view.verticalScrollBar().value()
        self.clear_preview()
        self.latest = seq
        self.pdf_data = data
        self.pdf_buffer = QBuffer(self)
        self.pdf_buffer.setData(QByteArray(data))
        self.pdf_buffer.open(QIODevice.ReadOnly)
        self.pdf.load(self.pdf_buffer)
        self.view.verticalScrollBar().setValue(scroll)
        if source_map is not None and len(source_map.pages) == self.pdf.pageCount():
            self.view.set_source_map(source_map)
        self.view.follow(self.editor.textCursor().position())
        self.info.setText(error or "✓  コンパイル完了")
        self.pages.setText(f"{self.pdf.pageCount()} ページ   ")

    def export_pdf(self):
        if not self._is_typst_file():
            return
        path, _ = QFileDialog.getSaveFileName(self, "PDF 書き出し", str(self.path.with_suffix(".pdf")), "PDF (*.pdf)")
        if not path:
            return
        if Path(path).resolve() == self.path:
            self.message("PDF の保存先には別のファイル名を指定してください。")
            return
        job = RenderQueue(self)
        self.exports[job] = Path(path)
        def finish(seq, data, error, source_map):
            target = self.exports.pop(job)
            job.stop()
            job.deleteLater()
            if error:
                self.message(error)
                return
            try:
                atomic_write(target, data)
                self.info.setText(f"PDF を保存しました  {target.name}")
            except OSError as exc:
                self.message(exc)
        job.done.connect(finish)
        job.submit(str(self.root), str(self.path), self.editor.toPlainText())

    def zoom(self, factor):
        if self.file_mode == "image" and self.image_preview.has_image():
            scale = self.image_preview.zoom(factor)
            self.zoom_btn.setText(f"{scale:.0%}")
            return
        mode = self.view.zoomMode()
        value = self.view.zoomFactor()
        if mode != QPdfView.ZoomMode.Custom and self.pdf.pageCount():
            size = self.pdf.pagePointSize(0)
            # QPdfView converts points to logical pixels at screen resolution.
            scale = self.view.logicalDpiY() / 72
            value = (self.view.viewport().width() - 40) / (size.width() * scale)
            if mode == QPdfView.ZoomMode.FitInView:
                value = min(value, (self.view.viewport().height() - 36) / (size.height() * scale))
        self.view.setZoomMode(QPdfView.ZoomMode.Custom)
        self.view.setZoomFactor(max(.2, min(5, value * factor)))
        self.zoom_btn.setText(f"{self.view.zoomFactor():.0%}")

    def set_zoom(self, choice):
        mode = {"幅に合わせる": QPdfView.ZoomMode.FitToWidth, "ページ全体": QPdfView.ZoomMode.FitInView,
                "100%": QPdfView.ZoomMode.Custom}
        self.view.setZoomMode(mode[choice])
        if choice == "100%":
            self.view.setZoomFactor(1)
        self.image_preview.set_zoom_mode(choice)
        self.zoom_btn.setText(choice)

    def cursor_update(self):
        cur = self.editor.textCursor()
        self.position.setText(f"行 {cur.blockNumber()+1}   列 {cur.positionInBlock()+1}")
        if not self.loading and self._is_typst_file():
            self.view.follow(cur.position())

    def jump_to_source(self, position):
        cur = self.editor.textCursor()
        cur.setPosition(position)
        self.editor.setTextCursor(cur)
        self.editor.ensureCursorVisible()
        self.editor.setFocus()

    def outline_update(self):
        self.outline.clear()
        if not self._is_typst_file():
            return
        for i, line in enumerate(self.editor.toPlainText().splitlines()):
            match = re.match(r"^(=+)\s+(.+)", line)
            if match:
                item = QListWidgetItem("  " * len(match[1]) + match[2])
                item.setData(Qt.UserRole, i)
                self.outline.addItem(item)

    def jump_heading(self, item):
        self.editor.setTextCursor(QTextCursor(self.editor.document().findBlockByNumber(item.data(Qt.UserRole))))
        self.editor.setFocus()
        self.editor.centerCursor()

    def heading(self):
        if self._is_typst_file():
            cur = self.editor.textCursor()
            cur.movePosition(QTextCursor.StartOfBlock)
            cur.insertText("= ")
            self.editor.setTextCursor(cur)
            self.editor.setFocus()

    def wrap(self, marker):
        if self._is_typst_file():
            cur = self.editor.textCursor()
            cur.insertText(marker + (cur.selectedText().replace("\u2029", "\n") or "テキスト") + marker)

    def find(self):
        self.find_bar.open_find(focus_replace=False)

    def replace(self):
        self.find_bar.open_find(focus_replace=True)

    def math(self, edit=False):
        if not self._is_typst_file():
            return
        cur = self.editor.expression_cursor(math_span) if edit else self.editor.textCursor()
        if cur is None:
            return
        original = cur.selectedText().replace("\u2029", "\n") if edit else ""
        with self.edit_transaction():
            dialog = EquationDialog(original, self)
            if dialog.exec():
                cur.insertText(dialog.value())
                self.editor.setTextCursor(cur)
                self.editor.setFocus()
            dialog.deleteLater()

    def table(self, edit=False):
        if not self._is_typst_file():
            return
        cur = self.editor.expression_cursor(table_span) if edit else self.editor.textCursor()
        if cur is None:
            return
        original = cur.selectedText().replace("\u2029", "\n") if edit else None
        with self.edit_transaction():
            dialog = TableDialog(self, original)
            if dialog.exec():
                value = dialog.value()
                if value != original:
                    cur.insertText(value)
                    self.editor.setTextCursor(cur)
                self.editor.setFocus()
            dialog.deleteLater()

    def pen_open_action(self, name):
        if self._is_typst_file() and not self.editor.preedit and name == self.open_pen_button:
            return self.sketch_action.trigger

    def sketch_preferences(self):
        return Preferences(self.settings, self.overrides.get("sketch", {}))

    def sketch_target(self):
        from .editor import char_index
        text, cursor = self.editor.toPlainText(), self.editor.textCursor()
        return image_target(text, char_index(text,cursor.selectionStart()), char_index(text,cursor.selectionEnd()),
                            self.path, self.root)

    def sketch(self, edit=False):
        if not self._is_typst_file():
            return
        cursor = QTextCursor(self.editor.textCursor())
        with self.edit_transaction():
            try:
                target = self.sketch_target() if edit else None
                if edit and target is None:
                    return
                prefs = self.sketch_preferences()
                dialog = SketchDialog(self.path, target, prefs, self)
                try:
                    if dialog.exec() and dialog.saved_path:
                        if edit:
                            self.compile()
                        else:
                            self.image_path(dialog.saved_path, cursor)
                    self.apply_sketch_bindings(prefs)
                finally:
                    dialog.deleteLater()
            except (OSError, ValueError) as exc:
                self.message(exc)
            finally:
                self.editor.setFocus()

    def image_path(self, path, cursor=None):
        relative = os.path.relpath(path, self.path.parent).replace(os.sep, "/")
        if cursor is not None:
            self.editor.setTextCursor(cursor)
        self.editor.insertPlainText(f'#image({json.dumps(relative, ensure_ascii=False)}, width: 80%)')
        self.editor.setFocus()

    def paste_image(self, image):
        if not self._is_typst_file():
            return
        target = self.path.parent / "assets" / f"image-{uuid4().hex[:12]}.png"
        try:
            target.parent.mkdir(exist_ok=True)
            buffer = QBuffer()
            buffer.open(QIODevice.WriteOnly)
            if not image.save(buffer, "PNG"):
                raise ValueError("画像を PNG に変換できませんでした。")
            atomic_write(target, bytes(buffer.data()))
            self.image_path(target)
        except (OSError, ValueError) as exc:
            self.message(exc)

    def image_file(self):
        if not self._is_typst_file():
            return
        name, _ = QFileDialog.getOpenFileName(self, "画像を挿入", str(self.root), "画像 (*.png *.jpg *.jpeg *.svg *.gif *.bmp *.webp)")
        if name:
            src = Path(name)
            try:
                if not src.is_relative_to(self.root):
                    dest = self.path.parent / "assets" / (uuid4().hex[:8] + "-" + src.name)
                    dest.parent.mkdir(exist_ok=True)
                    shutil.copyfile(src, dest)
                    src = dest
                self.image_path(src)
            except OSError as exc:
                self.message(exc)

    def hl_theme(self):
        path = self.root / "typ-hl/theme.typ"
        if not path.is_file():
            self.message("このプロジェクトには typ-hl がありません。新規ファイルの作成時に「typ-hl を導入する」を選んでください。")
            return
        if self.path == path and not self.save():
            return
        try:
            old = path.read_bytes()
            dialog = ThemeDialog(old.decode("utf-8-sig"), self)
            if dialog.exec():
                if old != path.read_bytes():
                    self.message("theme.typ が外部で変更されました。設定を開き直してください。")
                    return
                atomic_write(path, dialog.source.toPlainText().encode("utf-8"))
                if self.path == path:
                    self.load_file(path)
                else:
                    self.compile()
        except (OSError, UnicodeError) as exc:
            self.message(exc)

    def check_updates(self):
        dialog = UpdateDialog(self, settings=self.settings)
        dialog.exec()

    def register_app(self):
        dialog = DesktopEntryDialog(self)
        dialog.exec()

    def preferences(self):
        dialog = SettingsDialog(self.global_prefs, self)
        if dialog.exec():
            self.global_prefs = dialog.values()
            self.prefs = self._merged_prefs()
            for k, v in self.global_prefs.items():
                if k == "shortcuts":
                    self.settings.setValue("prefs/shortcuts", json.dumps(v, ensure_ascii=False))
                else:
                    self.settings.setValue("prefs/" + k, v)
            self.apply_prefs()
            if self.prefs["live"]:
                self.compile()

    def apply_sketch_bindings(self, prefs):
        self.sketch_action.setShortcut(prefs.values["shortcuts"]["open"])
        self.open_pen_button = prefs.values["pen_buttons"]["open"]

    def apply_prefs(self):
        p = self.prefs
        theme_name = p.get("theme") if p.get("theme") in THEMES else DEFAULTS["theme"]
        ui_font = make_font(
            p.get("ui_font", DEFAULTS["ui_font"]),
            p.get("ui_font_fallbacks", DEFAULTS["ui_font_fallbacks"]),
            p.get("ui_size", DEFAULTS["ui_size"]),
        )
        app = QApplication.instance()
        app.setFont(ui_font)
        self.setFont(ui_font)
        theme = apply_theme(app, theme_name)
        for name, action in self.theme_actions.items():
            action.setChecked(name == theme_name)
        shortcuts = DEFAULT_SHORTCUTS | p.get("shortcuts", {})
        for key, action in self.menu_actions.items():
            action.setShortcut(QKeySequence(shortcuts.get(key, "")))
        canvas = theme["canvas"]
        self.view.setStyleSheet(f"QPdfView {{border: none; background: {canvas};}}")
        palette = self.view.palette()
        palette.setColor(QPalette.Dark, QColor(canvas))
        self.view.setPalette(palette)
        self.image_preview.set_canvas_color(canvas)
        self.reference_panel.set_canvas_color(canvas)
        self.find_bar.apply_theme(theme)
        self.apply_sketch_bindings(self.sketch_preferences())
        editor_font = make_font(
            p.get("font", DEFAULTS["font"]),
            p.get("font_fallbacks", DEFAULTS["font_fallbacks"]),
            p["size"],
        )
        self.editor.setFont(editor_font)
        self.editor.setTabStopDistance(self.editor.fontMetrics().horizontalAdvance(" ") * p["tab"])
        self.editor.numbers, self.editor.tab_spaces = p["numbers"], p["tab"]
        self.editor.auto_indent, self.editor.suggestions = p["indent"], p["completion"]
        self.editor.setLineWrapMode(QPlainTextEdit.WidgetWidth if p["wrap"] else QPlainTextEdit.NoWrap)
        self.editor.guides = p["guides"]
        if p["paper"] == "墨":
            self.editor.set_paper(theme["base"], dark=theme["dark"], theme=theme)
        else:
            self.editor.set_paper(PAPERS[p["paper"]], dark=False, theme=theme)
        self.editor.update_gutter()
        self.set_zoom(p["zoom"])
        self.timer.stop()

    def closeEvent(self, event):
        if not self.leave():
            event.ignore()
            return
        self.timer.stop()
        self.queue.stop()
        self.git_panel.stop()
        for job in self.exports:
            job.stop()
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("dock_state", self.saveState())
        super().closeEvent(event)
