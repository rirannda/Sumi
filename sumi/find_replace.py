"""Inline find & replace bar with optional regular expressions."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .editor import char_index, units


def compile_pattern(query: str, *, use_regex: bool = False, case_sensitive: bool = False) -> re.Pattern[str]:
    flags = 0 if case_sensitive else re.IGNORECASE
    if use_regex:
        flags |= re.MULTILINE
        return re.compile(query, flags)
    return re.compile(re.escape(query), flags)


def find_all_matches(
    text: str,
    query: str,
    *,
    use_regex: bool = False,
    case_sensitive: bool = False,
) -> list[re.Match[str]]:
    if not query:
        return []
    pattern = compile_pattern(query, use_regex=use_regex, case_sensitive=case_sensitive)
    return list(pattern.finditer(text))


def expand_replacement(match: re.Match[str], replacement: str, *, use_regex: bool = False) -> str:
    if use_regex:
        return match.expand(replacement)
    return replacement


def _match_utf16_spans(text: str, matches: list[re.Match[str]]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    char_pos = 0
    utf16_pos = 0
    for match in matches:
        start_char = match.start()
        end_char = match.end()
        if start_char > char_pos:
            utf16_pos += units(text[char_pos:start_char])
        elif start_char < char_pos:
            utf16_pos = units(text[:start_char])
        start_u16 = utf16_pos
        end_u16 = start_u16 + units(text[start_char:end_char])
        spans.append((start_u16, end_u16))
        char_pos = end_char
        utf16_pos = end_u16
    return spans


def replace_all_text(
    text: str,
    query: str,
    replacement: str,
    *,
    use_regex: bool = False,
    case_sensitive: bool = False,
) -> tuple[str, int]:
    if not query:
        return text, 0
    pattern = compile_pattern(query, use_regex=use_regex, case_sensitive=case_sensitive)
    if use_regex:
        return pattern.subn(replacement, text)
    return pattern.subn(lambda _: replacement, text)


class _SearchLineEdit(QLineEdit):
    shiftReturnPressed = Signal()
    escapePressed = Signal()

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key_Escape:
            self.escapePressed.emit()
            event.accept()
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and (event.modifiers() & Qt.ShiftModifier):
            self.shiftReturnPressed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class FindReplaceBar(QWidget):
    """Inline find and replace bar displayed above the source editor."""

    statusMessage = Signal(str)

    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.setObjectName("findBar")
        self.editor = editor
        self._matches: list[re.Match[str]] = []
        self._current_index = -1
        self._match_bg = QColor(143, 188, 159, 55)
        self._active_bg = QColor(143, 188, 159, 130)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(5)

        # Row 1: Find controls
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(5)

        self.find_input = _SearchLineEdit(self)
        self.find_input.setObjectName("findInput")
        self.find_input.setPlaceholderText("検索…")
        self.find_input.textChanged.connect(self._on_query_changed)
        self.find_input.returnPressed.connect(self.find_next)
        self.find_input.shiftReturnPressed.connect(self.find_prev)
        self.find_input.escapePressed.connect(self.close_bar)
        row1.addWidget(self.find_input, 1)

        self.case_btn = QToolButton(self)
        self.case_btn.setObjectName("findCaseButton")
        self.case_btn.setText("Aa")
        self.case_btn.setToolTip("大文字と小文字を区別")
        self.case_btn.setCheckable(True)
        self.case_btn.toggled.connect(self._on_query_changed)
        row1.addWidget(self.case_btn)

        self.regex_btn = QToolButton(self)
        self.regex_btn.setObjectName("findRegexButton")
        self.regex_btn.setText(".*")
        self.regex_btn.setToolTip("正規表現を使用")
        self.regex_btn.setCheckable(True)
        self.regex_btn.toggled.connect(self._on_query_changed)
        row1.addWidget(self.regex_btn)

        self.prev_btn = QToolButton(self)
        self.prev_btn.setText("↑")
        self.prev_btn.setToolTip("前を検索 (Shift+Enter)")
        self.prev_btn.clicked.connect(self.find_prev)
        row1.addWidget(self.prev_btn)

        self.next_btn = QToolButton(self)
        self.next_btn.setText("↓")
        self.next_btn.setToolTip("次を検索 (Enter)")
        self.next_btn.clicked.connect(self.find_next)
        row1.addWidget(self.next_btn)

        self.count_label = QLabel("", self)
        self.count_label.setObjectName("sub")
        self.count_label.setMinimumWidth(68)
        self.count_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row1.addWidget(self.count_label)

        self.close_btn = QToolButton(self)
        self.close_btn.setText("×")
        self.close_btn.setToolTip("閉じる (Esc)")
        self.close_btn.clicked.connect(self.close_bar)
        row1.addWidget(self.close_btn)
        outer.addLayout(row1)

        # Row 2: Replace controls
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(5)

        self.replace_input = _SearchLineEdit(self)
        self.replace_input.setObjectName("replaceInput")
        self.replace_input.setPlaceholderText("置換…（正規表現時は \\1 等を使用可）")
        self.replace_input.returnPressed.connect(self.replace_current)
        self.replace_input.escapePressed.connect(self.close_bar)
        row2.addWidget(self.replace_input, 1)

        self.replace_btn = QPushButton("置換", self)
        self.replace_btn.setObjectName("replaceOneButton")
        self.replace_btn.setAutoDefault(False)
        self.replace_btn.clicked.connect(self.replace_current)
        row2.addWidget(self.replace_btn)

        self.replace_all_btn = QPushButton("すべて置換", self)
        self.replace_all_btn.setObjectName("replaceAllButton")
        self.replace_all_btn.setAutoDefault(False)
        self.replace_all_btn.clicked.connect(self.replace_all)
        row2.addWidget(self.replace_all_btn)
        outer.addLayout(row2)

        self.editor.textChanged.connect(self._on_document_changed)
        self.hide()

    def apply_theme(self, theme: dict):
        accent = QColor(theme["accent"])
        self._match_bg = QColor(accent.red(), accent.green(), accent.blue(), 55 if theme["dark"] else 75)
        self._active_bg = QColor(accent.red(), accent.green(), accent.blue(), 135 if theme["dark"] else 145)
        if self.isVisible():
            self._update_highlights()

    def _selection_is_active_match(self) -> bool:
        if not self._matches:
            return False
        text = self.editor.toPlainText()
        cur = self.editor.textCursor()
        sel_start = char_index(text, cur.selectionStart())
        sel_end = char_index(text, cur.selectionEnd())
        return any(m.start() == sel_start and m.end() == sel_end for m in self._matches)

    def open_find(self, *, focus_replace: bool = False):
        cur = self.editor.textCursor()
        selected = cur.selectedText().replace("\u2029", "\n")
        keep_query = self.isVisible() and (
            (focus_replace and bool(self.find_input.text())) or self._selection_is_active_match()
        )
        if selected and "\n" not in selected and not keep_query:
            self.find_input.blockSignals(True)
            self.find_input.setText(selected)
            self.find_input.blockSignals(False)
        self.show()
        self.refresh_matches(jump=False)
        if focus_replace and self.find_input.text():
            self.replace_input.setFocus()
            self.replace_input.selectAll()
        else:
            self.find_input.setFocus()
            self.find_input.selectAll()
        self._sync_editable_state()

    def close_bar(self):
        self.hide()
        self._matches = []
        self._current_index = -1
        self.editor.set_search_highlights([])
        self.editor.setFocus()

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key_Escape:
            self.close_bar()
            event.accept()
            return
        super().keyPressEvent(event)

    def _sync_editable_state(self):
        editable = not self.editor.isReadOnly()
        self.replace_input.setEnabled(editable)
        self.replace_btn.setEnabled(editable)
        self.replace_all_btn.setEnabled(editable)

    def _on_document_changed(self):
        if self.isVisible():
            self.refresh_matches(jump=False)

    def _on_query_changed(self, *_):
        if self.isVisible():
            self.refresh_matches(jump=True)

    def refresh_matches(self, *, jump: bool = False):
        self._sync_editable_state()
        query = self.find_input.text()
        if not query:
            self._matches = []
            self._current_index = -1
            self.count_label.setText("")
            self.count_label.setToolTip("")
            self.editor.set_search_highlights([])
            return
        text = self.editor.toPlainText()
        try:
            self._matches = find_all_matches(
                text,
                query,
                use_regex=self.regex_btn.isChecked(),
                case_sensitive=self.case_btn.isChecked(),
            )
        except re.error as exc:
            self._matches = []
            self._current_index = -1
            self.count_label.setText("正規表現エラー")
            self.count_label.setToolTip(str(exc))
            self.editor.set_search_highlights([])
            return

        self.count_label.setToolTip("")
        if not self._matches:
            self._current_index = -1
            self.count_label.setText("0 件")
            self.editor.set_search_highlights([])
            return

        cur = self.editor.textCursor()
        sel_start = char_index(text, cur.selectionStart())
        sel_end = char_index(text, cur.selectionEnd())
        exact = next(
            (i for i, m in enumerate(self._matches) if m.start() == sel_start and m.end() == sel_end),
            -1,
        )
        if exact >= 0:
            self._current_index = exact
        elif jump:
            idx = next((i for i, m in enumerate(self._matches) if m.start() >= sel_start), 0)
            self._select_match(idx, text)
            return
        else:
            self._current_index = next((i for i, m in enumerate(self._matches) if m.start() >= sel_start), 0)

        self._update_count_label()
        self._update_highlights(text)

    def _update_count_label(self):
        total = len(self._matches)
        if total == 0:
            self.count_label.setText("0 件")
        elif 0 <= self._current_index < total:
            self.count_label.setText(f"{self._current_index + 1} / {total}")
        else:
            self.count_label.setText(f"{total} 件")

    def _update_highlights(self, text: str | None = None):
        if not self._matches:
            self.editor.set_search_highlights([])
            return
        if text is None:
            text = self.editor.toPlainText()
        doc = self.editor.document()
        selections: list[QTextEdit.ExtraSelection] = []
        spans = _match_utf16_spans(text, self._matches[:2000])
        for i, (start, end) in enumerate(spans):
            if start == end:
                continue
            cur = QTextCursor(doc)
            cur.setPosition(start)
            cur.setPosition(end, QTextCursor.KeepAnchor)
            extra = QTextEdit.ExtraSelection()
            extra.cursor = cur
            extra.format.setBackground(self._active_bg if i == self._current_index else self._match_bg)
            selections.append(extra)
        self.editor.set_search_highlights(selections)

    def _select_match(self, index: int, text: str | None = None):
        if not self._matches:
            return
        if text is None:
            text = self.editor.toPlainText()
        index = index % len(self._matches)
        self._current_index = index
        match = self._matches[index]
        start = units(text[:match.start()])
        end = start + units(match.group(0))
        cur = self.editor.textCursor()
        cur.setPosition(start)
        cur.setPosition(end, QTextCursor.KeepAnchor)
        self.editor.setTextCursor(cur)
        self.editor.centerCursor()
        self._update_count_label()
        self._update_highlights(text)

    def find_next(self):
        if not self.find_input.text():
            return False
        self.refresh_matches(jump=False)
        if not self._matches:
            self.statusMessage.emit("一致する文字列がありません")
            return False
        text = self.editor.toPlainText()
        cur = self.editor.textCursor()
        sel_start = char_index(text, cur.selectionStart())
        sel_end = char_index(text, cur.selectionEnd())
        exact = next(
            (i for i, m in enumerate(self._matches) if m.start() == sel_start and m.end() == sel_end),
            -1,
        )
        if exact >= 0:
            next_idx = (exact + 1) % len(self._matches)
        else:
            next_idx = next((i for i, m in enumerate(self._matches) if m.start() >= sel_end), 0)
        self._select_match(next_idx, text)
        return True

    def find_prev(self):
        if not self.find_input.text():
            return False
        self.refresh_matches(jump=False)
        if not self._matches:
            self.statusMessage.emit("一致する文字列がありません")
            return False
        text = self.editor.toPlainText()
        cur = self.editor.textCursor()
        sel_start = char_index(text, cur.selectionStart())
        sel_end = char_index(text, cur.selectionEnd())
        exact = next(
            (i for i, m in enumerate(self._matches) if m.start() == sel_start and m.end() == sel_end),
            -1,
        )
        if exact >= 0:
            prev_idx = (exact - 1) % len(self._matches)
        else:
            prev_idx = len(self._matches) - 1
            for i in range(len(self._matches) - 1, -1, -1):
                if self._matches[i].start() < sel_start:
                    prev_idx = i
                    break
        self._select_match(prev_idx, text)
        return True

    def replace_current(self) -> bool:
        if self.editor.isReadOnly() or not self.find_input.text():
            return False
        self.refresh_matches(jump=False)
        if not self._matches:
            self.statusMessage.emit("一致する文字列がありません")
            return False
        text = self.editor.toPlainText()
        cur = self.editor.textCursor()
        sel_start = char_index(text, cur.selectionStart())
        sel_end = char_index(text, cur.selectionEnd())
        match = next((m for m in self._matches if m.start() == sel_start and m.end() == sel_end), None)
        if match is None:
            return self.find_next()
        try:
            replacement = expand_replacement(match, self.replace_input.text(), use_regex=self.regex_btn.isChecked())
        except re.error as exc:
            self.count_label.setText("置換エラー")
            self.count_label.setToolTip(str(exc))
            self.statusMessage.emit(f"置換エラー: {exc}")
            return False
        cur.insertText(replacement)
        self.editor.setTextCursor(cur)
        self.refresh_matches(jump=False)
        if self._matches:
            after_pos = char_index(self.editor.toPlainText(), cur.position())
            next_idx = next((i for i, m in enumerate(self._matches) if m.start() >= after_pos), 0)
            self._select_match(next_idx)
        return True

    def replace_all(self) -> int:
        if self.editor.isReadOnly() or not self.find_input.text():
            return 0
        query = self.find_input.text()
        replacement = self.replace_input.text()
        use_regex = self.regex_btn.isChecked()
        case_sensitive = self.case_btn.isChecked()
        text = self.editor.toPlainText()
        try:
            matches = find_all_matches(text, query, use_regex=use_regex, case_sensitive=case_sensitive)
            if not matches:
                self.count_label.setText("0 件")
                self.statusMessage.emit("一致する文字列がありません")
                return 0
            replacements = [expand_replacement(m, replacement, use_regex=use_regex) for m in matches]
        except re.error as exc:
            self.count_label.setText("正規表現エラー")
            self.count_label.setToolTip(str(exc))
            self.statusMessage.emit(f"置換エラー: {exc}")
            return 0

        spans = _match_utf16_spans(text, matches)
        doc = self.editor.document()
        cur = QTextCursor(doc)
        cur.beginEditBlock()
        try:
            for (start, end), rep in zip(reversed(spans), reversed(replacements)):
                cur.setPosition(start)
                cur.setPosition(end, QTextCursor.KeepAnchor)
                cur.insertText(rep)
        finally:
            cur.endEditBlock()
        self.editor.setTextCursor(cur)
        self.refresh_matches(jump=False)
        count = len(matches)
        self.statusMessage.emit(f"{count} 件を置換しました")
        return count
