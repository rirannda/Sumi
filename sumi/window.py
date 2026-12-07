from __future__ import annotations

from contextlib import contextmanager
from datetime import date
import json
import os
import re
import shutil
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import (Qt, QBuffer, QByteArray, QIODevice, QSettings, QSize, QMargins,
                            QTimer, QStandardPaths, QUrl)
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QIcon, QPalette, QKeySequence, QTextCursor
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog,
    QFileIconProvider, QFileSystemModel, QFrame, QHBoxLayout, QInputDialog, QLabel, QListWidget,
    QListWidgetItem, QLineEdit, QMainWindow, QMenu, QMenuBar, QMessageBox, QPlainTextEdit, QPushButton,
    QSplitter, QToolButton, QTreeView, QVBoxLayout, QWidget)

from .core import ASSETS, Formatter, atomic_write, install_highlighter, math_span, new_source
from .dialogs import DEFAULTS, EquationDialog, SettingsDialog, TableDialog, ThemeDialog
from .editor import Editor
from .jobs import RenderQueue
from .preview import PreviewView
from .style import CANVAS, PAPERS
from .project import project_preferences
from .tables import table_span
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


class FileIcons(QFileIconProvider):
    def icon(self, item):
        if hasattr(item, "isDir"):
            return icon("folder" if item.isDir() else "file-text" if item.suffix() == "typ" else "image")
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
        self.global_prefs = self.prefs.copy()
        self.overrides = {}
        self.path = self.root = self.original = self.formatter = None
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
        if sizes := self.settings.value("splitter"):
            self.split.restoreState(sizes)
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

    def build(self):
        base, outer = pane("base")
        self.setCentralWidget(base)
        top, band = row("top", 54, 15)
        outer.addWidget(top)
        mark = QLabel()
        mark.setPixmap(self.windowIcon().pixmap(31, 31))
        band.addWidget(mark)
        band.addWidget(label("Sumi", "brand"))
        band.addSpacing(16)
        self.menu = QMenuBar()
        self.menu.setNativeMenuBar(False)
        band.addWidget(self.menu, 0, Qt.AlignVCenter)
        band.addStretch()
        export = QPushButton("PDF 書き出し")
        export.setObjectName("export")
        export.clicked.connect(self.export_pdf)
        band.addWidget(export)
        toolbar, bar = row("tools", 45, 12)
        outer.addWidget(toolbar)
        for glyph, title, fn in [("file-plus", "新規ファイル", self.new_file), ("folder-open", "フォルダーを開く", self.open_folder),
                                 ("save", "保存 (Ctrl+S)", self.save)]:
            tool(bar, glyph, title, fn)
        divider(bar)
        tool(bar, "undo-2", "元に戻す", lambda: self.editor.undo())
        tool(bar, "redo-2", "やり直す", lambda: self.editor.redo())
        divider(bar)
        tool(bar, "heading-1", "見出しを挿入", self.heading, "見出し")
        tool(bar, "sigma", "数式エディター", self.math, "数式")
        tool(bar, "table-2", "表を作成", self.table, "表")
        tool(bar, "image", "画像を挿入", self.image_file, "画像")
        tool(bar, "pencil", "手書き図を挿入", self.sketch, "手書き")
        bar.addStretch()
        tool(bar, "play", "コンパイル (F5)", self.compile, "コンパイル")
        divider(bar)
        tool(bar, "settings", "環境設定", self.preferences)
        self.split = QSplitter(Qt.Horizontal)
        self.split.setHandleWidth(2)
        self.split.setChildrenCollapsible(False)
        outer.addWidget(self.split, 1)
        self.sidebar, side = pane("side")
        self.sidebar.setMinimumWidth(170)
        self.split.addWidget(self.sidebar)
        head, h = row("paneHead", 42, 14)
        h.addWidget(label("エクスプローラー", "section"))
        h.addStretch()
        tool(h, "file-plus", "ファイルを作成", self.new_file)
        side.addWidget(head)
        project, h = row("projectHead", 37, 12)
        tool(h, "folder-open", "プロジェクトを切り替え", self.open_folder)
        self.project_name = label("", "section")
        h.addWidget(self.project_name, 1)
        side.addWidget(project)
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
        side.addWidget(self.tree, 3)
        head, h = row("paneHead", 36, 14)
        h.addWidget(label("アウトライン", "section"))
        h.addStretch()
        side.addWidget(head)
        self.outline = QListWidget()
        self.outline.itemClicked.connect(self.jump_heading)
        side.addWidget(self.outline, 2)
        middle, mid = pane("base")
        self.split.addWidget(middle)
        head, h = row("paneHead", 42, 12)
        tool(h, "panel-left", "エクスプローラーを切り替え", self.toggle_side)
        self.filename = label("ソース", "section")
        h.addWidget(self.filename, 1)
        self.save_state = label("", "sub")
        h.addWidget(self.save_state)
        mid.addWidget(head)
        self.editor = Editor()
        self.editor.setObjectName("source")
        mid.addWidget(self.editor)
        self.editor.textChanged.connect(self.changed)
        self.editor.cursorPositionChanged.connect(self.cursor_update)
        self.editor.imagePasted.connect(self.paste_image)
        self.editor.editMath.connect(lambda: self.math(edit=True))
        self.editor.editSketch.connect(lambda: self.sketch(edit=True))
        self.editor.sketch_target = self.sketch_target
        self.editor.editTable.connect(lambda: self.table(edit=True))
        self.editor.lostFocus.connect(self.blur_save)
        self.preview_pane, prev = pane("preview")
        self.split.addWidget(self.preview_pane)
        head, h = row("paneHead", 42)
        tool(h, "eye", "プレビューを更新", self.compile)
        h.addWidget(label("プレビュー", "section"))
        h.addStretch()
        tool(h, "minus", "縮小", lambda: self.zoom(1 / 1.15))
        self.zoom_btn = QToolButton()
        self.zoom_btn.setText("幅に合わせる")
        self.zoom_btn.clicked.connect(lambda: self.set_zoom("幅に合わせる"))
        h.addWidget(self.zoom_btn)
        tool(h, "plus", "拡大", lambda: self.zoom(1.15))
        prev.addWidget(head)
        self.pdf = QPdfDocument(self)
        self.view = PreviewView()
        self.view.sourceRequested.connect(self.jump_to_source)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setDocumentMargins(QMargins(20, 18, 20, 18))
        self.view.setPageSpacing(12)
        self.view.setStyleSheet(f"QPdfView {{border: none; background: {CANVAS};}}")
        palette = self.view.palette()
        palette.setColor(QPalette.Dark, QColor(CANVAS))
        self.view.setPalette(palette)
        self.view.setDocument(self.pdf)
        prev.addWidget(self.view, 1)
        self.error = QPlainTextEdit()
        self.error.setReadOnly(True)
        self.error.setMaximumHeight(125)
        self.error.setObjectName("error")
        self.error.hide()
        prev.addWidget(self.error)
        self.split.setSizes([206, 555, 579])
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 1)
        self.info = label("準備中")
        self.position = label("")
        self.pages = label("")
        self.statusBar().addWidget(self.info, 1)
        for widget in (self.position, label("   UTF-8   "), self.pages):
            self.statusBar().addPermanentWidget(widget)
        self.menus()

    def menus(self):
        groups = {
            "ファイル": [("新規ファイル…", "Ctrl+N", self.new_file), ("ファイルを開く…", "Ctrl+O", self.open_file),
                      ("フォルダーを開く…", "Ctrl+Shift+O", self.open_folder), ("保存", "Ctrl+S", self.save),
                      ("PDF 書き出し…", "Ctrl+Shift+E", self.export_pdf), ("終了", "Ctrl+Q", self.close)],
            "編集": [("元に戻す", "Ctrl+Z", self.editor.undo), ("やり直す", "Ctrl+Shift+Z", self.editor.redo),
                   ("検索…", "Ctrl+F", self.find), ("文書を整形", "Ctrl+Shift+I", self.format_document),
                   ("環境設定…", "Ctrl+,", self.preferences)],
            "挿入": [("見出し", "", self.heading), ("太字", "Ctrl+B", lambda: self.wrap("*")),
                   ("斜体", "Ctrl+I", lambda: self.wrap("_")), ("数式…", "Alt+M", self.math),
                   ("表…", "Alt+T", self.table), ("画像…", "", self.image_file), ("手書き図…", "Alt+D", self.sketch)],
            "表示": [("エクスプローラー", "Ctrl+Shift+B", self.toggle_side),
                   ("プレビュー", "Ctrl+Shift+P", lambda: self.preview_pane.setVisible(self.preview_pane.isHidden())),
                   ("幅に合わせる", "", lambda: self.set_zoom("幅に合わせる")), ("ページ全体", "", lambda: self.set_zoom("ページ全体"))],
            "文書": [("コンパイル", "F5", self.compile), ("typ-hl テーマ設定…", "", self.hl_theme)]}
        for name, entries in groups.items():
            menu = self.menu.addMenu(name)
            for title, shortcut, fn in entries:
                action = QAction(title, self)
                if fn == self.sketch:
                    self.sketch_action = action
                if shortcut:
                    action.setShortcut(QKeySequence(shortcut))
                action.triggered.connect(lambda checked=False, callback=fn: callback())
                menu.addAction(action)
                self.addAction(action)

    def message(self, text):
        QMessageBox.warning(self, "Sumi", str(text))

    def toggle_side(self):
        self.sidebar.setVisible(self.sidebar.isHidden())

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

    def load_file(self, path, root=None):
        data, text = None, ""
        if path:
            try:
                data = path.read_bytes()
                text = data.decode("utf-8-sig")
            except (OSError, UnicodeError) as exc:
                self.message(exc)
                return
        if root is not None:
            self.root = root
            self.overrides, errors = project_preferences(root, DEFAULTS)
            self.prefs = self.global_prefs | self.overrides
            self.apply_prefs()
            if errors:
                self.message("sumi.json の設定を読み込めませんでした: " + ", ".join(errors))
        self.editor.path, self.editor.root = path, self.root
        self.path, self.original = path, data
        self.loading = True
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        self.editor.setReadOnly(path is None)
        self.editor.setPlaceholderText("新規ファイルを作成するか、.typ ファイルを開いてください。")
        self.loading = False
        self.timer.stop()
        self.clear_preview()
        self.filename.setText(path.name if path else "ソース")
        self.save_state.setText("保存済み" if path else "")
        self.setWindowTitle(f"{path.name if path else self.root.name} — Sumi")
        if path:
            self.settings.setValue("file", str(path))
            self.tree.setCurrentIndex(self.model.index(str(path)))
            self.compile()
        else:
            self.info.setText("文書を開いてください")
        self.outline_update()
        return True

    def leave(self):
        if not self.path or not self.editor.document().isModified():
            return True
        if self.prefs["autosave"]:
            return self.save()
        choice = QMessageBox.question(self, "未保存の変更", f"{self.path.name} を保存しますか？",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        return choice == QMessageBox.Discard or (choice == QMessageBox.Save and self.save())

    def tree_click(self, index):
        path = Path(self.model.filePath(index))
        if path != self.path and path.is_file() and path.suffix.lower() == ".typ" and self.leave():
            self.load_file(path)

    def tree_menu(self, pos):
        index = self.tree.indexAt(pos)
        path = Path(self.model.filePath(index)) if index.isValid() else self.root
        parent = path if path.is_dir() else path.parent
        menu = QMenu(self)
        menu.addAction("新規ファイル…", lambda: self.new_file(parent))
        menu.addAction("新規フォルダー…", lambda: self.new_folder(parent))
        if index.isValid():
            menu.addSeparator()
            menu.addAction("名前を変更…", lambda: self.rename_path(path))
        menu.addAction("ファイルマネージャーで表示", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(parent))))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def rename_path(self, path):
        name, ok = QInputDialog.getText(self, "名前を変更", "新しい名前", text=path.name)
        if not ok or name == path.name:
            return
        if not name or name in (".", "..") or Path(name).name != name:
            self.message("ファイル名を入力してください。")
            return
        dest = path.with_name(name)
        if dest.exists():
            self.message("同名のファイルがあります。")
            return
        active = self.path is not None and self.path.is_relative_to(path)
        if active and not self.leave():
            return
        try:
            path.rename(dest)
            if active:
                moved = dest / self.path.relative_to(path)
                self.load_file(moved if moved.suffix.lower() == ".typ" else None)
            elif self.path:
                self.compile()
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
        path, _ = QFileDialog.getOpenFileName(self, "Typst ファイルを開く", str(self.root), "Typst (*.typ)")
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
        filename = dialog.findChild(QLineEdit, "fileNameEdit")
        suggested = ""
        def suggest(*_):
            nonlocal suggested
            if filename.text() and filename.text() != suggested:
                return
            suggested = note_filename(Path(dialog.directory().absolutePath())) if note.isChecked() else ""
            filename.setText(suggested)
        note.toggled.connect(suggest)
        dialog.directoryEntered.connect(suggest)
        note.setChecked(sketch_prefs.values["note_mode"])
        accepted = dialog.exec()
        sketch_prefs.set("note_mode", note.isChecked())
        if not accepted:
            return
        if not self.leave():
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
        if self.loading or not self.path:
            return
        self.latest = None
        self.view.set_source_map(None)
        self.info.setText("編集中")
        self.save_state.setText("編集中")
        self.outline_timer.start()
        if self.prefs["live"]:
            self.timer.start(self.prefs["delay"])

    def format_document(self):
        if not self.path:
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
        if not self.path or self.saving:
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
            if self.prefs["format"]:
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
            if self.prefs["compile"]:
                self.compile()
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
        if self.path and not self.loading and self.prefs["autosave"] and self.editor.document().isModified():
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
        self.pages.setText("")
        self.error.hide()

    def compile(self):
        self.timer.stop()
        if self.path:
            self.info.setText("コンパイル中…")
            self.latest = self.queue.submit(str(self.root), str(self.path), self.editor.toPlainText())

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
        if not self.path:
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
        self.zoom_btn.setText(choice)

    def cursor_update(self):
        cur = self.editor.textCursor()
        self.position.setText(f"行 {cur.blockNumber()+1}   列 {cur.positionInBlock()+1}")
        if not self.loading:
            self.view.follow(cur.position())

    def jump_to_source(self, position):
        cur = self.editor.textCursor()
        cur.setPosition(position)
        self.editor.setTextCursor(cur)
        self.editor.ensureCursorVisible()
        self.editor.setFocus()

    def outline_update(self):
        self.outline.clear()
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
        if self.path:
            cur = self.editor.textCursor()
            cur.movePosition(QTextCursor.StartOfBlock)
            cur.insertText("= ")
            self.editor.setTextCursor(cur)
            self.editor.setFocus()

    def wrap(self, marker):
        if self.path:
            cur = self.editor.textCursor()
            cur.insertText(marker + (cur.selectedText().replace("\u2029", "\n") or "テキスト") + marker)

    def find(self):
        query, ok = QInputDialog.getText(self, "文書内を検索", "検索文字列")
        if ok and query and not self.editor.find(query):
            saved = self.editor.textCursor()
            self.editor.moveCursor(QTextCursor.Start)
            if not self.editor.find(query):
                self.editor.setTextCursor(saved)
                self.info.setText("一致する文字列がありません")

    def math(self, edit=False):
        if not self.path:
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
        if not self.path:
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
        if self.path and not self.editor.preedit and name == self.open_pen_button:
            return self.sketch_action.trigger

    def sketch_preferences(self):
        return Preferences(self.settings, self.overrides.get("sketch", {}))

    def sketch_target(self):
        from .editor import char_index
        text, cursor = self.editor.toPlainText(), self.editor.textCursor()
        return image_target(text, char_index(text,cursor.selectionStart()), char_index(text,cursor.selectionEnd()),
                            self.path, self.root)

    def sketch(self, edit=False):
        if not self.path:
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
        if not self.path:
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
        if not self.path:
            return
        name, _ = QFileDialog.getOpenFileName(self, "画像を挿入", str(self.root), "画像 (*.png *.jpg *.jpeg *.svg *.gif *.webp)")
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

    def preferences(self):
        dialog = SettingsDialog(self.global_prefs, self)
        if dialog.exec():
            self.global_prefs = dialog.values()
            self.prefs = self.global_prefs | self.overrides
            for k, v in self.global_prefs.items():
                self.settings.setValue("prefs/" + k, v)
            self.apply_prefs()
            if self.prefs["live"]:
                self.compile()

    def apply_sketch_bindings(self, prefs):
        self.sketch_action.setShortcut(prefs.values["shortcuts"]["open"])
        self.open_pen_button = prefs.values["pen_buttons"]["open"]

    def apply_prefs(self):
        p = self.prefs
        self.apply_sketch_bindings(self.sketch_preferences())
        self.editor.setFont(QFont(p["font"], p["size"]))
        self.editor.setTabStopDistance(self.editor.fontMetrics().horizontalAdvance(" ") * p["tab"])
        self.editor.numbers, self.editor.tab_spaces = p["numbers"], p["tab"]
        self.editor.auto_indent, self.editor.suggestions = p["indent"], p["completion"]
        self.editor.setLineWrapMode(QPlainTextEdit.WidgetWidth if p["wrap"] else QPlainTextEdit.NoWrap)
        self.editor.guides = p["guides"]
        self.editor.set_paper(PAPERS[p["paper"]], dark=p["paper"] == "墨")
        self.editor.update_gutter()
        self.set_zoom(p["zoom"])
        self.timer.stop()

    def closeEvent(self, event):
        if not self.leave():
            event.ignore()
            return
        self.timer.stop()
        self.queue.stop()
        for job in self.exports:
            job.stop()
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("splitter", self.split.saveState())
        super().closeEvent(event)
