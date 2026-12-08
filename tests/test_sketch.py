import json
import os
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import typst
from PySide6.QtCore import QEvent, QPointF, QSettings, Qt, QTimer
from PySide6.QtGui import (
    QInputDevice,
    QInputMethodEvent,
    QPointingDevice,
    QTabletEvent,
    QTextCursor,
    QTransform,
)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLineEdit, QMessageBox

from sumi.core import atomic_write
from sumi.sketch.canvas import split_stroke
from sumi.sketch.dialog import SketchDialog
from sumi.sketch.document import DEFAULT_TEXT, item, new_document, validate
from sumi.sketch.geometry import outline, snap, transformed
from sumi.sketch.mapping import HyprlandBackend, canvas_region
from sumi.sketch.preferences import Preferences, validate_preferences
from sumi.sketch.render import Labels, export_svg, label_source
from sumi.sketch.storage import image_target, read_pair, save_pair
from sumi.sketch.templates import CATEGORIES, stencil
from sumi.window import Window, note_filename


class SketchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.path = self.root / "lesson.typ"
        self.path.write_text("A対象B", encoding="utf-8")
        self.settings = QSettings(str(self.root / "prefs.ini"), QSettings.IniFormat)
        self.prefs = Preferences(self.settings, {})
        self.draft = self.root / "draft.json"
        patcher = patch("sumi.sketch.dialog.draft_path", return_value=self.draft)
        patcher.start()
        self.addCleanup(patcher.stop)

    def dialog(self, target=None):
        dialog = SketchDialog(self.path, target, self.prefs)
        dialog.show()
        self.app.processEvents()
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.done, 0)
        return dialog

    def wait(self, condition):
        deadline = time.monotonic() + 15
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(25)
        self.assertTrue(condition())

    def test_model_geometry_tablet_samples_and_templates(self):
        doc = new_document()
        a = item("stroke", [[0, 0, 0.1, 1], [100, 0, 1, 80]], {"width": 12, "smoothing": 0})
        path = outline(a)
        self.assertTrue(path.contains(QPointF(90, 4)))
        self.assertFalse(path.contains(QPointF(5, 4)))
        b = transformed(a, QTransform.fromTranslate(10, 20))
        pieces = split_stroke(b, QPointF(60, 20), 5)
        self.assertEqual(len(pieces), 2)
        self.assertAlmostEqual(pieces[0]["points"][-1][0], 45)
        self.assertAlmostEqual(pieces[1]["points"][0][0], 55)
        self.assertEqual(snap(48, 2, (0, 0), 10, 90), (50, 0))
        doc["objects"].append(b)
        for names in CATEGORIES.values():
            for name in names:
                elements = stencil(name, 40, 80)
                self.assertTrue(all(not outline(o).isEmpty() for o in elements), name)
                self.assertEqual(len({tuple(o["groups"]) for o in elements}), 1)
                doc["objects"].extend(elements)
        restored = json.loads(json.dumps(doc))
        self.assertEqual(validate(restored), restored)
        for bad in (
            None,
            {},
            dict(doc, schema_version=2),
            dict(doc, objects=[b, b]),
            dict(doc, objects=[dict(b, points=[])]),
        ):
            with self.assertRaises(ValueError):
                validate(bad)

    def test_gestures_history_groups_and_shortcuts(self):
        d = self.dialog()
        c = d.canvas
        c.setFocus()
        QTest.keyClick(c, Qt.Key_R)
        self.assertEqual(c.tool, "rectangle")
        c.press(QPointF(40, 50), 0.4, 1, Qt.LeftButton, Qt.NoModifier)
        c.move(QPointF(120, 150), 0.5, 2, Qt.NoModifier)
        self.assertIsNotNone(c.transient)
        c.release(QPointF(120, 150), 0, 3, Qt.NoModifier)
        self.assertEqual(c.history.count(), 1)
        d.pick_template("二次元座標軸")
        c.press(QPointF(180, 150), 1, 4, Qt.LeftButton, Qt.NoModifier)
        self.assertEqual(len(c.chosen()), 2)
        c.group(False)
        self.assertFalse(any(o["groups"] for o in c.chosen()))
        c.rotate_scale(90, 1, 2)
        self.assertNotEqual(c.chosen()[0]["transform"][0], 1)
        QTest.keyClick(c, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(c.chosen()[0]["transform"][0], 1)
        c.choose("pen")
        c.press(QPointF(15, 25), 0.2, 8, Qt.LeftButton, Qt.NoModifier)
        c.move(QPointF(40, 35), 0.8, 9, Qt.NoModifier)
        c.release(QPointF(40, 35), 0, 10, Qt.NoModifier)
        self.assertEqual([p[2] for p in c.objects[-1]["points"]], [0.2, 0.8])
        self.assertIsNotNone(c.hit(QPointF(20, 18), 3))

    def test_async_ime_labels_svg_and_edit_history(self):
        d = self.dialog()
        d.edit_label(None, QPointF(-20, 40))
        event = QInputMethodEvent()
        event.setCommitString("速度 ")
        QApplication.sendEvent(d.editor, event)
        d.editor.insertPlainText("$v_0^2 = frac(1, sqrt(x))$")
        QTest.keyClick(d.editor, Qt.Key_Return)
        d.editor.insertPlainText("*測定*")
        d.set_preference("box_width", 160.0)
        self.assertIn("\n", d.editor.toPlainText())
        d.finish_label()
        label = d.canvas.objects[0]
        d.edit_label(None, QPointF(100, 80))
        d.editor.setPlainText("$theta_1$")
        d.finish_label()
        self.wait(lambda: len(d.labels.ready) == 2)
        self.assertEqual(d.labels.bounds(label).width(), 160.0)
        self.assertEqual(d.canvas.history.count(), 2)
        d.edit_label(label, QPointF())
        d.editor.setPlainText("#no-such-variable()")
        d.render()
        self.wait(lambda: bool(d.labels.errors))
        self.assertIn(label["id"], d.labels.ready)
        d.accept()
        self.assertIsNone(d.saved_path)
        self.assertTrue(d.draft.is_file())
        d.canvas.history.undo()
        d.render()
        self.wait(lambda: not d.labels.errors and len(d.labels.ready) == 2)
        d.accept()
        self.assertTrue(d.saved_path.is_file(), d.status.text())
        tree = ET.fromstring(d.saved_path.read_bytes())
        ids = [e.get("id") for e in tree.iter() if e.get("id")]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(ids)
        self.assertFalse(list(tree.iter("{*}image")))
        pdf = typst.compile(
            f'#image("{d.saved_path.relative_to(self.root).as_posix()}")'.encode(), root=str(self.root)
        )
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertFalse(d.draft.exists())

    def test_assets_transaction_conflict_and_recovery(self):
        d = self.dialog()
        doc = dict(new_document(), objects=stencil("三重結合"))
        path = self.root / (doc["id"] + ".svg")
        old = export_svg(doc, d.labels)
        save_pair(path, doc, old)
        original, revision = read_pair(path)
        changed = dict(doc, objects=stencil("三次元座標軸"))
        new = export_svg(changed, d.labels)

        def fail_once(dest, data):
            if dest == path and data == new:
                raise OSError("disk full")
            atomic_write(dest, data)

        with patch("sumi.sketch.storage.atomic_write", side_effect=fail_once), self.assertRaises(OSError):
            save_pair(path, changed, new, revision)
        self.assertEqual(read_pair(path), (original, revision))
        save_pair(path, changed, new, revision)
        with self.assertRaises(ValueError):
            save_pair(path, doc, old, revision)
        self.assertEqual(read_pair(path)[0]["objects"], changed["objects"])
        source = f'日本語 #figure(image("{path.name}", width: 53%))'
        self.assertEqual(
            image_target(source, source.index("width"), source.index("width"), self.path, self.root),
            path.resolve(),
        )
        self.assertIsNone(image_target("// " + source, 12, 12, self.path, self.root))
        self.assertIsNone(image_target(source.replace(path.name, "other.svg"), 9, 9, self.path, self.root))

    def test_draft_cancel_reopen_and_insert_at_selection(self):
        with patch("sumi.window.QSettings", return_value=self.settings):
            window = Window(self.path)
        window.show()
        self.addCleanup(window.close)
        window.prefs["blur"] = False
        cur = window.editor.textCursor()
        cur.setPosition(1)
        cur.setPosition(3, QTextCursor.KeepAnchor)
        window.editor.setTextCursor(cur)

        def cancel():
            dialog = self.app.activeModalWidget()
            dialog.canvas.insert(stencil("電源"), "テスト")
            dialog.reject()

        QTimer.singleShot(30, cancel)
        window.sketch()
        self.assertEqual(window.editor.toPlainText(), "A対象B")
        self.assertTrue(self.draft.exists())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            QTimer.singleShot(70, lambda: self.app.activeModalWidget().accept())
            window.sketch()
        src = window.editor.toPlainText()
        self.assertTrue(src.startswith('A#image("assets/sketch-'), src)
        self.assertTrue(src.endswith("80%)B"), src)
        cur = window.editor.textCursor()
        cur.setPosition(src.index("80%"))
        window.editor.setTextCursor(cur)
        path = window.sketch_target()
        old = path.read_bytes()

        def edit():
            dialog = self.app.activeModalWidget()
            dialog.canvas.insert(stencil("ベンゼン環（円）"), "化学")
            dialog.accept()

        with patch.object(window, "compile") as compile_again:
            QTimer.singleShot(40, edit)
            window.sketch(edit=True)
            compile_again.assert_called_once()
        self.assertEqual(window.editor.toPlainText(), src)
        self.assertNotEqual(path.read_bytes(), old)
        window.editor.document().setModified(False)

    def stylus(self):
        return QPointingDevice(
            "virtual pen",
            123,
            QInputDevice.DeviceType.Stylus,
            QPointingDevice.PointerType.Pen,
            QInputDevice.Capability.Pressure,
            1,
            3,
        )

    def tablet(self, target, device, kind, button, buttons, pressure=0):
        pos = QPointF(32, 35)
        event = QTabletEvent(
            kind,
            device,
            pos,
            target.mapToGlobal(pos),
            pressure,
            0,
            0,
            0,
            0,
            0,
            Qt.NoModifier,
            button,
            buttons,
        )
        QApplication.sendEvent(target, event)
        self.app.processEvents()

    def test_artist_buttons_preserve_keyboard_and_pressure_strokes(self):
        d = self.dialog()
        dev = self.stylus()

        def assign():
            settings = self.app.activeModalWidget()
            pen = next(
                w for w in settings.findChildren(QComboBox) if w.accessibleName() == "消しゴムのペンボタン"
            )
            self.tablet(pen, dev, QEvent.TabletPress, Qt.RightButton, Qt.RightButton)
            self.tablet(pen, dev, QEvent.TabletRelease, Qt.RightButton, Qt.NoButton)
            from PySide6.QtWidgets import QDialogButtonBox

            settings.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()

        QTimer.singleShot(0, assign)
        d.configure_keys()
        stored = Preferences(self.settings, {}).values
        self.assertEqual(stored["pen_buttons"]["eraser"], "Button1")
        self.assertEqual(stored["shortcuts"]["eraser"], "E")
        c = d.canvas
        self.tablet(c, dev, QEvent.TabletPress, Qt.RightButton, Qt.RightButton)
        self.tablet(c, dev, QEvent.TabletRelease, Qt.RightButton, Qt.NoButton)
        self.assertEqual(c.tool, "eraser")
        self.assertEqual(c.objects, [])
        d.choose("pen")
        self.tablet(c, dev, QEvent.TabletPress, Qt.LeftButton, Qt.LeftButton, 0.4)
        for side in (Qt.RightButton, Qt.MiddleButton):
            self.tablet(c, dev, QEvent.TabletPress, side, Qt.LeftButton | side, 0.6)
            self.tablet(c, dev, QEvent.TabletRelease, side, Qt.LeftButton, 0.6)
            self.assertEqual((c.tool, c.gesture, c.objects), ("pen", "ink", []))
        self.tablet(c, dev, QEvent.TabletRelease, Qt.LeftButton, Qt.NoButton)
        self.assertEqual(len(c.objects), 1)
        self.assertEqual(c.objects[0]["points"][0][2], 0.4)

    def test_windows_mouse_output_uses_assigned_scope_only(self):
        self.prefs.set("pen_buttons", {"zoom_in": "Button1", "text_commit": "Button1"})
        d = self.dialog()
        d.canvas_buttons.mouse_output = True
        d.text_buttons.mouse_output = True
        scale = d.canvas.scale
        QTest.mouseClick(d.canvas, Qt.RightButton)
        self.app.processEvents()
        self.assertAlmostEqual(d.canvas.scale, scale * 1.25)
        QTest.mousePress(d.canvas, Qt.MiddleButton)
        self.assertEqual(d.canvas.gesture, "pan")
        QTest.mouseRelease(d.canvas, Qt.MiddleButton)
        d.edit_label(None, QPointF(20, 20))
        d.editor.setPlainText("x")
        QTest.mouseClick(d.editor.viewport(), Qt.RightButton)
        self.app.processEvents()
        self.assertIsNone(d.edited)
        self.assertTrue(d.isVisible())
        self.assertAlmostEqual(d.canvas.scale, scale * 1.25)

    def test_project_button_override_validation_and_editor_open(self):
        self.prefs.set("pen_buttons", {"open": "Button2", "undo": "Button1"})
        valid, errors = validate_preferences({"pen_buttons": {"open": "Button1", "copy": "Button7"}})
        self.assertEqual(errors, ["sketch.pen_buttons.copy"])
        prefs = Preferences(self.settings, valid)
        self.assertEqual(prefs.values["pen_buttons"]["undo"], "Button1")
        prefs.set("pen_buttons", prefs.values["pen_buttons"])
        self.assertEqual(Preferences(self.settings, {}).values["pen_buttons"]["open"], "Button2")
        with patch("sumi.window.QSettings", return_value=self.settings):
            window = Window(self.path)
        self.addCleanup(window.close)
        window.show()
        opened = []

        def cancel():
            modal = self.app.activeModalWidget()
            if isinstance(modal, SketchDialog):
                opened.append(modal)
                modal.reject()

        QTimer.singleShot(50, cancel)
        self.tablet(
            window.editor.viewport(), self.stylus(), QEvent.TabletPress, Qt.MiddleButton, Qt.MiddleButton
        )
        self.assertEqual(len(opened), 1)

    def test_latest_label_wins_and_deleted_label_is_forgotten(self):
        labels = Labels(None)
        a = item("text", source="A", **DEFAULT_TEXT)
        b = item("text", source="B", **DEFAULT_TEXT)
        changed = dict(a, source="New")
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 4"><path d="M0 0L2 2"/></svg>'
        with patch.object(labels.worker, "submit"):
            labels.update([a, b])
            labels.update([changed, b])
            labels.finished(1, svg, "", None)
            self.assertNotIn(a["id"], labels.ready)
            self.assertEqual(labels.active, (a["id"], label_source(changed)))
            labels.finished(2, svg, "", None)
            labels.update([changed])
            labels.finished(3, b"", "old error", None)
        self.assertEqual(set(labels.ready), {a["id"]})
        self.assertFalse(labels.errors)

    def test_interrupted_pair_write_recovers_on_next_open(self):
        d = self.dialog()
        doc = dict(new_document(), objects=stencil("数直線"))
        path = self.root / (doc["id"] + ".svg")
        old = export_svg(doc, d.labels)
        save_pair(path, doc, old)
        _, revision = read_pair(path)
        changed = dict(doc, objects=stencil("二重結合"))
        output = export_svg(changed, d.labels)

        def interrupted(dest, data):
            if dest == path:
                raise KeyboardInterrupt
            atomic_write(dest, data)

        with (
            patch("sumi.sketch.storage.atomic_write", side_effect=interrupted),
            self.assertRaises(KeyboardInterrupt),
        ):
            save_pair(path, changed, output, revision)
        self.assertTrue(path.with_suffix(".transaction").is_file())
        self.assertEqual(read_pair(path)[1], revision)
        self.assertFalse(path.with_suffix(".transaction").exists())
        self.assertEqual(path.read_bytes(), old)

    def test_note_dialog_remembers_choice_and_keeps_custom_template_name(self):
        from PySide6.QtCore import QDate
        from PySide6.QtWidgets import QComboBox, QDateEdit, QWidget
        with patch("sumi.window.QSettings", return_value=self.settings):
            window = Window(self.path)
        self.addCleanup(window.close)
        (self.root / "presets.json").write_text(
            '{"subjects": [{"name": "数学", "slug": "math"}, {"name": "物理", "slug": "physics"}]}',
            encoding="utf-8",
        )
        (self.root / "template.typ").write_text(
            "= {{subject_name}} ({{subject}}) {{date}} {{period_label}}\n",
            encoding="utf-8",
        )
        seen = []

        def choose():
            dialog = self.app.activeModalWidget()
            note = next(b for b in dialog.findChildren(QCheckBox) if b.text() == "ノートモード")
            panel = dialog.findChild(QWidget, "noteOptionsPanel")
            subject = dialog.findChild(QComboBox, "noteSubjectCombo")
            period = dialog.findChild(QComboBox, "notePeriodCombo")
            date_edit = dialog.findChild(QDateEdit, "noteDateEdit")
            note.setChecked(True)
            seen.append(panel.isVisible())
            seen.append([subject.itemText(i) for i in range(subject.count())])
            subject.setCurrentIndex(1)
            period.setCurrentIndex(2)
            date_edit.setDate(QDate(2026, 12, 8))
            dialog.accept()

        QTimer.singleShot(40, choose)
        window.new_file()
        self.assertEqual(seen, [True, ["数学(math)", "物理(physics)"]])
        self.assertTrue(Preferences(self.settings, {}).values["note_mode"])
        created = self.root / "physics" / "2026-12-08" / "physics.typ"
        self.assertTrue(created.is_file())
        self.assertTrue((self.root / "physics" / "2026-12-08" / "assets").is_dir())
        self.assertEqual(created.read_text(encoding="utf-8"), "= 物理 (physics) 2026-12-08 3限\n")

    def test_note_suggestions_and_partial_settings(self):
        day = date(2026, 12, 3)
        (self.root / "2026-12-03-01.typ").touch()
        self.assertEqual(note_filename(self.root, day), "2026-12-03-02.typ")
        valid, errors = validate_preferences(
            dict(note_mode=True, width=-4, aspect=1.4, shortcuts={"pen": "F24"}, presets=[["red", 3]])
        )
        self.assertEqual(set(errors), {"sketch.width", "sketch.presets"})
        config = Preferences(self.settings, valid)
        self.assertEqual(config.values["shortcuts"]["pen"], "F24")
        config.set("width", 4.0)
        config.set("aspect", 2.4)
        globally = Preferences(self.settings, {})
        self.assertEqual(globally.values["width"], 4.0)
        self.assertEqual(globally.values["aspect"], 1.6)

    def test_mapping_scaled_window_and_partial_failure(self):
        area = canvas_region(dict(at=[-1000, 80], size=[1200, 900]), (10, 20, 400, 200, 800, 600), 2)
        self.assertEqual(area, (-985, 110, 600, 300))
        options = {
            "relative_input": {"int": 0},
            "absolute_region_position": {"int": 0},
            "region_size": {"vec2": [100, 200]},
            "region_position": {"vec2": [12, 42]},
            "output": {"str": ""},
        }
        writes = []

        def ipc(cmd, *args, **kw):
            if cmd == "devices":
                return {"tablets": [{"name": "virtual-pen", "address": "1"}, {"type": "tabletTool"}]}
            if cmd == "version":
                return {"tag": "v0.50.1"}
            if cmd == "getoption":
                return options[args[0].split(":")[-1]]
            writes.append(args)
            if args[1] == "600 300":
                raise ValueError("IPC failure")

        with patch("sumi.sketch.mapping.hypr", ipc):
            backend = HyprlandBackend()
            backend.acquire()
            with self.assertRaises(ValueError):
                backend.apply(area)
            backend.restore()
            backend.restore()
        self.assertEqual([v for k, v in writes[-3:]], ["100 200", "12 42", "0"])
