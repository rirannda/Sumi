import json
import re
from PySide6.QtCore import Qt, QTimer, QSize, QEvent
from PySide6.QtGui import QIcon, QKeySequence, QTextCursor
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFontComboBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QKeySequenceEdit,
    QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QDoubleSpinBox, QSpinBox,
    QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget, QColorDialog, QScrollArea)
from .core import ASSETS, table_source
from .tables import table_grid
from .project import CHOICES, DEFAULT_SHORTCUTS, RANGES, SHORTCUT_LABELS
from .style import (DEFAULT_EDITOR_FALLBACKS, DEFAULT_EDITOR_FONT, DEFAULT_THEME,
                    DEFAULT_UI_FALLBACKS, DEFAULT_UI_FONT, format_font_list, make_font, parse_font_families)
from .math_palette import CATEGORIES, fill_operands, matrix
from .editor import char_index, units
from .jobs import RenderQueue


def spin(low, high, value):
    box = QSpinBox()
    box.setRange(low, high)
    box.setValue(value)
    return box


def buttons(dialog, layout, label):
    row = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    row.button(QDialogButtonBox.Ok).setText(label)
    row.button(QDialogButtonBox.Cancel).setText("キャンセル")
    row.accepted.connect(dialog.accept)
    row.rejected.connect(dialog.reject)
    layout.addWidget(row)


