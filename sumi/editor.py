import re

from PySide6.QtCore import Qt, QRect, Signal, QStringListModel, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QTextCharFormat, QSyntaxHighlighter, QTextCursor
from PySide6.QtWidgets import QCompleter, QPlainTextEdit, QWidget
from pygments.lexers.typst import TypstLexer
from pygments.token import Comment, Generic, Keyword, Name, Number, Operator, String

from .core import math_span
from .tables import table_span
from .project import completion_index
from .completion import builtins, context_suggestions
from .style import PAPERS


def units(text):
    """QTextCursor addresses UTF-16 units, Python strings address code points."""
    return len(text.encode("utf-16-le")) // 2


def char_index(text, offset):
    return len(text.encode("utf-16-le")[:offset * 2].decode("utf-16-le", errors="ignore"))


class Highlight(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.lexers = {mode: TypstLexer(start=mode) for mode in ("markup", "math", "code")}
        self.set_colors(True)

    def set_colors(self, dark):
        self.formats = {}
        for category, light_ink, dark_ink in [
            (Comment, "#65736a", "#97aa9e"), (Keyword, "#965740", "#edac93"),
            (Name.Function, "#376d6a", "#8bd4c5"), (Name, "#465e91", "#acc8f4"),
            (String, "#54723f", "#bad99e"), (Number, "#966039", "#eac28c"),
            (Operator, "#885e53", "#dfb1aa"), (Generic.Heading, "#296452", "#a1dbb6"),
            (Generic.Strong, "#473f39", "#f0dfc7"), (Generic.Emph, "#57516e", "#d8bedf"),
        ]:
            color = dark_ink if dark else light_ink
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            fmt.setFontItalic(category in (Comment, Generic.Emph))
            if category in (Generic.Heading, Generic.Strong, Keyword):
                fmt.setFontWeight(QFont.Weight.DemiBold)
            self.formats[category] = fmt
        self.rehighlight()

    def highlightBlock(self, line):
        state = max(0, self.previousBlockState())
        if state == 2 or line.lstrip().startswith("```"):
            self.setFormat(0, units(line), self.formats[String])
            self.setCurrentBlockState(0 if (state == 2 and "```" in line) or line.count("```") >= 2 else 2)
            return
        if state == 3:
            end = line.find("*/")
            if end == -1:
                self.setFormat(0, units(line), self.formats[Comment])
                self.setCurrentBlockState(3)
                return
            prefix = line[:end + 2]
            self.setFormat(0, units(prefix), self.formats[Comment])
            line = line[end + 2:]
            offset = units(prefix)
            state = 0
        else:
            offset = 0
        for _, token, value in self.lexers["math" if state == 1 else "markup"].get_tokens_unprocessed(line):
            length = units(value)
            for group, fmt in self.formats.items():
                if token in group:
                    self.setFormat(offset, length, fmt)
                    break
            if value == "$" and token not in (Comment, String):
                state = 1 - state
            offset += length
        if re.match(r"^\s*/\*", line) and "*/" not in line:
            self.setFormat(0, units(line), self.formats[Comment])
            state = 3
        self.setCurrentBlockState(state)


WORDS = """#align #assert #bibliography #block #box #circle #cite #columns #counter #datetime
#emph #enum #equation #figure #for #footnote #grid #heading #hide #highlight #if #image
#import #include #let #line #link #list #math #numbering #outline #pad #page #pagebreak
#par #place #quote #raw #rect #ref #set #show #stack #strong #table #text #v #while
alpha beta gamma delta epsilon theta lambda mu pi rho sigma phi omega sin cos tan log
sqrt root frac sum product integral infinity limits mat vec cases abs norm arrow""".split()


class Gutter(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def paintEvent(self, event):
        e = self.editor
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(e.paper))
        block = e.firstVisibleBlock()
        top = e.blockBoundingGeometry(block).translated(e.contentOffset()).top()
        active = e.textCursor().blockNumber()
        while block.isValid() and top <= event.rect().bottom():
            height = e.blockBoundingRect(block).height()
            if block.isVisible() and top + height >= event.rect().top():
                painter.setPen(QColor(e.active_number if active == block.blockNumber() else e.number_color))
                painter.drawText(QRect(0, round(top), self.width() - 12, e.fontMetrics().height()),
                                 Qt.AlignRight | Qt.AlignVCenter, str(block.blockNumber() + 1))
            top += height
            block = block.next()


AUTO_PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"'}
SURROUND_PAIRS = {
    **AUTO_PAIRS,
    **{mark: mark for mark in ("$", "*", "_", "`", "|", "‖", "'")},
    "<": ">", "“": "”", "‘": "’", "«": "»", "‹": "›",
    "（": "）", "［": "］", "｛": "｝", "「": "」", "『": "』",
    "【": "】", "〈": "〉", "《": "》", "〔": "〕", "〖": "〗",
    "⟨": "⟩", "⌊": "⌋", "⌈": "⌉",
}


class Editor(QPlainTextEdit):
    imagePasted = Signal(object)
    editMath = Signal()
    editTable = Signal()
    editSketch = Signal()
    sketch_target = None
    lostFocus = Signal()

    def __init__(self):
        super().__init__()
        self.paper = PAPERS["墨"]
        self.guides = True
        self.active_number, self.number_color, self.guide_color = "#b6dfc4", "#93a399", "#43564a"
        self.numbers = True
        self.auto_indent = True
        self.tab_spaces = 2
        self.suggestions = True
        self.gutter = Gutter(self)
        self.highlighter = Highlight(self.document())
        self.path = self.root = None
        self.preedit = False
        self.signatures = {}
        self.builtin_names = set(WORDS) | {"#" + name for name in builtins()}
        self.names = QStringListModel(sorted(self.builtin_names), self)
        self.call_options = QStringListModel(self)
        self.call_context = None
        self.completer = QCompleter(self.names, self)
        self.refresh_timer = QTimer(self, interval=160, singleShot=True)
        self.refresh_timer.timeout.connect(self.refresh_names)
        self.textChanged.connect(self.refresh_timer.start)
        self.completer.setWidget(self)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.activated[str].connect(self.finish_completion)
        self.blockCountChanged.connect(self.update_gutter)
        self.updateRequest.connect(self.scroll_gutter)
        self.cursorPositionChanged.connect(self.gutter.update)
        self.document().setDocumentMargin(12)
        self.setAccessibleName("Typst ソースエディター")

    def set_paper(self, paper, *, dark):
        self.paper = paper
        if dark:
            ink = "#e4eae4"
            self.active_number, self.number_color, self.guide_color = "#b6dfc4", "#93a399", "#43564a"
        else:
            ink = "#303e34"
            self.active_number, self.number_color, self.guide_color = "#3a6255", "#65746b", "#c4cfc4"
        self.setStyleSheet(f"QPlainTextEdit#source {{background: {paper}; color: {ink};}}")
        self.highlighter.set_colors(dark)
        self.viewport().update()
        self.gutter.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.guides:
            return
        painter = QPainter(self.viewport())
        painter.setPen(QColor(self.guide_color))
        block = self.firstVisibleBlock()
        while block.isValid():
            origin = self.blockBoundingGeometry(block).translated(self.contentOffset()).topLeft()
            if origin.y() > event.rect().bottom():
                break
            layout = block.layout()
            if block.isVisible() and layout.lineCount():
                line = layout.lineAt(0)
                column = level_start = 0
                for i, ch in enumerate(block.text()[:line.textLength()]):
                    if ch not in " \t":
                        break
                    column += self.tab_spaces - column % self.tab_spaces if ch == "\t" else 1
                    if column % self.tab_spaces == 0:
                        x = round(origin.x() + line.cursorToX(level_start)[0]) - 1
                        top = round(origin.y() + line.y())
                        painter.drawLine(x, top, x, top + round(line.height()) - 1)
                        level_start = i + 1
            block = block.next()
        painter.end()

    def update_gutter(self):
        width = 18 + self.fontMetrics().horizontalAdvance("9") * max(2, len(str(self.blockCount()))) if self.numbers else 0
        self.setViewportMargins(width, 0, 0, 0)
        self.gutter.setGeometry(self.contentsRect().left(), self.contentsRect().top(), width, self.height())

    def scroll_gutter(self, rect, dy):
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_gutter()

    def prefix(self):
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.StartOfBlock, QTextCursor.KeepAnchor)
        match = re.search(r"#?[^\W\d][\w.-]*$|#$", cursor.selectedText())
        return match[0] if match else ""

    def finish_completion(self, word):
        cursor = self.textCursor()
        if self.completer.model() is self.call_options:
            if self.call_context is None:
                return
            context, revision, position = self.call_context
            if revision != self.document().revision() or position != cursor.position():
                return
            source = self.toPlainText()
            cursor.setPosition(units(source[:context.start]))
            cursor.setPosition(units(source[:context.end]), QTextCursor.KeepAnchor)
        else:
            cursor.setPosition(cursor.position() - units(self.prefix()), QTextCursor.KeepAnchor)
        cursor.insertText(word)
        self.setTextCursor(cursor)
        if self.suggestions and word.endswith(": "):
            QTimer.singleShot(0, self.show_completions)

    def refresh_names(self):
        self.refresh_timer.stop()
        names, self.signatures = completion_index(self.toPlainText(), self.path, self.root)
        project_names = names | {"#" + name for name in names}
        options = sorted(project_names) + sorted(self.builtin_names - project_names)
        if options != self.names.stringList():
            self.names.setStringList(options)

    def show_completions(self, explicit=False):
        if self.preedit or self.isReadOnly() or self.textCursor().hasSelection():
            self.completer.popup().hide()
            return
        source = self.toPlainText()
        position = self.textCursor().position()
        context = context_suggestions(source, char_index(source, position), self.signatures)
        prefix = self.prefix()
        if context:
            self.call_context = context, self.document().revision(), position
            if self.call_options.stringList() != context.choices:
                self.call_options.setStringList(context.choices)
            model, prefix = self.call_options, ""
        else:
            self.call_context = None
            model = self.names
            if not explicit and len(prefix) < 2:
                self.completer.popup().hide()
                return
        if self.completer.model() is not model:
            self.completer.setModel(model)
        self.completer.setCompletionPrefix(prefix)
        if not self.completer.completionCount():
            self.completer.popup().hide()
            return
        popup = self.completer.popup()
        popup.setCurrentIndex(self.completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(max(180, popup.sizeHintForColumn(0) + 30))
        self.completer.complete(rect)

    def inputMethodEvent(self, event):
        composing = self.preedit or bool(event.preeditString())
        self.preedit = bool(event.preeditString())
        self.completer.popup().hide()
        direct_commit = not composing and not event.attributes() and not (
            event.replacementStart() or event.replacementLength()
        )
        if direct_commit and self.textCursor().hasSelection() and self.type_pair(event.commitString()):
            event.accept()
            return
        super().inputMethodEvent(event)
        if event.commitString() and not self.preedit and self.suggestions:
            self.show_completions()

    def type_pair(self, key):
        if self.isReadOnly():
            return False
        cursor = self.textCursor()
        has_selection = cursor.hasSelection()
        pairs = SURROUND_PAIRS if has_selection else AUTO_PAIRS
        if (not has_selection and key in AUTO_PAIRS.values()
                and key == self.document().characterAt(cursor.position())):
            cursor.setPosition(cursor.position() + units(key))
        elif key in pairs:
            selected = cursor.selectedText().replace("\u2029", "\n")
            closing = pairs[key]
            cursor.insertText(key + selected + closing)
            cursor.setPosition(cursor.position() - units(closing))
        else:
            return False
        self.setTextCursor(cursor)
        self.completer.popup().hide()
        return True

    def keyPressEvent(self, event):
        if self.preedit:
            super().keyPressEvent(event)
            return
        modifiers = event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)
        # Windows also reports AltGr-generated text as Ctrl+Alt.
        altgr_selection = modifiers == (Qt.ControlModifier | Qt.AltModifier) and self.textCursor().hasSelection()
        had_selection = self.textCursor().hasSelection()
        if (not modifiers or altgr_selection) and self.type_pair(event.text()):
            if self.suggestions and not had_selection and event.text() in ('(', '"'):
                self.show_completions()
            return
        if self.completer.popup().isVisible() and event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab, Qt.Key_Escape):
            choice = self.completer.popup().currentIndex().data()
            self.completer.popup().hide()
            if event.key() != Qt.Key_Escape and choice:
                self.finish_completion(choice)
            event.accept()
            return
        explicit = event.key() == Qt.Key_Space and event.modifiers() == Qt.ControlModifier
        if explicit:
            self.refresh_names()
        if not explicit:
            if event.key() == Qt.Key_Tab and not event.modifiers():
                self.insertPlainText(" " * self.tab_spaces)
                return
            if self.auto_indent and event.key() == Qt.Key_Return and not event.modifiers():
                before = self.textCursor().block().text()
                indent = re.match(r"\s*", before)[0]
                super().keyPressEvent(event)
                if indent:
                    self.insertPlainText(indent)
                return
            super().keyPressEvent(event)
        if explicit or self.suggestions and (event.text() or event.key() == Qt.Key_Backspace) and not modifiers:
            self.show_completions(explicit)
        else:
            self.completer.popup().hide()

    def canInsertFromMimeData(self, mime):
        return mime.hasImage() or super().canInsertFromMimeData(mime)

    def insertFromMimeData(self, mime):
        if mime.hasImage():
            self.imagePasted.emit(mime.imageData())
        else:
            super().insertFromMimeData(mime)

    def expression_cursor(self, locate):
        text = self.toPlainText()
        cursor = self.textCursor()
        span = locate(text, char_index(text, cursor.selectionStart()), char_index(text, cursor.selectionEnd()))
        if span:
            cursor.setPosition(units(text[:span[0]]))
            cursor.setPosition(units(text[:span[1]]), QTextCursor.KeepAnchor)
            return cursor

    def contextMenuEvent(self, event):
        cursor = self.textCursor()
        hit = self.cursorForPosition(event.pos())
        if not cursor.hasSelection() or not cursor.selectionStart() <= hit.position() <= cursor.selectionEnd():
            self.setTextCursor(hit)
        menu = self.createStandardContextMenu()
        if self.expression_cursor(math_span):
            menu.addSeparator()
            action = menu.addAction("数式を GUI で編集…")
            action.triggered.connect(self.editMath.emit)
        if self.expression_cursor(table_span):
            menu.addSeparator()
            action = menu.addAction("表を GUI で編集…")
            action.triggered.connect(self.editTable.emit)
        if self.sketch_target:
            from .sketch.storage import read_pair
            try:
                target = self.sketch_target()
                if target and read_pair(target):
                    menu.addSeparator()
                    menu.addAction("手書き図を再編集…", self.editSketch.emit)
            except (OSError, ValueError):
                pass
        menu.exec(event.globalPos())
        menu.deleteLater()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() not in (Qt.PopupFocusReason, Qt.MenuBarFocusReason):
            self.lostFocus.emit()
