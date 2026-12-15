import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QSettings, QPoint, QTimer
from PySide6.QtGui import QImage, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QTableWidgetItem
from sumi.dialogs import EquationDialog, TableDialog
from sumi.editor import units
from sumi.window import Window
from sumi.style import apply_theme


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)
        cls.config = tempfile.TemporaryDirectory()
        QSettings.setDefaultFormat(QSettings.IniFormat)
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, cls.config.name)

    @classmethod
    def tearDownClass(cls):
        cls.config.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "main.typ"
        self.path.write_text("= Sample\n\nBody\n", encoding="utf-8")
        self.window = Window(self.path)
        self.window.show()
        self.editor = self.window.editor
        self.wait(lambda: self.window.pdf.pageCount() == 1)

    def tearDown(self):
        self.window.editor.document().setModified(False)
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.tmp.cleanup()

    def wait(self, predicate):
        deadline = time.monotonic() + 15
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            QTest.qWait(15)
        self.assertTrue(predicate(), self.window.error.toPlainText())

    def test_live_compile_error_recovery_and_clipboard(self):
        self.window.prefs["delay"] = 100
        self.editor.moveCursor(QTextCursor.End)
        self.editor.insertPlainText("#not-defined-here()")
        self.wait(lambda: not self.window.error.isHidden())
        self.assertIn("unknown variable", self.window.error.toPlainText())
        self.assertNotIn("#not-defined", self.path.read_text())
        self.editor.undo()
        self.wait(self.window.error.isHidden)
        image = QImage(12, 12, QImage.Format_RGB32)
        image.fill(Qt.darkGreen)
        self.app.clipboard().setImage(image)
        QTest.keyClick(self.editor, Qt.Key_V, Qt.ControlModifier)
        self.assertIn('#image("assets/image-', self.editor.toPlainText())
        self.assertEqual(len(list(self.path.parent.glob("assets/*.png"))), 1)
        self.window.blur_save()
        self.assertEqual(self.editor.toPlainText(), self.path.read_text(encoding="utf-8"))
        self.wait(lambda: self.window.info.text().endswith("完了"))

    def test_gui_math_replaces_selection_after_unicode_and_commits_field_edits(self):
        self.editor.setPlainText("🌿 start $frac(a, b)$ end")
        cursor = self.editor.textCursor()
        cursor.setPosition(units("🌿 start $fr"))
        self.editor.setTextCursor(cursor)
        def change():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, EquationDialog):
                dialog.inputs[1].selectAll()
                QTest.keyClicks(dialog.inputs[1], "sqrt(c)")
                dialog.accept()
        QTimer.singleShot(45, change)
        self.window.math(edit=True)
        self.assertIn("$frac(a, sqrt(c))$ end", self.editor.toPlainText())

    def test_bidirectional_preview_sync_after_zoom_and_scroll(self):
        from PySide6.QtCore import QPointF

        self.window.prefs["live"] = False
        phrase = "Repeated sentence on this page."
        source = ("// 🌿 multi-page source\n= First page\n\n*" + phrase + "*\n\n#pagebreak()\n"
                  "= Second page\n\n_" + phrase + "_")
        self.editor.setPlainText(source)
        self.window.compile()
        view = self.window.view
        self.wait(lambda: self.window.pdf.pageCount() == 2 and view.source_map is not None)
        self.editor.setFocus()
        for zoom in ("幅に合わせる", "ページ全体", "100%"):
            with self.subTest(zoom=zoom):
                self.window.set_zoom(zoom)
                cur = self.editor.textCursor()
                cur.movePosition(QTextCursor.Start)
                self.editor.setTextCursor(cur)
                self.assertEqual(view.marker.page, 0)
                offset = units(source[:source.rindex(phrase)])
                cur.setPosition(offset)
                self.editor.setTextCursor(cur)
                self.assertEqual((view.marker.page, view.marker.offset), (1, offset))
                self.assertTrue(view.viewport().rect().contains(view.viewport_rect(view.marker).center().toPoint()))

                # Get a different character from Qt's actual PDF selection API.
                doc = self.window.pdf
                index = doc.getAllText(1).text().index("sentence")
                center = doc.getSelectionAtIndex(1, index, 1).boundingRectangle().center()
                rect = view.page_layout()[1]
                point_size = doc.pagePointSize(1)
                hit = rect.topLeft() - view.scroll_offset() + QPointF(
                    center.x() * rect.width() / point_size.width(),
                    center.y() * rect.height() / point_size.height())
                QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=hit.toPoint())
                self.assertEqual(self.editor.textCursor().position(), units(source[:source.rindex("sentence")]))
                self.assertTrue(self.editor.hasFocus())
                QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=hit.toPoint() + QPointF(0, 22).toPoint())
                self.assertEqual(self.editor.textCursor().position(), units(source[:source.rindex("sentence")]))

        # The last successful PDF stays visible on error, but it must not move
        # a cursor in a newer source snapshot. A subsequent compile restores sync.
        self.editor.moveCursor(QTextCursor.End)
        self.editor.insertPlainText("\n#unknown-command()")
        self.assertIsNone(view.source_map)
        self.window.compile()
        self.wait(lambda: not self.window.error.isHidden())
        pos = self.editor.textCursor().position()
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=hit.toPoint())
        self.assertEqual(self.editor.textCursor().position(), pos)
        self.window.prefs.update(live=True, delay=100)
        self.editor.undo()
        self.wait(lambda: view.source_map is not None)
        self.assertEqual(view.marker.page, 1)
        self.editor.insertPlainText("\n#pagebreak()\nThird page.")
        self.wait(lambda: view.marker is not None and view.marker.page == 2)
        self.assertTrue(view.viewport().rect().contains(view.viewport_rect(view.marker).center().toPoint()))

    def test_table_insert_and_current_snapshot_pdf_export(self):
        self.editor.moveCursor(QTextCursor.End)
        def cells():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, TableDialog):
                dialog.cells.setItem(0, 0, QTableWidgetItem("列名"))
                dialog.accept()
        QTimer.singleShot(40, cells)
        self.window.table()
        self.assertIn("列名", self.editor.toPlainText())
        self.editor.insertPlainText("\n#pagebreak()\nPage two")
        target = self.path.with_suffix(".pdf")
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "PDF")):
            self.window.export_pdf()
        self.wait(target.exists)
        from PySide6.QtPdf import QPdfDocument
        pdf = QPdfDocument()
        pdf.load(str(target))
        self.assertEqual(pdf.pageCount(), 2)
        pdf.close()

    def test_right_click_reopens_table_and_replaces_only_its_call(self):
        from PySide6.QtGui import QContextMenuEvent
        from PySide6.QtWidgets import QMenu
        from sumi.core import table_source

        self.window.prefs["autosave"] = False
        original = table_source([["名前", "値"], ["🌿", 'x"]']], True)
        prefix = "前🌿 #table([別の表])\n"
        suffix = " 後"
        self.editor.setPlainText(prefix + original + suffix)
        cur = self.editor.textCursor()
        cur.setPosition(units(prefix))
        cur.setPosition(units(prefix + original), QTextCursor.KeepAnchor)
        self.editor.setTextCursor(cur)
        hit = self.editor.cursorRect(cur).center()
        event = QContextMenuEvent(QContextMenuEvent.Mouse, hit, self.editor.viewport().mapToGlobal(hit))

        observed = []
        def edit():
            dialog = self.app.activeModalWidget()
            observed.append((dialog.rows.value(), dialog.cols.value(), dialog.header.isChecked(),
                             dialog.cells.item(1, 1).text()))
            dialog.rows.setValue(3)
            dialog.header.setChecked(False)
            dialog.cells.item(0, 1).setText("新しい値")
            dialog.cells.setItem(2, 0, QTableWidgetItem("追加"))
            dialog.accept()

        def choose():
            menu = self.app.activePopupWidget()
            if isinstance(menu, QMenu):
                action = next((a for a in menu.actions() if a.text() == "表を GUI で編集…"), None)
                if action is None:
                    menu.close()
                    return
                QTimer.singleShot(0, edit)
                QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())

        QTimer.singleShot(40, choose)
        self.app.sendEvent(self.editor.viewport(), event)
        self.assertEqual(observed, [(2, 2, True, 'x"]')])
        expected = table_source([["名前", "新しい値"], ["🌿", 'x"]'], ["追加", ""]], False)
        self.assertEqual(self.editor.toPlainText(), prefix + expected + suffix)
        self.editor.undo()
        self.assertEqual(self.editor.toPlainText(), prefix + original + suffix)

    def test_handwritten_table_keeps_formatting_and_markup(self):
        original = '#table(columns: 2, fill: luma(90%), [*見出し*], [$x$])'
        dialog = TableDialog(self.window, original)
        self.assertEqual(dialog.value(), original)
        dialog.cells.item(0, 1).setText("$y + 1$")
        updated = dialog.value()
        self.assertIn("fill: luma(90%)", updated)
        self.assertIn("[*見出し*], [$y + 1$]", updated)
        dialog.reject()

    def test_complex_table_source_and_cancel_preserve_markup(self):
        source = '#table(columns: 2, table.cell(colspan: 2)[*見出し*])'
        self.editor.setPlainText(source)
        self.editor.moveCursor(QTextCursor.Start)
        seen = []
        def cancel():
            dialog = self.app.activeModalWidget()
            seen.append(dialog.source.toPlainText())
            dialog.source.setPlainText("#table([別])")
            dialog.reject()
        QTimer.singleShot(0, cancel)
        self.window.table(edit=True)
        self.assertEqual(seen, [source])
        self.assertEqual(self.editor.toPlainText(), source)

    def test_external_edit_is_preserved_on_automatic_save(self):
        self.path.write_text("External", encoding="utf-8")
        self.editor.insertPlainText("local")
        self.assertFalse(self.window.save(automatic=True))
        self.assertEqual(self.path.read_text(), "External")
        self.assertTrue(self.editor.document().isModified())

    def test_new_file_with_highlighter_and_gui_theme_edit(self):
        from PySide6.QtWidgets import QCheckBox, QLineEdit
        from sumi.dialogs import ThemeDialog
        target = self.path.parent / "new.typ"
        def choose():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, QFileDialog):
                box = next(b for b in dialog.findChildren(QCheckBox) if b.text() == "typ-hl を導入する")
                box.setChecked(True)
                dialog.findChild(QLineEdit, "fileNameEdit").setText(target.name)
                dialog.accept()
        QTimer.singleShot(60, choose)
        self.window.new_file()
        self.assertTrue(target.samefile(self.window.path), (target, self.window.path))
        self.assertIn("#show: hl-init", target.read_text(encoding="utf-8"))
        def edit_theme():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, ThemeDialog):
                dialog.family.selectAll()
                QTest.keyClicks(dialog.family, "DejaVu Sans Mono")
                dialog.family.editingFinished.emit()
                dialog.accept()
        QTimer.singleShot(45, edit_theme)
        self.window.hl_theme()
        theme = (self.path.parent / "typ-hl/theme.typ").read_text(encoding="utf-8")
        self.assertIn('#let code-font = ("DejaVu Sans Mono",)', theme)
        self.wait(lambda: self.window.pdf.pageCount() == 1)

    def test_completion_and_focus_loss_save(self):
        self.editor.moveCursor(QTextCursor.End)
        self.editor.setFocus()
        QTest.keyClicks(self.editor, "#ima")
        self.assertEqual(self.editor.completer.currentCompletion(), "#image")
        self.editor.finish_completion(self.editor.completer.currentCompletion())
        self.editor.completer.popup().hide()
        self.editor.insertPlainText('("missing.png")')
        self.assertIn("#image", self.editor.toPlainText())
        self.window.tree.setFocus()
        self.wait(lambda: "#image" in self.path.read_text(encoding="utf-8"))

    def test_palette_preserves_cursor_draft_preview_and_undo(self):
        from PySide6.QtWidgets import QPushButton
        from sumi.math_palette import CATEGORIES
        dialog = EquationDialog("$frac(a, b)$", self.window)
        dialog.show()
        try:
            def click(name):
                button = next(b for b in dialog.palette.currentWidget().findChildren(QPushButton)
                              if b.accessibleName() == name)
                QTest.mouseClick(button, Qt.LeftButton)
            self.assertEqual(dialog.palette.count(), len(CATEGORIES))
            for i, (category, entries) in enumerate(CATEGORIES.items()):
                dialog.source.setPlainText("π  x")
                cur = dialog.source.textCursor()
                cur.setPosition(2)
                dialog.source.setTextCursor(cur)
                dialog.palette.setCurrentIndex(i)
                self.assertEqual(dialog.source.textCursor().position(), 2)
                click(entries[0].name)
                self.assertIn(entries[0].insertion()[0], dialog.source.toPlainText())
            dialog.source.setPlainText("x + 1")
            dialog.source.selectAll()
            dialog.palette.setCurrentIndex(1)
            click("平方根")
            self.assertEqual(dialog.value(), "$sqrt(x + 1)$")
            dialog.source.selectAll()
            click("分数")
            self.assertEqual(dialog.value(), "$frac(sqrt(x + 1), )$")
            dialog.source.undo()
            self.assertEqual(dialog.value(), "$sqrt(x + 1)$")
            dialog.source.redo()
            dialog.load_structure(dialog.source.toPlainText())
            dialog.inputs[1].selectAll()
            QTest.keyClicks(dialog.inputs[1], "y")
            dialog.palette.setCurrentIndex(0)
            click("円周率")
            self.assertEqual(dialog.value(), "$frac(sqrt(x + 1), y)pi$")
            self.wait(lambda: dialog.preview.renderer().isValid())
            dialog.palette.setCurrentIndex(4)
            dialog.matrix_rows.setValue(3)
            dialog.matrix_cols.setValue(1)
            dialog.source.clear()
            next(b for b in dialog.palette.currentWidget().findChildren(QPushButton) if b.text() == "行列を挿入").click()
            QTest.keyClicks(dialog.source, "7")
            self.assertEqual(dialog.value(), "$mat(7; ; )$")
        finally:
            dialog.reject()

    def test_palette_typing_starts_in_first_empty_operand(self):
        from PySide6.QtWidgets import QPushButton
        dialog = EquationDialog(parent=self.window)
        dialog.show()
        dialog.activateWindow()
        try:
            def click(tab, name):
                dialog.palette.setCurrentIndex(tab)
                button = next(b for b in dialog.palette.currentWidget().findChildren(QPushButton)
                              if b.accessibleName() == name)
                QTest.mouseClick(button, Qt.LeftButton)
                self.assertTrue(dialog.source.hasFocus())

            dialog.source.setPlainText("🌿 ")
            dialog.source.moveCursor(QTextCursor.End)
            self.app.processEvents()
            click(1, "平方根")
            click(1, "絶対値")
            QTest.keyClicks(dialog.source, "5")
            self.assertEqual(dialog.source.toPlainText(), "🌿 sqrt(abs(5))")

            dialog.source.clear()
            click(1, "分数")
            QTest.keyClicks(dialog.source, "2")
            self.assertEqual(dialog.source.toPlainText(), "frac(2, )")
            dialog.source.setPlainText("x + 1")
            dialog.source.selectAll()
            click(1, "分数")
            QTest.keyClicks(dialog.source, "3")
            self.assertEqual(dialog.source.toPlainText(), "frac(x + 1, 3)")

            dialog.source.clear()
            click(7, "テキスト")
            QTest.keyClicks(dialog.source, "hello")
            self.assertEqual(dialog.source.toPlainText(), '"hello"')
            dialog.source.setPlainText("x")
            dialog.source.moveCursor(QTextCursor.End)
            click(1, "累乗・上付き")
            QTest.keyClicks(dialog.source, "2")
            self.assertEqual(dialog.source.toPlainText(), "x^(2)")

            dialog.source.clear()
            dialog.show_fields.setChecked(True)
            QTest.keyClicks(dialog.inputs[0], "3")
            dialog.apply_structure.click()
            QTest.keyClicks(dialog.source, "4")
            self.assertEqual(dialog.source.toPlainText(), "frac(3, 4)")
        finally:
            dialog.reject()

    def test_cancel_palette_leaves_document_intact(self):
        before = self.editor.toPlainText()
        def cancel():
            dialog = self.app.activeModalWidget()
            dialog.source.setPlainText("x^2")
            dialog.reject()
        QTimer.singleShot(40, cancel)
        self.window.math()
        self.assertEqual(self.editor.toPlainText(), before)

    def test_project_settings_template_and_missing_template(self):
        from PySide6.QtWidgets import QCheckBox, QLineEdit
        root = self.path.parent
        (root / "sumi.json").write_text('{"tab": 7, "numbers": false}')
        self.window.set_project(root)
        self.assertEqual(self.editor.tab_spaces, 7)
        self.assertFalse(self.editor.numbers)
        template = root / "template.typ"
        template.write_text("= 雛形", encoding="utf-8")
        observed = []
        def choose():
            dialog = self.app.activeModalWidget()
            box = next(b for b in dialog.findChildren(QCheckBox) if "テンプレート" in b.text())
            observed.append(box.isChecked())
            box.setChecked(True)
            dialog.findChild(QLineEdit, "fileNameEdit").setText("from-template.typ")
            dialog.accept()
        QTimer.singleShot(40, choose)
        self.window.new_file()
        self.assertEqual(self.editor.toPlainText(), "= 雛形")
        self.window.set_project(root, self.path)
        (root / "from-template.typ").unlink()
        template.unlink()
        QTimer.singleShot(40, choose)
        with patch.object(self.window, "message") as message:
            self.window.new_file()
        self.assertIn("template.typ", str(message.call_args))
        self.assertFalse((root / "from-template.typ").exists())
        self.assertEqual(observed, [True, False])
        other = root / "other"
        other.mkdir()
        self.window.set_project(other)
        self.assertEqual(self.window.prefs, self.window.global_prefs)

    def test_typed_delimiters_surround_the_entire_selection(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent

        before, selected, after = "前🌿 ", "式𝑥\n次の行", " 後"
        for opening, closing in (("$", "$"), ("*", "*"), ("_", "_"), ("`", "`"),
                                 ("<", ">"), ("|", "|"), ("'", "'"), ('"', '"'),
                                 ("(", ")"), ("[", "]"), ("{", "}"), ("「", "」")):
            with self.subTest(opening=opening):
                self.editor.setPlainText(before + selected + after)
                cur = self.editor.textCursor()
                cur.setPosition(units(before + selected))
                cur.setPosition(units(before), QTextCursor.KeepAnchor)
                self.editor.setTextCursor(cur)
                if opening.isascii():
                    QTest.keyClicks(self.editor, opening)
                else:
                    event = QKeyEvent(QEvent.KeyPress, Qt.Key_unknown, Qt.NoModifier, opening)
                    self.app.sendEvent(self.editor, event)
                wrapped = before + opening + selected + closing + after
                self.assertEqual(self.editor.toPlainText(), wrapped)
                self.assertEqual(self.editor.textCursor().position(), units(before + opening + selected))
                self.editor.undo()
                self.assertEqual(self.editor.toPlainText(), before + selected + after)
                self.editor.redo()
                self.assertEqual(self.editor.toPlainText(), wrapped)

        self.editor.setPlainText("label")
        self.editor.selectAll()
        altgr = QKeyEvent(QEvent.KeyPress, Qt.Key_Bar, Qt.ControlModifier | Qt.AltModifier, "|")
        self.app.sendEvent(self.editor, altgr)
        self.assertEqual(self.editor.toPlainText(), "|label|")

        self.editor.clear()
        QTest.keyClicks(self.editor, "$*_")
        self.assertEqual(self.editor.toPlainText(), "$*_")

    def test_direct_ime_delimiter_commit_and_normal_replacement(self):
        from PySide6.QtGui import QInputMethodEvent

        self.editor.setPlainText("選択範囲")
        self.editor.selectAll()
        event = QInputMethodEvent()
        event.setCommitString("「")
        self.app.sendEvent(self.editor, event)
        self.assertEqual(self.editor.toPlainText(), "「選択範囲」")
        self.editor.selectAll()
        event = QInputMethodEvent()
        event.setCommitString("通常の確定")
        self.app.sendEvent(self.editor, event)
        self.assertEqual(self.editor.toPlainText(), "通常の確定")

    def test_dark_interface_white_pdf_and_indent_guides(self):
        from PySide6.QtGui import QPalette
        from sumi.dialogs import SettingsDialog
        dialog = SettingsDialog(self.window.prefs, self.window)
        self.assertLess(dialog.palette().color(QPalette.Window).lightness(), 80)
        self.assertTrue(dialog.widgets["guides"].isChecked())
        view = self.window.view
        corner = (view.page_layout()[0].topLeft() - view.scroll_offset()).toPoint()
        viewport = view.viewport().grab().toImage()
        self.assertEqual(viewport.pixelColor(corner + QPoint(5, 5)).name(), "#ffffff")
        self.assertLess(viewport.pixelColor(1, 1).lightness(), 80)
        self.assertEqual(self.window.prefs["paper"], "墨")
        self.editor.setPlainText("first\n    body\n\t\tmore")
        def guide_positions(n):
            cursor = QTextCursor(self.editor.document().findBlockByNumber(n))
            y = self.editor.cursorRect(cursor).center().y()
            image = self.editor.viewport().grab().toImage()
            return [x for x in range(110) if image.pixelColor(x, y).name() == self.editor.guide_color]
        spaces = guide_positions(1)
        self.assertEqual(len(spaces), 2)
        tabs = guide_positions(2)
        self.assertEqual(len(tabs), 2)
        self.assertTrue(all(abs(a - b) <= 1 for a, b in zip(spaces, tabs)))
        self.window.prefs.update(guides=False, paper="白")
        self.window.apply_prefs()
        self.assertEqual(guide_positions(1), [])
        self.assertEqual(self.editor.paper, "#ffffff")
        dialog.reject()

    def test_call_completion_lists_values_and_replaces_quoted_text(self):
        ed = self.editor
        ed.clear()
        ed.setFocus()
        QTest.keyClicks(ed, "#set text(styl")
        self.assertTrue(ed.completer.popup().isVisible())
        self.assertEqual(ed.completer.currentCompletion(), "style: ")
        QTest.keyClick(ed, Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(ed.call_options.stringList(), ['"italic"', '"normal"', '"oblique"'])
        QTest.keyClicks(ed, '"it')
        QTest.keyClick(ed, Qt.Key_Tab)
        self.assertEqual(ed.toPlainText(), '#set text(style: "italic")')
        QTest.keyClicks(ed, ", w")
        self.assertNotIn("style: ", ed.call_options.stringList())
        self.assertIn("weight: ", ed.call_options.stringList())
        ed.completer.popup().hide()
        ed.suggestions = False
        ed.setPlainText('#set text(style: "normal")')
        cursor = ed.textCursor()
        cursor.setPosition(ed.toPlainText().index("normal") + 2)
        ed.setTextCursor(cursor)
        QTest.keyClick(ed, Qt.Key_Space, Qt.ControlModifier)
        QTest.keyClick(ed, Qt.Key_Return)
        self.assertEqual(ed.toPlainText(), '#set text(style: "normal")')

    def test_local_completion_pairs_and_ime_commit(self):
        from PySide6.QtGui import QInputMethodEvent
        (self.path.parent / "lib.typ").write_text("#let helper(x) = x")
        self.editor.setPlainText('#import "lib.typ": *\n#let custom(x) = x\n#cu')
        self.editor.moveCursor(QTextCursor.End)
        self.editor.setFocus()
        QTest.keyClick(self.editor, Qt.Key_Space, Qt.ControlModifier)
        self.assertEqual(self.editor.completer.currentCompletion(), "#custom")
        self.assertIn("#helper", self.editor.names.stringList())
        self.editor.completer.popup().hide()
        self.editor.clear()
        QTest.keyClicks(self.editor, '("')
        self.assertEqual(self.editor.toPlainText(), '("")')
        self.app.sendEvent(self.editor, QInputMethodEvent("にほん", []))
        self.assertTrue(self.editor.preedit)
        event = QInputMethodEvent()
        event.setCommitString("日本")
        self.app.sendEvent(self.editor, event)
        QTest.keyClicks(self.editor, '")')
        self.assertEqual(self.editor.toPlainText(), '("日本")')

    def test_alt_shift_column_drag_multi_line_editing(self):
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QMouseEvent

        self.editor.setPlainText("alpha\nbeta\ngamma")
        self.editor.setFocus()
        self.app.processEvents()
        doc = self.editor.document()
        p0 = self.editor.cursorRect(QTextCursor(doc.findBlockByNumber(0))).center()
        p2 = self.editor.cursorRect(QTextCursor(doc.findBlockByNumber(2))).center()
        mods = Qt.AltModifier | Qt.ShiftModifier
        press = QMouseEvent(QEvent.MouseButtonPress, QPointF(p0), QPointF(p0), Qt.LeftButton, Qt.LeftButton, mods)
        move = QMouseEvent(QEvent.MouseMove, QPointF(p2), QPointF(p2), Qt.NoButton, Qt.LeftButton, mods)
        release = QMouseEvent(QEvent.MouseButtonRelease, QPointF(p2), QPointF(p2), Qt.LeftButton, Qt.NoButton, mods)
        self.app.sendEvent(self.editor.viewport(), press)
        self.app.sendEvent(self.editor.viewport(), move)
        self.app.sendEvent(self.editor.viewport(), release)
        self.assertEqual(len(self.editor.multi_cursors), 3)
        QTest.keyClicks(self.editor, "- ")
        self.assertEqual(self.editor.toPlainText(), "- alpha\n- beta\n- gamma")
        QTest.keyClick(self.editor, Qt.Key_Backspace)
        self.assertEqual(self.editor.toPlainText(), "-alpha\n-beta\n-gamma")
        QTest.keyClick(self.editor, Qt.Key_Escape)
        self.assertFalse(self.editor.has_multi_cursors())

    def test_git_panel_switch_and_note_commit_message_fill(self):
        from datetime import date

        prefs = self.window.sketch_preferences()
        previous = prefs.values["note_mode"]
        prefs.set("note_mode", False)
        self.window.update_git_note_mode()
        try:
            self.window.set_side_mode("git")
            self.app.processEvents()
            self.assertFalse(self.window.git_dock.isHidden())
            self.assertTrue(self.window._is_dock_active(self.window.git_dock))
            self.assertFalse(self.window.git_panel.note_commit_btn.isVisible())

            prefs.set("note_mode", True)
            self.window._record_note_metadata(
                self.path,
                subject_slug="math",
                subject_name="数学",
                note_date=date(2026, 12, 8),
                period=1,
            )
            self.window.update_git_note_mode()
            self.assertTrue(self.window.git_panel.note_commit_btn.isVisible())
            self.window.git_panel.note_commit_btn.click()
            self.assertEqual(self.window.git_panel.message_input.text(), "December 08 1st pd")
        finally:
            prefs.set("note_mode", previous)
            self.window.update_git_note_mode()
            self.window.set_side_mode("explorer")

    def test_zen_mode_and_switchable_color_palettes(self):
        from PySide6.QtGui import QPalette
        from sumi.style import DEFAULT_THEME, THEMES

        previous_theme = self.window.prefs["theme"]
        try:
            self.window.set_theme("和紙 (Light)")
            self.assertEqual(self.window.prefs["theme"], "和紙 (Light)")
            self.assertGreater(self.app.palette().color(QPalette.Window).lightness(), 180)
            self.assertEqual(self.editor.paper, THEMES["和紙 (Light)"]["base"])
            self.assertTrue(self.window.theme_actions["和紙 (Light)"].isChecked())

            self.window.set_theme("藍墨 (Indigo)")
            self.assertEqual(self.window.prefs["theme"], "藍墨 (Indigo)")
            self.assertLess(self.app.palette().color(QPalette.Window).lightness(), 60)
            self.assertEqual(self.editor.paper, THEMES["藍墨 (Indigo)"]["base"])
            self.assertTrue(self.window.theme_actions["藍墨 (Indigo)"].isChecked())

            self.window.set_zen_mode(True)
            self.assertTrue(self.window.zen_mode)
            self.assertTrue(self.window.top_bar.isHidden())
            self.assertTrue(self.window.sidebar.isHidden())
            self.assertTrue(self.window.statusBar().isHidden())
            self.assertFalse(self.window.zen_bar.isHidden())
            self.assertGreater(self.editor.zen_padding, 0)

            self.window.set_zen_mode(False)
            self.assertFalse(self.window.zen_mode)
            self.assertFalse(self.window.top_bar.isHidden())
            self.assertFalse(self.window.sidebar.isHidden())
            self.assertFalse(self.window.statusBar().isHidden())
            self.assertTrue(self.window.zen_bar.isHidden())
            self.assertEqual(self.editor.zen_padding, 0)
        finally:
            self.window.set_theme(previous_theme or DEFAULT_THEME)

    def test_explorer_copy_cut_paste_duplicate_and_delete(self):
        from PySide6.QtWidgets import QMessageBox

        root = self.path.parent
        sub = root / "sub"
        sub.mkdir()
        note = root / "note.typ"
        note.write_text("= Note\n", encoding="utf-8")

        # Duplicate creates a unique sibling copy
        self.window.duplicate_path(note)
        dup1 = root / "note - copy.typ"
        self.assertTrue(dup1.is_file())
        self.assertEqual(dup1.read_text(encoding="utf-8"), "= Note\n")

        # Copy + paste into same folder creates numbered copy; into subfolder preserves name
        self.window.copy_path(note)
        self.window.paste_path(root)
        dup2 = root / "note - copy 2.typ"
        self.assertTrue(dup2.is_file())
        self.window.paste_path(sub)
        self.assertTrue((sub / "note.typ").is_file())

        # Copy relative path
        self.window.copy_relative_path(sub / "note.typ")
        self.assertEqual(self.app.clipboard().text(), "sub/note.typ")

        # Cut + paste moves active file and reloads it
        self.window.load_file(dup1)
        self.window.cut_path(dup1)
        self.window.paste_path(sub)
        moved = sub / "note - copy.typ"
        self.assertFalse(dup1.exists())
        self.assertTrue(moved.is_file())
        self.assertEqual(self.window.path, moved.resolve())

        # Delete removes file and clears editor if active
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.window.delete_path(moved)
        self.assertFalse(moved.exists())
        self.assertIsNone(self.window.path)

        # Copying folder into itself is rejected
        with patch.object(self.window, "message") as message:
            self.window.copy_path(sub)
            self.window.paste_path(sub)
        self.assertTrue(message.called)

    def test_redo_ctrl_y_and_customizable_shortcuts(self):
        from PySide6.QtGui import QKeySequence
        from PySide6.QtWidgets import QMessageBox
        from sumi.dialogs import SettingsDialog
        from sumi.project import DEFAULT_SHORTCUTS
        from sumi.sketch.preferences import KEYS

        self.assertEqual(self.window.menu_actions["redo"].shortcut().toString(), "Ctrl+Y")
        self.assertEqual(KEYS["redo"], "Ctrl+Y")

        previous = dict(self.window.global_prefs["shortcuts"])
        try:
            dialog = SettingsDialog(self.window.global_prefs, self.window)
            dialog.shortcut_widgets["compile"].setKeySequence(QKeySequence("F9"))
            dialog.shortcut_widgets["redo"].setKeySequence(QKeySequence("Ctrl+Shift+Z"))
            values = dialog.values()
            self.assertEqual(values["shortcuts"]["compile"], "F9")
            self.assertEqual(values["shortcuts"]["redo"], "Ctrl+Shift+Z")

            # Duplicate shortcuts are rejected on accept()
            dialog.shortcut_widgets["undo"].setKeySequence(QKeySequence("F9"))
            with patch.object(QMessageBox, "warning") as warn:
                dialog.accept()
            self.assertTrue(warn.called)

            dialog.reset_shortcuts()
            self.assertEqual(dialog.shortcut_widgets["redo"].keySequence().toString(), "Ctrl+Y")
            dialog.reject()

            # Apply custom shortcut via sumi.json
            (self.path.parent / "sumi.json").write_text('{"shortcuts": {"compile": "F9"}}', encoding="utf-8")
            self.window.set_project(self.path.parent, self.path)
            self.assertEqual(self.window.menu_actions["compile"].shortcut().toString(), "F9")
            self.assertEqual(self.window.menu_actions["redo"].shortcut().toString(), "Ctrl+Y")
        finally:
            self.window.global_prefs["shortcuts"] = DEFAULT_SHORTCUTS | previous
            self.window.overrides = {}
            self.window.prefs = self.window._merged_prefs()
            self.window.apply_prefs()

    def test_plain_text_editing_and_image_pdf_preview(self):
        import typst
        from PySide6.QtGui import QColor

        root = self.path.parent

        # Non-Typst plain text file editing (no highlight, no completion, no Typstyle format/compile)
        md = root / "memo.md"
        md.write_text("# Title\n\n#ima", encoding="utf-8")
        self.assertTrue(self.window.load_file(md))
        self.assertEqual(self.window.file_mode, "text")
        self.assertFalse(self.editor.isReadOnly())
        self.assertFalse(self.editor.typst_mode)
        self.assertFalse(self.editor.highlighter.enabled)
        self.editor.moveCursor(QTextCursor.End)
        self.editor.setFocus()
        QTest.keyClicks(self.editor, "ge")
        self.assertFalse(self.editor.completer.popup().isVisible())
        self.assertTrue(self.window.save())
        self.assertEqual(md.read_text(encoding="utf-8"), "# Title\n\n#image")
        self.assertIsNone(self.window.latest)

        # Image previews: png, jpg, bmp, gif, svg
        img = QImage(32, 24, QImage.Format_RGB32)
        img.fill(QColor("#395d4e"))
        for ext, fmt in ((".png", "PNG"), (".jpg", "JPG"), (".bmp", "BMP")):
            target = root / f"sample{ext}"
            self.assertTrue(img.save(str(target), fmt))
            self.assertTrue(self.window.load_file(target))
            self.assertEqual(self.window.file_mode, "image")
            self.assertEqual(self.window.preview_stack.currentWidget(), self.window.image_preview)
            self.assertTrue(self.window.image_preview.has_image())
            self.assertTrue(self.editor.isReadOnly())
            self.assertFalse(self.window.save())
            self.window.zoom(1.25)
            self.assertTrue(self.window.zoom_btn.text().endswith("%"))

        # Minimal valid 1x1 GIF
        gif = root / "anim.gif"
        gif.write_bytes(
            b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
        )
        self.assertTrue(self.window.load_file(gif))
        self.assertEqual(self.window.file_mode, "image")
        self.assertTrue(self.window.image_preview.has_image())

        # SVG preview
        svg = root / "diagram.svg"
        svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="40"><rect width="80" height="40" fill="#8fbc9f"/></svg>',
            encoding="utf-8",
        )
        self.assertTrue(self.window.load_file(svg))
        self.assertEqual(self.window.file_mode, "image")
        self.assertTrue(self.window.image_preview.has_image())
        self.assertIn("80 × 40", self.window.pages.text())

        # Direct PDF preview
        pdf_file = root / "report.pdf"
        pdf_file.write_bytes(typst.compile(b"= PDF Preview\n\nHello"))
        self.assertTrue(self.window.load_file(pdf_file))
        self.assertEqual(self.window.file_mode, "pdf")
        self.assertEqual(self.window.preview_stack.currentWidget(), self.window.view)
        self.assertEqual(self.window.pdf.pageCount(), 1)
        self.assertTrue(self.editor.isReadOnly())

        # Binary file is rejected gracefully without changing active document
        binary = root / "blob.bin"
        binary.write_bytes(b"\x00\x01\x02\xff")
        with patch.object(self.window, "message") as message:
            self.assertFalse(self.window.load_file(binary))
        self.assertTrue(message.called)
        self.assertEqual(self.window.path, pdf_file.resolve())

    def test_ui_and_editor_font_fallbacks_and_settings_dialog(self):
        from sumi.dialogs import SettingsDialog
        from sumi.style import format_font_list, make_font, parse_font_families

        self.assertEqual(
            parse_font_families("JetBrains Mono", "BIZ UDGothic, JetBrains Mono, Meiryo"),
            ["JetBrains Mono", "BIZ UDGothic", "Meiryo"],
        )
        self.assertEqual(format_font_list(["A", "B", "A"]), "A, B")
        sample_font = make_font("PrimaryMono", "FallbackOne, FallbackTwo", 15)
        self.assertEqual(sample_font.families(), ["PrimaryMono", "FallbackOne", "FallbackTwo"])
        self.assertEqual(sample_font.pointSize(), 15)

        prev_global = {**self.window.global_prefs, "shortcuts": dict(self.window.global_prefs["shortcuts"])}
        try:
            dialog = SettingsDialog(self.window.global_prefs, self.window)
            dialog.editor_font_editor.primary_combo.setCurrentText("JetBrains Mono")
            dialog.editor_font_editor.set_fallbacks(["BIZ UDGothic", "Noto Sans Mono CJK JP"])
            dialog.editor_font_editor.add_fallback("Meiryo")
            dialog.editor_font_editor.fallback_list.setCurrentRow(2)
            dialog.editor_font_editor.move_selected(-1)
            self.assertEqual(
                dialog.editor_font_editor.fallbacks(),
                "BIZ UDGothic, Meiryo, Noto Sans Mono CJK JP",
            )
            dialog.editor_font_editor.remove_selected()
            self.assertEqual(
                dialog.editor_font_editor.fallbacks(),
                "BIZ UDGothic, Noto Sans Mono CJK JP",
            )

            dialog.ui_font_editor.primary_combo.setCurrentText("Inter")
            dialog.ui_font_editor.set_fallbacks("Yu Gothic UI, Noto Sans CJK JP")
            dialog.widgets["size"].setValue(15)
            dialog.widgets["ui_size"].setValue(12)

            vals = dialog.values()
            self.assertEqual(vals["font"], "JetBrains Mono")
            self.assertEqual(vals["font_fallbacks"], "BIZ UDGothic, Noto Sans Mono CJK JP")
            self.assertEqual(vals["size"], 15)
            self.assertEqual(vals["ui_font"], "Inter")
            self.assertEqual(vals["ui_font_fallbacks"], "Yu Gothic UI, Noto Sans CJK JP")
            self.assertEqual(vals["ui_size"], 12)
            dialog.reject()

            # Apply and verify both app/child UI widgets and editor/gutter receive the full fallback chain
            self.window.global_prefs.update(vals)
            self.window.prefs = self.window._merged_prefs()
            self.window.apply_prefs()
            self.app.processEvents()
            self.assertEqual(
                self.app.font().families(),
                ["Inter", "Yu Gothic UI", "Noto Sans CJK JP"],
            )
            self.assertEqual(self.app.font().pointSize(), 12)
            self.assertEqual(
                self.window.tree.font().families(),
                ["Inter", "Yu Gothic UI", "Noto Sans CJK JP"],
            )
            self.assertEqual(
                self.editor.font().families(),
                ["JetBrains Mono", "BIZ UDGothic", "Noto Sans Mono CJK JP"],
            )
            self.assertEqual(self.editor.font().pointSize(), 15)
            self.assertEqual(
                self.editor.gutter.font().families(),
                ["JetBrains Mono", "BIZ UDGothic", "Noto Sans Mono CJK JP"],
            )

            # sumi.json supports both list and comma-separated string fallbacks
            (self.path.parent / "sumi.json").write_text(
                '{"font": "ProjMono", "font_fallbacks": ["ProjFallback1", "ProjFallback2"],'
                ' "ui_font": "ProjUI", "ui_font_fallbacks": "ProjUIFb1, ProjUIFb2", "ui_size": 11}',
                encoding="utf-8",
            )
            self.window.set_project(self.path.parent, self.path)
            self.app.processEvents()
            self.assertEqual(self.editor.font().families(), ["ProjMono", "ProjFallback1", "ProjFallback2"])
            self.assertEqual(self.app.font().families(), ["ProjUI", "ProjUIFb1", "ProjUIFb2"])
            self.assertEqual(self.app.font().pointSize(), 11)
        finally:
            self.window.global_prefs = prev_global
            self.window.overrides = {}
            self.window.prefs = self.window._merged_prefs()
            self.window.apply_prefs()

    def test_find_and_replace_literal_regex_and_unicode(self):
        from PySide6.QtGui import QColor

        bar = self.window.find_bar
        self.editor.setPlainText("🌿 Foo foo\neq-12 and eq-34\nEnd foo")
        self.editor.moveCursor(QTextCursor.Start)

        # Open find bar and perform literal case-insensitive search
        self.window.find()
        self.assertTrue(bar.isVisible())
        bar.find_input.setText("foo")
        self.app.processEvents()
        self.assertEqual(bar.count_label.text(), "1 / 3")
        self.assertEqual(self.editor.textCursor().selectedText(), "Foo")

        # Toggle case sensitivity
        bar.case_btn.setChecked(True)
        self.app.processEvents()
        self.assertEqual(bar.count_label.text(), "1 / 2")
        self.assertEqual(self.editor.textCursor().selectedText(), "foo")
        self.assertTrue(bar.find_next())
        self.assertEqual(bar.count_label.text(), "2 / 2")
        self.assertTrue(bar.find_next())  # wrap around
        self.assertEqual(bar.count_label.text(), "1 / 2")
        self.assertTrue(bar.find_prev())  # wrap backwards
        self.assertEqual(bar.count_label.text(), "2 / 2")

        # Regex search with invalid pattern handled gracefully
        bar.case_btn.setChecked(False)
        bar.regex_btn.setChecked(True)
        bar.find_input.setText("(unclosed")
        self.app.processEvents()
        self.assertEqual(bar.count_label.text(), "正規表現エラー")
        self.assertEqual(len(self.editor._search_highlights), 0)

        # Regex capture group single replace & replace all with single-step Undo
        self.editor.moveCursor(QTextCursor.Start)
        bar.find_input.setText(r"eq-(\d+)")
        self.app.processEvents()
        self.assertEqual(bar.count_label.text(), "1 / 2")
        self.assertEqual(self.editor.textCursor().selectedText(), "eq-12")
        self.window.replace()
        bar.replace_input.setText(r"式\1")
        self.assertTrue(bar.replace_current())
        self.assertIn("式12 and eq-34", self.editor.toPlainText())
        self.assertEqual(self.editor.textCursor().selectedText(), "eq-34")

        # Replace all on literal & regex with single undo rollback
        bar.find_input.setText(r"\bfoo\b")
        bar.replace_input.setText("bar")
        replaced = bar.replace_all()
        self.assertEqual(replaced, 3)
        self.assertEqual(self.editor.toPlainText(), "🌿 bar bar\n式12 and eq-34\nEnd bar")
        self.editor.undo()
        self.assertEqual(self.editor.toPlainText(), "🌿 Foo foo\n式12 and eq-34\nEnd foo")

        # Read-only mode disables replace inputs
        img = QImage(16, 16, QImage.Format_RGB32)
        img.fill(QColor("#8fbc9f"))
        png = self.path.parent / "ro_check.png"
        self.assertTrue(img.save(str(png), "PNG"))
        self.assertTrue(self.window.load_file(png))
        self.assertFalse(bar.replace_btn.isEnabled())
        self.assertFalse(bar.replace_all_btn.isEnabled())

        # Esc closes bar and clears highlights
        bar.close_bar()
        self.assertFalse(bar.isVisible())
        self.assertEqual(len(self.editor._search_highlights), 0)

    def test_reference_viewer_toggle_pdf_image_and_zoom(self):
        import json
        import typst
        from PySide6.QtGui import QColor

        root = self.path.parent
        ref = self.window.reference_panel
        dock = self.window.reference_dock
        try:
            self.assertTrue(dock.isHidden())
            self.window.toggle_reference_pane()
            self.assertFalse(dock.isHidden())
            self.assertEqual(ref.tab_count(), 0)
            self.assertEqual(ref.stack.currentIndex(), 0)
            self.assertTrue(ref.tabs.tabsClosable())
            self.assertTrue(ref.tabs.isMovable())

            # Tab 1: Multi-page textbook PDF
            pdf_file = root / "textbook.pdf"
            pdf_file.write_bytes(typst.compile(b"= Chapter 1\nHello\n#pagebreak()\n= Chapter 2\nWorld"))
            self.assertTrue(ref.load_file(pdf_file))
            self.assertEqual(ref.tab_count(), 1)
            self.assertEqual(ref.mode, "pdf")
            self.assertEqual(ref.stack.currentIndex(), 1)
            self.assertEqual(ref.pdf.pageCount(), 2)
            self.assertFalse(ref.page_nav.isHidden())
            self.assertEqual(ref.page_spin.maximum(), 2)
            self.assertEqual(ref.page_total_label.text(), "/ 2")

            ref.go_to_page(2)
            self.assertEqual(ref.page_spin.value(), 2)
            ref.set_zoom("150%")
            self.assertEqual(ref.zoom_btn.text(), "150%")
            self.assertAlmostEqual(ref.pdf_view.zoomFactor(), 1.5, places=2)
            ref.zoom(1.2)
            self.assertEqual(ref.zoom_btn.text(), "180%")

            # Tab 2: Reference image opened via open_in_reference stays alongside Tab 1
            img = QImage(40, 30, QImage.Format_RGB32)
            img.fill(QColor("#3b6956"))
            png_file = root / "diagram.png"
            self.assertTrue(img.save(str(png_file), "PNG"))
            dock.hide()
            self.window.open_in_reference(png_file)
            self.assertFalse(dock.isHidden())
            self.assertEqual(ref.tab_count(), 2)
            self.assertEqual(ref.tabs.currentIndex(), 1)
            self.assertEqual(ref.mode, "image")
            self.assertTrue(ref.page_nav.isHidden())
            self.assertTrue(ref.image_view.has_image())
            ref.set_zoom("125%")
            self.assertEqual(ref.zoom_btn.text(), "125%")
            self.assertAlmostEqual(ref.image_view._zoom_factor, 1.25, places=2)
            ref.zoom(1.2)
            self.assertEqual(ref.zoom_btn.text(), "150%")

            # Tab 3: Duplicate basename in subfolder disambiguates tab titles
            sub = root / "ch2"
            sub.mkdir()
            pdf2 = sub / "textbook.pdf"
            pdf2.write_bytes(typst.compile(b"= Appendix\nExtra"))
            self.assertTrue(ref.load_file(pdf2))
            self.assertEqual(ref.tab_count(), 3)
            self.assertEqual(ref.tabs.tabText(0), f"{root.name}/textbook.pdf")
            self.assertEqual(ref.tabs.tabText(2), "ch2/textbook.pdf")

            # Re-opening an already-open file switches to existing tab without duplicating
            self.assertTrue(ref.load_file(pdf_file))
            self.assertEqual(ref.tab_count(), 3)
            self.assertEqual(ref.tabs.currentIndex(), 0)
            # Independent page & zoom state preserved for Tab 1!
            self.assertEqual(ref.page_spin.value(), 2)
            self.assertEqual(ref.zoom_btn.text(), "180%")
            ref.step_page(-1)
            self.assertEqual(ref.page_spin.value(), 1)

            # Switching to Tab 2 preserves its independent zoom and hides PDF page nav
            ref.tabs.setCurrentIndex(1)
            self.assertEqual(ref.mode, "image")
            self.assertEqual(ref.zoom_btn.text(), "150%")
            self.assertTrue(ref.page_nav.isHidden())

            # Multi-tab persistence in QSettings
            saved_paths = json.loads(self.window.settings.value("reference/files", "[]"))
            self.assertEqual(len(saved_paths), 3)
            self.assertEqual(self.window.settings.value("reference/active_index", -1, type=int), 1)
            self.assertEqual(len(self.window._load_reference_files()), 3)

            # Closing one tab keeps the others; close_other_tabs keeps only chosen tab
            ref.close_tab(2)
            self.assertEqual(ref.tab_count(), 2)
            self.assertEqual(ref.tabs.tabText(0), "textbook.pdf")
            ref.close_other_tabs(0)
            self.assertEqual(ref.tab_count(), 1)
            self.assertEqual(ref.path, pdf_file.resolve())

            # Clear closes all tabs and returns to empty state
            ref.clear()
            self.assertEqual(ref.tab_count(), 0)
            self.assertIsNone(ref.mode)
            self.assertEqual(ref.stack.currentIndex(), 0)
            self.assertEqual(ref.file_label.text(), "未選択")
        finally:
            ref.clear()
            dock.hide()

    def test_draggable_splittable_docks_and_layout_persistence(self):
        from PySide6.QtWidgets import QDockWidget, QMainWindow

        w = self.window
        # Every panel is a movable, closable, floatable dock allowed in all dock areas
        opts = w.dockOptions()
        self.assertTrue(opts & QMainWindow.AllowNestedDocks)
        self.assertTrue(opts & QMainWindow.AllowTabbedDocks)
        self.assertTrue(opts & QMainWindow.GroupedDragging)

        expected_features = (
            QDockWidget.DockWidgetMovable
            | QDockWidget.DockWidgetClosable
            | QDockWidget.DockWidgetFloatable
        )
        for dock in (w.explorer_dock, w.git_dock, w.outline_dock, w.preview_dock, w.reference_dock):
            self.assertEqual(dock.features() & expected_features, expected_features)
            self.assertEqual(dock.allowedAreas(), Qt.AllDockWidgetAreas)

        try:
            # Tab-aware toggle raises inactive tab instead of hiding it
            w.reset_layout()
            self.app.processEvents()
            self.assertTrue(w._is_dock_active(w.explorer_dock))
            self.assertFalse(w._is_dock_active(w.git_dock))
            w.toggle_git_pane()
            self.app.processEvents()
            self.assertTrue(w._is_dock_active(w.git_dock))
            w.toggle_side()
            self.app.processEvents()
            self.assertTrue(w._is_dock_active(w.explorer_dock))

            # Rearrange freely: split right pane horizontally with reference dock and move outline to right
            w.reference_dock.show()
            w.splitDockWidget(w.preview_dock, w.reference_dock, Qt.Horizontal)
            w.addDockWidget(Qt.RightDockWidgetArea, w.outline_dock)
            self.app.processEvents()
            self.assertEqual(w.dockWidgetArea(w.outline_dock), Qt.RightDockWidgetArea)
            self.assertEqual(w.dockWidgetArea(w.reference_dock), Qt.RightDockWidgetArea)

            # Save and restore dock layout state round-trip
            saved = w.saveState()
            w.reset_layout()
            self.app.processEvents()
            self.assertEqual(w.dockWidgetArea(w.outline_dock), Qt.LeftDockWidgetArea)
            self.assertTrue(w.reference_dock.isHidden())

            self.assertTrue(w.restoreState(saved))
            self.app.processEvents()
            self.assertEqual(w.dockWidgetArea(w.outline_dock), Qt.RightDockWidgetArea)
            self.assertFalse(w.reference_dock.isHidden())
        finally:
            w.reset_layout()
            self.app.processEvents()
