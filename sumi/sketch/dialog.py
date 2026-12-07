"""Modal drawing workspace with a non-blocking Typst label inspector."""

import json
from uuid import uuid4

from PySide6.QtCore import QEvent, QLockFile, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core import atomic_write, math_span
from ..dialogs import EquationDialog
from ..editor import Editor
from .canvas import Canvas
from .document import BACKGROUNDS, DEFAULT_TEXT, SHAPES, item, new_document, validate
from .geometry import outline
from .mapping import Mapping
from .pen_buttons import BUTTON_NAMES, PenButtons
from .preferences import ACTIONS, OPTIONS, RANGES, TOOLS
from .render import Labels, export_svg
from .storage import draft_path, encoded, read_pair, save_pair
from .templates import CATEGORIES, stencil


def button(layout, title, callback):
    widget = QPushButton(title)
    widget.setAutoDefault(False)
    widget.clicked.connect(lambda: callback())
    layout.addWidget(widget)
    return widget


def menu_button(layout, title):
    btn = QToolButton()
    btn.setText(title)
    btn.setPopupMode(QToolButton.InstantPopup)
    menu = QMenu(btn)
    btn.setMenu(menu)
    layout.addWidget(btn)
    return menu


def template_icon(name):
    path = QPainterPath()
    for obj in stencil(name):
        path.addPath(outline(obj))
    pix = QPixmap(72, 48)
    pix.fill(QColor("#fffef9"))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    r = path.boundingRect()
    scale = min(64 / max(1, r.width()), 40 / max(1, r.height()))
    painter.translate(36, 24)
    painter.scale(scale, scale)
    painter.translate(-r.center())
    painter.fillPath(path, QColor("#25382e"))
    painter.end()
    return QIcon(pix)


class LabelEditor(Editor):
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.modifiers() and not self.preedit:
            self.completer.popup().hide()
        super().keyPressEvent(event)

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and getattr(self, "preedit", False):
            event.accept()
            return True
        return super().event(event)

    def canInsertFromMimeData(self, mime):
        return mime.hasText()

    def insertFromMimeData(self, mime):
        self.insertPlainText(mime.text())

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        menu.addAction("数式パレット…", self.equation)
        menu.exec(event.globalPos())
        menu.deleteLater()

    def equation(self):
        cur = self.expression_cursor(math_span)
        dialog = EquationDialog(cur.selectedText() if cur else "", self)
        if dialog.exec():
            cur = cur or self.textCursor()
            cur.insertText(dialog.value())
            self.setTextCursor(cur)
        dialog.deleteLater()
        self.setFocus()