class EquationDialog(QDialog):
    patterns = {
        "分数": (("分子", "分母"), "frac({}, {})"),
        "平方根": (("被開平数",), "sqrt({})"),
        "上付き": (("底", "指数"), "({})^({})"),
        "下付き": (("文字", "添字"), "({})_({})"),
        "総和": (("下限", "上限", "項"), "sum_({})^({}) {}"),
        "積分": (("下限", "上限", "被積分関数", "積分変数"), "integral_({})^({}) {} dif {}"),
        "行列": (("第1行", "第2行"), "mat({}; {})"),
    }

    def __init__(self, original="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("数式エディター")
        self.resize(780, 660)
        layout = QVBoxLayout(self)
        self.display = QCheckBox("独立した行に表示")
        self.display.setChecked(not original or (original[1:2].isspace() and original[-2:-1].isspace()))
        row = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.addItems(self.patterns)
        self.show_fields = QCheckBox("構造化入力")
        row.addWidget(self.show_fields)
        row.addStretch()
        row.addWidget(self.display)
        layout.addLayout(row)
        self.replacing = False
        self.draft = False
        panel = QWidget()
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.addWidget(self.kind)
        self.fields = QFormLayout()
        panel_layout.addLayout(self.fields)
        layout.addWidget(panel)
        self.show_fields.toggled.connect(panel.setVisible)
        panel.hide()
        self.inputs = []
        self.kind.currentTextChanged.connect(self.rebuild)
        self.rebuild()
        self.apply_structure = QPushButton("構造を数式に追加")
        self.apply_structure.clicked.connect(self.append_structure)
        panel_layout.addWidget(self.apply_structure)
        layout.addWidget(QLabel("Typst 数式"))
        self.source = QPlainTextEdit(original[1:-1].strip() if original else "")
        self.load_structure(self.source.toPlainText())
        self.show_fields.setChecked(self.replacing)
        self.source.installEventFilter(self)
        self.source.setMinimumHeight(70)
        layout.addWidget(self.source, 1)
        self.palette = QTabWidget()
        self.palette.setUsesScrollButtons(True)
        self.palette.setMinimumHeight(130)
        layout.addWidget(self.palette, 2)
        for category, entries in CATEGORIES.items():
            page = QWidget()
            grid = QGridLayout(page)
            grid.setAlignment(Qt.AlignTop)
            for index, entry in enumerate(entries):
                btn = QPushButton(entry.label)
                artwork = ASSETS / "math" / (entry.name + ".svg")
                if artwork.is_file():
                    btn.setIcon(QIcon(str(artwork)))
                    btn.setIconSize(QSize(54, 30))
                    btn.setText("")
                btn.setMinimumHeight(38)
                btn.setAccessibleName(entry.name)
                btn.setToolTip(entry.tooltip)
                btn.setAutoDefault(False)
                btn.clicked.connect(lambda checked=False, entry=entry: self.palette_insert(entry))
                grid.addWidget(btn, index // 6, index % 6)
            if category == "ベクトル・行列":
                controls = QHBoxLayout()
                self.matrix_rows, self.matrix_cols = spin(1, 100, 2), spin(1, 100, 2)
                for text, box in (("行", self.matrix_rows), ("列", self.matrix_cols)):
                    controls.addWidget(QLabel(text))
                    controls.addWidget(box)
                add = QPushButton("行列を挿入")
                add.setToolTip("指定した行・列で mat(...) を挿入")
                add.clicked.connect(lambda: self.palette_insert())
                controls.addWidget(add)
                grid.addLayout(controls, grid.rowCount(), 0, 1, 6)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.palette.addTab(scroll, category)
        self.preview = QSvgWidget()
        self.preview.renderer().setAspectRatioMode(Qt.KeepAspectRatio)
        self.preview.setFixedHeight(74)
        layout.addWidget(self.preview)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons(self, layout, "文書に反映")
        self.queue = RenderQueue(self)
        self.queue.done.connect(self.rendered)
        self.timer = QTimer(self, interval=250, singleShot=True)
        self.timer.timeout.connect(self.render)
        self.source.textChanged.connect(self.source_edited)
        self.display.toggled.connect(self.timer.start)
        self.timer.start()

    def load_structure(self, source):
        # Rehydrate ordinary Typst function calls without converting through LaTeX.
        match = re.fullmatch(r"(frac|sqrt|mat)\((.*)\)", source, re.S)
        if match:
            kind = {"frac": "分数", "sqrt": "平方根", "mat": "行列"}[match[1]]
            values = self.split_args(match[2], ";" if kind == "行列" else ",")
        else:
            values = self.split_args(source, "/")
            kind = "分数"
            if len(values) != 2:
                for key, operator in (("上付き", "^"), ("下付き", "_")):
                    values = self.split_args(source, operator)
                    if len(values) == 2:
                        kind = key
                        break
                else:
                    return
        if len(values) != len(self.patterns[kind][0]):
            return
        self.kind.setCurrentText(kind)
        for field, value in zip(self.inputs, values):
            field.setText(value.strip())
        self.replacing = True
        self.apply_structure.setText("数式の構造を更新")

    @staticmethod
    def split_args(value, separator):
        parts, depth, start = [], 0, 0
        quoted = escaped = False
        for i, ch in enumerate(value):
            if escaped:
                escaped = False
            elif ch == chr(92):
                escaped = True
            elif ch == '"':
                quoted = not quoted
            elif not quoted:
                if ch in "([{":
                    depth += 1
                elif ch in ")]}":
                    depth -= 1
                elif depth == 0 and ch == separator:
                    parts.append(value[start:i])
                    start = i + 1
        return [*parts, value[start:]]

    def source_edited(self):
        self.replacing = self.draft = False
        self.apply_structure.setText("構造を数式に追加")
        self.timer.start()

    def field_edited(self):
        self.draft = True
        self.timer.start()

    def eventFilter(self, watched, event):
        if watched is self.source and event.type() == QEvent.FocusIn and self.draft:
            self.append_structure()
        return super().eventFilter(watched, event)

    def rebuild(self):
        if self.draft:
            self.append_structure()
        self.field_kind = self.kind.currentText()
        while self.fields.rowCount():
            self.fields.removeRow(0)
        self.inputs = []
        for label in self.patterns[self.kind.currentText()][0]:
            field = QLineEdit()
            field.setPlaceholderText(label)
            field.textEdited.connect(self.field_edited)
            self.fields.addRow(label, field)
            self.inputs.append(field)

    def insert(self, cursor, fragment, caret):
        start = cursor.selectionStart()
        cursor.insertText(fragment)
        cursor.setPosition(start + units(fragment[:caret]))
        self.source.setTextCursor(cursor)
        self.source.setFocus()

    def palette_insert(self, entry=None):
        if self.draft:
            self.append_structure()
        cursor = self.source.textCursor()
        selected = cursor.selectedText().replace("\u2029", "\n")
        body = self.source.toPlainText()
        left = body[:char_index(body, cursor.selectionStart())]
        right = body[char_index(body, cursor.selectionEnd()):]
        if entry is None:
            entry = matrix(self.matrix_rows.value(), self.matrix_cols.value())
        after_base = bool(left and (left[-1].isalnum() or left[-1] in ")]}"))
        fragment, caret = entry.insertion(selected, after_base=after_base)
        if left[-1:].isalnum() and fragment[:1].isalnum():
            fragment = " " + fragment
            caret += 1
        if fragment[-1:].isalnum() and right[:1].isalnum():
            if caret == len(fragment):
                caret += 1
            fragment += " "
        self.insert(cursor, fragment, caret)

    def structure(self):
        fields = [w.text().strip() for w in self.inputs]
        return fill_operands(self.patterns[self.field_kind][1].split("{}"), fields)

    def append_structure(self):
        fragment, caret = self.structure()
        self.draft = False
        replacing = self.replacing
        cursor = self.source.textCursor()
        if replacing:
            cursor.select(QTextCursor.Document)
        self.insert(cursor, fragment, caret)
        if replacing:
            self.replacing = True
            self.apply_structure.setText("数式の構造を更新")

    def value(self):
        pad = " " if self.display.isChecked() else ""
        body = self.source.toPlainText()
        if self.draft:
            fragment, _ = self.structure()
            if self.replacing:
                body = fragment
            else:
                cur = self.source.textCursor()
                body = body[:char_index(body, cur.selectionStart())] + fragment + body[char_index(body, cur.selectionEnd()):]
        return "$" + pad + body.strip() + pad + "$"

    def render(self):
        self.queue.submit(None, None, '#set page(width:auto, height:auto, margin:5pt, fill:rgb("202925"))\n#set text(size:18pt, fill:rgb("e4eae4"))\n' + self.value())

    def rendered(self, seq, svg, error, source_map):
        if svg:
            self.preview.load(svg)
            self.preview.renderer().setAspectRatioMode(Qt.KeepAspectRatio)
        self.preview.setVisible(bool(svg))
        self.note.setText(("プレビュー: " + error.splitlines()[0]) if error else "")

    def accept(self):
        if self.draft:
            self.append_structure()
        if self.source.toPlainText().strip():
            super().accept()
        else:
            self.source.setFocus()

    def done(self, result):
        self.timer.stop()
        self.queue.stop()
        super().done(result)


class TableDialog(QDialog):
    def __init__(self, parent=None, original=None):
        super().__init__(parent)
        self.original = original
        self.options = []
        self.source = None
        self.setWindowTitle("表を編集" if original is not None else "表を作成")
        self.resize(560, 350)
        layout = QVBoxLayout(self)
        if original is None:
            values, header = [[("", False)] * 3 for _ in range(3)], True
        else:
            grid = table_grid(original)
            if grid is None:
                layout.addWidget(QLabel("この表は Typst ソースで編集できます。"))
                self.source = QPlainTextEdit(original)
                layout.addWidget(self.source)
                buttons(self, layout, "表を更新")
                return
            values, header, self.options = grid
        row = QHBoxLayout()
        self.rows, self.cols = spin(1, 100, len(values)), spin(1, 32, len(values[0]))
        for text, field in [("行", self.rows), ("列", self.cols)]:
            row.addWidget(QLabel(text))
            row.addWidget(field)
        self.header = QCheckBox("先頭行を見出しにする")
        self.header.setChecked(header)
        row.addWidget(self.header)
        layout.addLayout(row)
        self.cells = QTableWidget(self.rows.value(), self.cols.value())
        for r, cells in enumerate(values):
            for c, (content, markup) in enumerate(cells):
                item = QTableWidgetItem(content)
                if markup:
                    item.setData(Qt.UserRole, True)
                    item.setToolTip("Typst のセル内容を編集")
                self.cells.setItem(r, c, item)
        self.cells.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.rows.valueChanged.connect(self.cells.setRowCount)
        self.cols.valueChanged.connect(self.cells.setColumnCount)
        layout.addWidget(self.cells)
        self.initial_grid = self.grid_source()
        buttons(self, layout, "表を更新" if original is not None else "表を挿入")

    def grid_source(self):
        rows, markup_cells = [], set()
        for r in range(self.rows.value()):
            row = []
            for c in range(self.cols.value()):
                item = self.cells.item(r, c)
                row.append(item.text() if item else "")
                if item and item.data(Qt.UserRole):
                    markup_cells.add((r, c))
            rows.append(row)
        return table_source(rows, self.header.isChecked(), markup_cells=markup_cells, options=self.options)

    def value(self):
        if self.source is not None:
            return self.source.toPlainText()
        result = self.grid_source()
        if self.original is not None:
            if result == self.initial_grid:
                return self.original
            if not self.original.startswith("#"):
                return result.removeprefix("#")
        return result


DEFAULTS = dict(
    font=DEFAULT_EDITOR_FONT,
    font_fallbacks=DEFAULT_EDITOR_FALLBACKS,
    size=13,
    ui_font=DEFAULT_UI_FONT,
    ui_font_fallbacks=DEFAULT_UI_FALLBACKS,
    ui_size=10,
    tab=2, guides=True, numbers=True, wrap=True, indent=True, completion=True,
    live=True, delay=450, autosave=True, format=True, compile=True, width=88,
    paper="墨", theme=DEFAULT_THEME, hl=False, zoom="幅に合わせる",
)


class FontStackEditor(QWidget):
    """Primary font + ordered fallback family editor with live preview."""

    def __init__(self, primary: str, fallbacks: str, size_box: QSpinBox, parent=None):
        super().__init__(parent)
        self.size_box = size_box
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        primary_row = QHBoxLayout()
        primary_row.setContentsMargins(0, 0, 0, 0)
        primary_row.addWidget(QLabel("メイン"))
        self.primary_combo = QFontComboBox()
        self.primary_combo.setEditable(True)
        self.primary_combo.setInsertPolicy(QComboBox.NoInsert)
        self.primary_combo.setCurrentText(primary)
        primary_row.addWidget(self.primary_combo, 1)
        primary_row.addWidget(QLabel("サイズ (pt)"))
        primary_row.addWidget(size_box)
        layout.addLayout(primary_row)

        fb_label = QLabel("フォールバック（上から順に適用・ドラッグまたはボタンで並び替え）")
        fb_label.setObjectName("sub")
        layout.addWidget(fb_label)

        self.fallback_list = QListWidget()
        self.fallback_list.setMaximumHeight(92)
        self.fallback_list.setDragDropMode(QAbstractItemView.InternalMove)
        self.fallback_list.setDefaultDropAction(Qt.MoveAction)
        for family in parse_font_families("", fallbacks):
            self.fallback_list.addItem(family)
        layout.addWidget(self.fallback_list)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(5)
        self.add_combo = QFontComboBox()
        self.add_combo.setEditable(True)
        self.add_combo.setInsertPolicy(QComboBox.NoInsert)
        controls.addWidget(self.add_combo, 1)
        self.add_btn = QPushButton("追加")
        self.add_btn.setAutoDefault(False)
        self.add_btn.clicked.connect(self.add_fallback)
        controls.addWidget(self.add_btn)
        self.up_btn = QPushButton("↑")
        self.up_btn.setAutoDefault(False)
        self.up_btn.setToolTip("優先順位を上げる")
        self.up_btn.clicked.connect(lambda: self.move_selected(-1))
        controls.addWidget(self.up_btn)
        self.down_btn = QPushButton("↓")
        self.down_btn.setAutoDefault(False)
        self.down_btn.setToolTip("優先順位を下げる")
        self.down_btn.clicked.connect(lambda: self.move_selected(1))
        controls.addWidget(self.down_btn)
        self.remove_btn = QPushButton("削除")
        self.remove_btn.setAutoDefault(False)
        self.remove_btn.clicked.connect(self.remove_selected)
        controls.addWidget(self.remove_btn)
        layout.addLayout(controls)

        self.sample = QLabel("AaBbCc 0123 日本語テキスト $x^2 + y^2$")
        self.sample.setTextFormat(Qt.PlainText)
        self.sample.setWordWrap(True)
        layout.addWidget(self.sample)

        self.primary_combo.currentTextChanged.connect(self.update_preview)
        self.size_box.valueChanged.connect(self.update_preview)
        self.fallback_list.model().rowsMoved.connect(self.update_preview)
        self.update_preview()

    def add_fallback(self, family: str | None = None):
        name = (family if isinstance(family, str) else self.add_combo.currentText()).strip()
        if not name:
            return
        existing = [self.fallback_list.item(i).text() for i in range(self.fallback_list.count())]
        if name not in existing:
            self.fallback_list.addItem(name)
            self.fallback_list.setCurrentRow(self.fallback_list.count() - 1)
            self.update_preview()

    def move_selected(self, delta: int):
        row = self.fallback_list.currentRow()
        if row < 0:
            return
        target = row + delta
        if not 0 <= target < self.fallback_list.count():
            return
        item = self.fallback_list.takeItem(row)
        self.fallback_list.insertItem(target, item)
        self.fallback_list.setCurrentRow(target)
        self.update_preview()

    def remove_selected(self):
        row = self.fallback_list.currentRow()
        if row >= 0:
            self.fallback_list.takeItem(row)
            self.update_preview()

    def set_fallbacks(self, fallbacks: str | list[str]):
        self.fallback_list.clear()
        for family in parse_font_families("", fallbacks):
            self.fallback_list.addItem(family)
        self.update_preview()

    def primary(self) -> str:
        return self.primary_combo.currentText().strip()

    def fallbacks(self) -> str:
        items = [self.fallback_list.item(i).text() for i in range(self.fallback_list.count())]
        return format_font_list(items)

    def update_preview(self, *_):
        self.sample.setFont(make_font(self.primary(), self.fallbacks(), self.size_box.value()))


class SettingsDialog(QDialog):
    def __init__(self, prefs, parent=None):
        super().__init__(parent)
        self.setWindowTitle("環境設定")
        self.resize(580, 520)
        outer = QVBoxLayout(self)
        tabs = QTabWidget()
        outer.addWidget(tabs)
        self.widgets = {}

        # Font tab (Editor & UI fonts with fallback lists)
        font_tab = QWidget()
        font_outer = QVBoxLayout(font_tab)
        editor_group = QGroupBox("エディターフォント")
        editor_layout = QVBoxLayout(editor_group)
        editor_size = spin(*RANGES["size"], prefs["size"])
        self.editor_font_editor = FontStackEditor(
            prefs.get("font", DEFAULTS["font"]),
            prefs.get("font_fallbacks", DEFAULTS["font_fallbacks"]),
            editor_size,
            editor_group,
        )
        editor_layout.addWidget(self.editor_font_editor)
        font_outer.addWidget(editor_group)

        ui_group = QGroupBox("UI フォント")
        ui_layout = QVBoxLayout(ui_group)
        ui_size = spin(*RANGES["ui_size"], prefs.get("ui_size", DEFAULTS["ui_size"]))
        self.ui_font_editor = FontStackEditor(
            prefs.get("ui_font", DEFAULTS["ui_font"]),
            prefs.get("ui_font_fallbacks", DEFAULTS["ui_font_fallbacks"]),
            ui_size,
            ui_group,
        )
        ui_layout.addWidget(self.ui_font_editor)
        font_outer.addWidget(ui_group)
        font_outer.addStretch()

        self.widgets["size"] = editor_size
        self.widgets["ui_size"] = ui_size
        tabs.addTab(font_tab, "フォント")

        groups = [
            ("エディター", [("tab", "タブ幅"), ("numbers", "行番号"), ("wrap", "長い行の折り返し"),
             ("indent", "自動インデント"), ("guides", "インデントガイド"), ("completion", "入力時の補完"),
             ("theme", "カラーパレット"), ("paper", "原稿エディターの背景")]),
            ("プレビュー", [("live", "入力時に自動更新"), ("delay", "更新までの待機 (ms)"), ("zoom", "初期倍率")]),
            ("ファイル", [("autosave", "フォーカスを外したときに保存"), ("format", "保存時に Typstyle で整形"),
             ("width", "整形の行幅"), ("compile", "保存時にコンパイル"), ("hl", "新規文書で typ-hl を既定にする")])]
        for page, items in groups:
            panel = QWidget()
            form = QFormLayout(panel)
            tabs.addTab(panel, page)
            for key, label in items:
                value = prefs[key]
                if isinstance(value, bool):
                    box = QCheckBox()
                    box.setChecked(value)
                elif key in ("paper", "zoom", "theme"):
                    box = QComboBox()
                    box.addItems(CHOICES[key])
                    box.setCurrentText(value)
                else:
                    box = spin(*RANGES[key], value)
                self.widgets[key] = box
                form.addRow(label, box)

        shortcut_tab = QWidget()
        shortcut_outer = QVBoxLayout(shortcut_tab)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        shortcut_panel = QWidget()
        shortcut_form = QFormLayout(shortcut_panel)
        current_shortcuts = DEFAULT_SHORTCUTS | (prefs.get("shortcuts") or {})
        self.shortcut_widgets = {}
        for key, label in SHORTCUT_LABELS.items():
            row_widget = QWidget()
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(6)
            edit = QKeySequenceEdit(QKeySequence(current_shortcuts.get(key, "")))
            edit.setMaximumSequenceLength(1)
            clear_btn = QPushButton("クリア")
            clear_btn.setAutoDefault(False)
            clear_btn.clicked.connect(edit.clear)
            row_layout.addWidget(edit, 1)
            row_layout.addWidget(clear_btn)
            self.shortcut_widgets[key] = edit
            shortcut_form.addRow(label, row_widget)
        scroll.setWidget(shortcut_panel)
        shortcut_outer.addWidget(scroll, 1)
        reset_row = QHBoxLayout()
        reset_row.addStretch()
        reset_btn = QPushButton("既定に戻す")
        reset_btn.setAutoDefault(False)
        reset_btn.clicked.connect(self.reset_shortcuts)
        reset_row.addWidget(reset_btn)
        shortcut_outer.addLayout(reset_row)
        tabs.addTab(shortcut_tab, "ショートカット")
        buttons(self, outer, "設定を保存")

    def reset_shortcuts(self):
        for key, edit in self.shortcut_widgets.items():
            edit.setKeySequence(QKeySequence(DEFAULT_SHORTCUTS[key]))

    def accept(self):
        seen = {}
        for key, edit in self.shortcut_widgets.items():
            seq = edit.keySequence().toString()
            if not seq:
                continue
            if seq in seen:
                QMessageBox.warning(
                    self,
                    "ショートカットの重複",
                    f"「{SHORTCUT_LABELS[seen[seq]]}」と「{SHORTCUT_LABELS[key]}」に同じショートカット ({seq}) が割り当てられています。",
                )
                return
            seen[seq] = key
        super().accept()

    def values(self):
        result = {
            "font": self.editor_font_editor.primary() or DEFAULTS["font"],
            "font_fallbacks": self.editor_font_editor.fallbacks(),
            "ui_font": self.ui_font_editor.primary() or DEFAULTS["ui_font"],
            "ui_font_fallbacks": self.ui_font_editor.fallbacks(),
        }
        for k, w in self.widgets.items():
            if isinstance(w, QCheckBox):
                result[k] = w.isChecked()
            elif isinstance(w, QSpinBox):
                result[k] = w.value()
            else:
                result[k] = w.currentText()
        result["shortcuts"] = {k: w.keySequence().toString() for k, w in self.shortcut_widgets.items()}
        return result


class ThemeDialog(QDialog):
    colors = {"background": "背景", "header-bg": "ヘッダー", "border": "枠線", "inline-bg": "インライン背景",
              "diff-add": "追加行", "diff-remove": "削除行"}

    def __init__(self, source, parent=None):
        super().__init__(parent)
        self.setWindowTitle("typ-hl の設定")
        layout = QVBoxLayout(self)
        self.source = QPlainTextEdit(source)
        self.source.setMinimumWidth(460)
        grid = QGridLayout()
        for i, (key, label) in enumerate(self.colors.items()):
            btn = QPushButton(label)
            btn.clicked.connect(lambda checked=False, key=key: self.pick_color(key))
            grid.addWidget(btn, i // 3, i % 3)
        layout.addLayout(grid)
        form = QFormLayout()
        self.family = QLineEdit()
        fonts = re.search(r"(?m)^#let code-font = (.+)$", source)
        if fonts:
            self.family.setText(", ".join(re.findall(r'"([^"]+)"', fonts[1])))
        self.family.setPlaceholderText("Noto Sans Mono CJK JP, DejaVu Sans Mono")
        self.family.editingFinished.connect(self.set_fonts)
        form.addRow("コードフォント", self.family)
        size = QDoubleSpinBox()
        size.setRange(0.2, 5)
        size.setSingleStep(.1)
        size.setSuffix(" em")
        current = re.search(r"(?m)^#let code-size = ([.\d]+)em", source)
        size.setValue(float(current[1]) if current else 1.2)
        size.valueChanged.connect(lambda value: self.set_variable("code-size", f"{value:g}em"))
        form.addRow("文字サイズ", size)
        layout.addLayout(form)
        layout.addWidget(QLabel("theme.typ"))
        layout.addWidget(self.source)
        buttons(self, layout, "テーマを保存")

    def set_variable(self, key, expression):
        text = self.source.toPlainText()
        text, count = re.subn(rf"(?m)^#let {key} = .+$", lambda _: f"#let {key} = {expression}", text, count=1)
        if count:
            self.source.setPlainText(text)

    def set_fonts(self):
        families = [json.dumps(x.strip(), ensure_ascii=False) for x in self.family.text().split(",") if x.strip()]
        if families and self.family.isModified():
            self.set_variable("code-font", "(" + ", ".join(families) + ",)")
            self.family.setModified(False)

    def pick_color(self, key):
        color = QColorDialog.getColor(parent=self)
        if not color.isValid():
            return
        text = self.source.toPlainText()
        pattern = rf"(?m)^(\s*{re.escape(key)}:\s*)[^,\n]+"
        text, count = re.subn(pattern, lambda m: m[1] + f'rgb("{color.name()}")', text, count=1)
        if count:
            self.source.setPlainText(text)