class SketchDialog(QDialog):
    def __init__(self, source, target, preferences, parent=None):
        super().__init__(parent)
        self.source, self.target, self.settings = source, target, preferences
        self.prefs = preferences.values
        self.expected = None
        if target:
            doc, self.expected = read_pair(target)
        else:
            doc = new_document(
                dict(
                    width=self.prefs["canvas_width"],
                    height=self.prefs["canvas_height"],
                    **{k: self.prefs[k] for k in ("background", "spacing", "guides")},
                )
            )
        self.setWindowTitle("手書き図 — " + source.name)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.setModal(True)
        self.resize(1050, 700)
        self.draft = draft_path(source, target)
        self.draft.parent.mkdir(parents=True, exist_ok=True)
        self.lock = QLockFile(str(self.draft) + ".lock")
        self.lock.setStaleLockTime(0)
        if not self.lock.tryLock(0):
            raise ValueError("この文書の手書き下書きは別のウィンドウで開かれています。")
        self.dirty = False
        self.saved_path = None
        self.edited = self.original_label = None
        self.labels = Labels(self)
        self.canvas = Canvas(doc, self.labels, self.prefs, self)
        self.mapping = Mapping(self, self.canvas)
        self.render_timer = QTimer(self, singleShot=True, interval=150)
        self.render_timer.timeout.connect(self.render)
        self.draft_timer = QTimer(self, interval=self.prefs["autosave_seconds"] * 1000)
        self.draft_timer.timeout.connect(self.autosave)
        self.fields = {}
        self.build()
        self.bind_keys()
        self.canvas_buttons = PenButtons(self.canvas, lambda name: self.pen_action(name, False))
        self.text_buttons = PenButtons(self.editor.viewport(), lambda name: self.pen_action(name, True))
        self.canvas.changed.connect(self.modified)
        self.canvas.selectionChanged.connect(self.selection)
        self.canvas.editText.connect(self.edit_label)
        self.canvas.beforePress.connect(self.finish_label)
        self.canvas.gestureStarted.connect(self.gesture_keys)
        self.canvas.gestureEnded.connect(self.gesture_keys)
        self.labels.changed.connect(self.rendered)
        self.mapping.changed.connect(self.mapping_changed)
        self.render()
        self.selection()

    def build(self):
        outer = QVBoxLayout(self)
        bar = QHBoxLayout()
        outer.addLayout(bar)
        self.tool_menu = menu_button(bar, "ツール")
        for key, title in TOOLS.items():
            if key != "template":
                self.tool_menu.addAction(title, lambda k=key: self.choose(k))
        for key in ("select", "pen", "eraser", "text"):
            button(bar, TOOLS[key], lambda k=key: self.choose(k))
        templates = menu_button(bar, "テンプレート")
        for category, names in CATEGORIES.items():
            sub = templates.addMenu(category)
            for name in names:
                sub.addAction(template_icon(name), name, lambda n=name: self.pick_template(n))
        edit = menu_button(bar, "編集")
        commands = self.commands()
        edit.aboutToShow.connect(self.finish_label)
        for key in ("undo", "redo", "copy", "paste", "duplicate", "delete"):
            edit.addAction(ACTIONS[key], commands[key])
        edit.addSeparator()
        for title, callback in [
            ("グループ化", lambda: self.canvas.group(True)),
            ("グループ解除", lambda: self.canvas.group(False)),
            ("最前面へ", lambda: self.canvas.arrange(True)),
            ("最背面へ", lambda: self.canvas.arrange(False)),
            ("変形…", self.transform),
        ]:
            edit.addAction(title, callback)
        view = menu_button(bar, "表示")
        for key in ("zoom_in", "zoom_out", "zoom_reset", "fit"):
            view.addAction(ACTIONS[key], commands[key])
        view.addAction("ショートカット設定…", self.configure_keys)
        bar.addStretch()
        self.map_button = button(bar, "Global Mode", self.mapping.toggle)
        self.map_button.setEnabled(self.mapping.enabled)
        self.map_button.setToolTip("ペンタブレットの入力領域を切り替えます（Hyprland）")
        button(bar, "詳細", self.toggle_details)
        body = QHBoxLayout()
        outer.addLayout(body, 1)
        body.addWidget(self.canvas, 1)
        self.panel = QScrollArea()
        self.panel.setWidgetResizable(True)
        self.panel.setFixedWidth(290)
        body.addWidget(self.panel)
        props = QWidget()
        self.panel.setWidget(props)
        side = QVBoxLayout(props)
        self.text_box = QWidget()
        txt = QVBoxLayout(self.text_box)
        txt.setContentsMargins(0, 0, 0, 0)
        txt.addWidget(QLabel("Typst テキスト"))
        self.editor = LabelEditor()
        self.editor.setMinimumHeight(105)
        self.editor.numbers = False
        self.editor.textChanged.connect(self.typing)
        txt.addWidget(self.editor)
        button(txt, "数式パレット…", self.editor.equation)
        controls = QHBoxLayout()
        txt.addLayout(controls)
        button(controls, "テキスト確定", self.finish_label)
        button(controls, "取消", lambda: self.finish_label(False))
        side.addWidget(self.text_box)
        self.text_box.hide()
        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        side.addLayout(self.form)
        self.color = QPushButton()
        self.color.setAutoDefault(False)
        self.color.clicked.connect(self.pick_color)
        self.form.addRow("色", self.color)
        self.set_color_button(self.prefs["color"])
        self.numeric("width", "線幅")
        self.numeric("opacity", "不透明度")
        self.check("pressure", "筆圧を反映")
        self.numeric("smoothing", "平滑化")
        self.presets = QComboBox()
        self.form.addRow("ペンプリセット", self.presets)
        self.update_presets()
        self.presets.activated.connect(self.use_preset)
        self.register_preset = QPushButton("現在の色・線幅を登録")
        self.register_preset.setAutoDefault(False)
        self.register_preset.clicked.connect(self.add_preset)
        self.form.addRow(self.register_preset)
        self.select_field("erase_mode", "消去方式", OPTIONS["erase_mode"])
        self.numeric("eraser_size", "消しゴム径")
        self.check("grid_snap", "方眼にスナップ")
        self.check("angle_snap", "角度にスナップ")
        self.numeric("angle", "角度間隔（度）")
        self.check("square", "矩形を正方形に制約")
        self.select_field("background", "用紙", BACKGROUNDS)
        self.check("guides", "ガイドを表示")
        for k, label in [
            ("spacing", "ガイド間隔"),
            ("canvas_width", "用紙幅"),
            ("canvas_height", "用紙高さ"),
            ("size", "文字サイズ"),
            ("box_width", "文字枠幅（0 は自動）"),
        ]:
            self.numeric(k, label)
        font = QLineEdit(self.prefs["font"])
        self.fields["font"] = font
        font.editingFinished.connect(
            lambda: self.set_preference("font", font.text().strip() or self.prefs["font"])
        )
        self.form.addRow("フォント", font)
        self.select_field("align", "文字揃え", OPTIONS["align"])
        self.numeric("aspect", "タブレット縦横比")
        self.numeric("autosave_seconds", "下書き保存間隔（秒）")
        side.addStretch()
        self.panel.setVisible(self.prefs["details"])
        foot = QHBoxLayout()
        outer.addLayout(foot)
        self.tool_label = QLabel("ペン")
        foot.addWidget(self.tool_label)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        foot.addWidget(self.status, 1)
        button(foot, "キャンセル", self.reject)
        self.save_button = button(foot, "更新" if self.target else "確定・挿入", self.accept)

    def numeric(self, key, title):
        low, high = RANGES[key]
        widget = (
            QSpinBox()
            if isinstance(self.prefs[key], int)
            and key not in ("width", "opacity", "smoothing", "size", "box_width", "aspect")
            else QDoubleSpinBox()
        )
        widget.setRange(low, high)
        if isinstance(widget, QDoubleSpinBox):
            widget.setSingleStep(0.1 if high <= 5 else 0.5)
        widget.setKeyboardTracking(False)
        widget.setValue(self.prefs[key])
        self.form.addRow(title, widget)
        self.fields[key] = widget
        widget.valueChanged.connect(lambda v: self.set_preference(key, v))

    def select_field(self, key, title, options):
        widget = QComboBox()
        widget.addItems(options)
        widget.setCurrentText(self.prefs[key])
        self.form.addRow(title, widget)
        self.fields[key] = widget
        widget.currentTextChanged.connect(lambda v: self.set_preference(key, v))

    def check(self, key, title):
        widget = QCheckBox(title)
        widget.setChecked(self.prefs[key])
        self.form.addRow(widget)
        self.fields[key] = widget
        widget.toggled.connect(lambda v: self.set_preference(key, v))

    def set_field(self, key, v):
        w = self.fields[key]
        with QSignalBlocker(w):
            if isinstance(w, QLineEdit):
                w.setText(v)
            elif isinstance(w, QComboBox):
                w.setCurrentText(v)
            elif isinstance(w, QCheckBox):
                w.setChecked(v)
            else:
                w.setValue(v)

    def selection(self):
        selected = self.canvas.chosen() if self.canvas.tool in ("select", "lasso") else []
        obj = self.edited or (selected[0] if selected else None)
        tool = self.canvas.tool
        kinds = {o["kind"] for o in selected}
        pen = tool == "pen" or "stroke" in kinds
        text = self.edited is not None or tool == "text" or "text" in kinds
        lines = pen or tool in (*SHAPES, "template") or bool(kinds - {"text"})
        self.form.setRowVisible(self.color, text or lines)
        self.form.setRowVisible(self.presets, pen)
        self.form.setRowVisible(self.register_preset, pen)
        for key, visible in {
            "width": lines,
            "opacity": text or lines,
            "pressure": pen,
            "smoothing": pen,
            "eraser_size": tool == "eraser",
            "erase_mode": tool == "eraser",
            "square": tool == "rectangle",
            "angle": tool in SHAPES,
            "angle_snap": tool in SHAPES,
            "grid_snap": tool in (*SHAPES, "template"),
            **dict.fromkeys(DEFAULT_TEXT, text),
            "aspect": self.mapping.enabled,
        }.items():
            self.form.setRowVisible(self.fields[key], visible)
        canvas = self.canvas.doc["canvas"]
        for k, field in [
            ("canvas_width", "width"),
            ("canvas_height", "height"),
            ("background", "background"),
            ("spacing", "spacing"),
            ("guides", "guides"),
        ]:
            self.set_field(k, canvas[field])
        for k in ("color", "width", "opacity", "pressure", "smoothing", *DEFAULT_TEXT):
            value = self.prefs[k]
            if obj:
                value = obj["style"].get(k, obj.get(k, value))
            if k == "color":
                self.set_color_button(value)
            else:
                self.set_field(k, value)

    def set_preference(self, key, value):
        self.settings.set(key, value)
        if key == "color":
            self.set_color_button(value)
        if key in ("canvas_width", "canvas_height", "spacing", "background", "guides"):
            name = {"canvas_width": "width", "canvas_height": "height"}.get(key, key)
            self.canvas.commit("用紙設定", canvas=self.canvas.doc["canvas"] | {name: value})
        elif key == "autosave_seconds":
            self.draft_timer.setInterval(value * 1000)
        elif key in ("width", "color", "pressure", "smoothing", "opacity", *DEFAULT_TEXT):

            def change(o):
                if key in DEFAULT_TEXT:
                    return dict(o, **{key: value}) if o["kind"] == "text" else o
                return dict(o, style=o["style"] | {key: value})

            if self.edited:
                self.edited = change(self.edited)
                self.update_label()
            elif self.canvas.tool in ("select", "lasso"):
                self.canvas.change_selected(change, "書式変更")

    def set_color_button(self, color):
        self.color.setText(color)
        self.color.setStyleSheet(f"border-left: 14px solid {color}")

    def pick_color(self):
        color = QColorDialog.getColor(QColor(self.color.text()), self, "ペン・文字色")
        if color.isValid():
            self.set_preference("color", color.name())

    def update_presets(self):
        self.presets.clear()
        self.presets.addItems([f"{c}  ·  {w:g}" for c, w in self.prefs["presets"]])

    def add_preset(self):
        preset = [self.color.text(), self.fields["width"].value()]
        presets = self.prefs["presets"]
        if preset not in presets and len(presets) < 64:
            self.settings.set("presets", presets + [preset])
            self.update_presets()

    def use_preset(self, index):
        color, width = self.prefs["presets"][index]
        self.set_preference("color", color)
        self.set_preference("width", width)
        self.set_field("width", width)

    def toggle_details(self):
        if self.edited:
            self.finish_label()
        self.panel.setVisible(self.panel.isHidden())
        self.settings.set("details", not self.panel.isHidden())

    def pick_template(self, name):
        self.canvas.template = name
        self.choose("template")

    def choose(self, key):
        self.finish_label()
        self.canvas.choose(key)
        self.canvas.setFocus()
        self.tool_label.setText(self.canvas.template if key == "template" else TOOLS[key])
        self.selection()

    def transform(self):
        if not self.canvas.selected:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("選択範囲を変形")
        form = QFormLayout(dialog)
        fields = []
        for label, lo, hi, initial in [
            ("回転（度）", -360, 360, 0),
            ("幅（%）", 1, 10000, 100),
            ("高さ（%）", 1, 10000, 100),
        ]:
            spin = QDoubleSpinBox()
            spin.setRange(lo, hi)
            spin.setValue(initial)
            form.addRow(label, spin)
            fields.append(spin)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        form.addRow(box)
        box.accepted.connect(dialog.accept)
        box.rejected.connect(dialog.reject)
        if dialog.exec():
            a, x, y = (s.value() for s in fields)
            self.canvas.rotate_scale(a, x / 100, y / 100)

    def commands(self):
        c = self.canvas
        return {
            **{k: (lambda key=k: self.choose(key)) for k in TOOLS},
            "commit": self.accept,
            "cancel": self.reject,
            "mapping": self.mapping.toggle,
            "undo": c.history.undo,
            "redo": c.history.redo,
            "copy": c.copy,
            "paste": c.paste,
            "duplicate": lambda: c.clone(c.chosen()),
            "delete": c.delete,
            "zoom_in": lambda: c.zoom(1.25),
            "zoom_out": lambda: c.zoom(0.8),
            "zoom_reset": lambda: c.zoom(1 / c.scale),
            "fit": lambda: c.fit(True),
            "text_commit": self.finish_label,
            "text_cancel": lambda: self.finish_label(False),
        }

    def bind_keys(self):
        for a in getattr(self, "actions_by_key", {}).values():
            a.parent().removeAction(a)
            a.deleteLater()
        self.actions_by_key = {}
        for key, callback in self.commands().items():
            target = self.editor if key in ("text_commit", "text_cancel") else self.canvas
            action = QAction(ACTIONS[key], target)
            action.setShortcut(QKeySequence(self.prefs["shortcuts"][key]))
            action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            action.triggered.connect(lambda checked=False, fn=callback: fn())
            target.addAction(action)
            self.actions_by_key[key] = action

    def pen_action(self, name, text):
        for key, action in self.actions_by_key.items():
            if (key in ("text_commit", "text_cancel")) == text and self.prefs["pen_buttons"][key] == name:
                if not action.isEnabled() or (text and self.editor.preedit):
                    return lambda: None
                return action.trigger
        return None

    def gesture_keys(self):
        for action in self.actions_by_key.values():
            action.setEnabled(not self.canvas.gesture)

    def configure_keys(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("手書きショートカット")
        outer = QVBoxLayout(dialog)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        form = QFormLayout(body)
        outer.insertWidget(0, QLabel("ペンボタン欄でボタンを押すか、一覧から選択してください。"))
        fields = {}
        pen_fields = {}
        for key, title in ACTIONS.items():
            field = QKeySequenceEdit(QKeySequence(self.prefs["shortcuts"][key]))
            field.setEnabled(key not in self.settings.overrides.get("shortcuts", {}))
            row = QHBoxLayout()
            row.addWidget(field, 1)
            pen = QComboBox()
            pen.setAccessibleName(title + "のペンボタン")
            pen.addItem("未割り当て", "")
            for button_name in BUTTON_NAMES.values():
                pen.addItem(button_name.replace("Button", "Button "), button_name)
            pen.setCurrentIndex(pen.findData(self.prefs["pen_buttons"][key]))
            pen.setEnabled(key not in self.settings.overrides.get("pen_buttons", {}))
            PenButtons(pen, lambda name, w=pen: lambda: w.setCurrentIndex(w.findData(name)))
            row.addWidget(pen)
            form.addRow(title, row)
            fields[key] = field
            pen_fields[key] = pen
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        outer.addWidget(box)

        def save():
            result = {k: f.keySequence().toString() for k, f in fields.items()}
            buttons = {k: f.currentData() for k, f in pen_fields.items()}
            parent = self.parentWidget()
            occupied = (
                {
                    a.shortcut().toString()
                    for a in parent.actions()
                    if a != getattr(parent, "sketch_action", None) and a.shortcut()
                }
                if parent
                else set()
            )
            for scope in (
                ("text_commit", "text_cancel"),
                set(ACTIONS) - {"open", "text_commit", "text_cancel"},
            ):
                used = [result[k] for k in scope if result[k]]
                used_buttons = [buttons[k] for k in scope if buttons[k]]
                if len(set(used_buttons)) != len(used_buttons):
                    QMessageBox.warning(dialog, "ペンボタン", "同じ操作範囲でペンボタンが重複しています。")
                    return
                if len(set(used)) != len(used) or result["open"] in occupied:
                    QMessageBox.warning(dialog, "ショートカット", "同じ操作範囲でキーが重複しています。")
                    return
            self.settings.set("shortcuts", result)
            self.settings.set("pen_buttons", buttons)
            self.bind_keys()
            dialog.accept()

        box.accepted.connect(save)
        box.rejected.connect(dialog.reject)
        dialog.resize(590, 530)
        dialog.exec()

    def edit_label(self, original, pos):
        self.finish_label()
        self.original_label = original
        self.edited = original or item(
            "text",
            style=self.canvas.style(),
            source="",
            transform=[1, 0, 0, 1, pos.x(), pos.y()],
            **{k: self.prefs[k] for k in DEFAULT_TEXT},
        )
        with QSignalBlocker(self.editor):
            self.editor.setPlainText(self.edited["source"])
        self.canvas.overlay = self.edited
        self.panel.show()
        self.text_box.show()
        self.selection()
        self.editor.setFocus()
        self.canvas.update()

    def typing(self):
        if self.edited:
            self.edited = dict(self.edited, source=self.editor.toPlainText())
            self.update_label()

    def update_label(self):
        self.canvas.overlay = self.edited
        self.modified()
        self.canvas.update()

    def snapshot(self):
        doc = self.canvas.doc
        if not self.edited:
            return doc
        objects = [self.edited if o["id"] == self.edited["id"] else o for o in doc["objects"]]
        if self.original_label is None:
            objects.append(self.edited)
        return dict(doc, objects=objects)

    def finish_label(self, keep=True):
        if self.edited is None:
            return
        doc = self.snapshot()
        previous = self.original_label
        value = self.edited
        self.edited = self.original_label = self.canvas.overlay = None
        self.text_box.hide()
        if keep and (value["source"].strip() or previous):
            self.canvas.commit("テキスト編集", objects=doc["objects"])
        self.canvas.setFocus()
        self.render()
        self.selection()
        self.canvas.update()

    def modified(self):
        self.dirty = True
        self.render_timer.start()
        if not self.draft_timer.isActive():
            self.draft_timer.start()

    def render(self):
        self.render_timer.stop()
        self.labels.update(self.snapshot()["objects"])
        self.rendered()

    def rendered(self):
        message = next(iter(self.labels.errors.values()), "")
        if not message and self.labels.active:
            message = "テキストを組版中…"
        self.status.setText(message.splitlines()[0] if message else "")
        self.status.setToolTip(message)
        self.canvas.update()

    def autosave(self):
        if self.dirty:
            try:
                atomic_write(self.draft, encoded(dict(document=self.snapshot(), expected=self.expected)))
                self.dirty = False
            except (ValueError, OSError) as exc:
                self.status.setText("下書きの保存に失敗しました。" + str(exc))
                return False
        return True

    def exec(self):
        if self.draft.exists():
            try:
                record = json.loads(self.draft.read_bytes())
                doc = validate(record["document"])
                expected = record["expected"]
                if self.target and doc["id"] != self.target.stem:
                    raise ValueError("下書きの対象が一致しません。")
                choice = QMessageBox.question(
                    self,
                    "手書きの下書き",
                    "前回の下書きから再開しますか？",
                    QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                    QMessageBox.Yes,
                )
                if choice == QMessageBox.Cancel:
                    self.done(QDialog.Rejected)
                    return QDialog.Rejected
                if choice == QMessageBox.Yes:
                    self.expected = expected
                    if not self.target:
                        # A prior session can end after publishing the pair but before inserting
                        # its reference. Preserve that asset if the recovered draft is edited.
                        asset = self.source.parent / "assets" / (doc["id"] + ".svg")
                        if any(asset.with_suffix(s).exists() for s in (".svg", ".json", ".transaction")):
                            doc = dict(doc, id=new_document()["id"])
                    self.canvas.install(doc)
                else:
                    self.draft.rename(self.draft.with_suffix("." + uuid4().hex + ".json"))
            except (ValueError, OSError, KeyError) as exc:
                QMessageBox.warning(self, "下書きの復旧", str(exc))
                self.done(QDialog.Rejected)
                return QDialog.Rejected
        QTimer.singleShot(0, lambda: (self.canvas.fit(), self.canvas.setFocus()))
        return super().exec()

    def accept(self):
        if self.editor.preedit or self.canvas.gesture:
            return
        self.finish_label()
        if self.canvas.poly:
            self.canvas.finish_poly()
        self.render()
        doc = self.canvas.doc
        target = self.target or self.source.parent / "assets" / (doc["id"] + ".svg")
        try:
            drawing = export_svg(doc, self.labels)
            save_pair(target, doc, drawing, self.expected)
        except (ValueError, OSError) as exc:
            self.autosave()
            self.status.setText(str(exc))
            return
        self.saved_path = target
        try:
            self.draft.unlink(missing_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "下書きの削除", str(exc))
        super().accept()

    def reject(self):
        if self.edited:
            self.finish_label()
        if not self.autosave():
            if (
                QMessageBox.question(
                    self,
                    "下書きを保存できません",
                    "変更を破棄して閉じますか？",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
        super().reject()

    def mapping_changed(self, error):
        self.map_button.setText("Canvas Mode" if self.mapping.active else "Global Mode")
        if error:
            self.autosave()
            self.status.setText(error)

    def event(self, event):
        if event.type() in (QEvent.WindowDeactivate, QEvent.Hide) and hasattr(self, "mapping"):
            self.mapping.disable()
        return super().event(event)

    def done(self, result):
        self.mapping.close()
        self.render_timer.stop()
        self.draft_timer.stop()
        self.labels.worker.stop()
        self.lock.unlock()
        super().done(result)
