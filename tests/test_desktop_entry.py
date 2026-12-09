import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from sumi.desktop_entry import (
    _desktop_exec_quote,
    get_registration_status,
    linux_desktop_entry_path,
    linux_icon_path,
    png_to_ico_bytes,
    register_desktop_app,
    unregister_desktop_app,
    windows_icon_path,
    windows_shortcut_path,
)
from sumi.desktop_entry_dialog import DesktopEntryDialog
from sumi.style import apply_theme
from sumi.window import Window


class DesktopEntryCoreTests(unittest.TestCase):
    def test_desktop_exec_quote_handles_plain_and_special_paths(self):
        self.assertEqual(_desktop_exec_quote("/opt/Sumi/Sumi"), "/opt/Sumi/Sumi")
        self.assertEqual(
            _desktop_exec_quote("/home/user/My Apps/Sumi.AppImage"),
            '"/home/user/My Apps/Sumi.AppImage"',
        )

    def test_linux_register_appimage_and_unregister(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            appimage = root / "My Apps" / "Sumi-x86_64.AppImage"
            appimage.parent.mkdir(parents=True)
            appimage.write_text("#!/bin/sh\n", encoding="utf-8")
            env = {
                "XDG_DATA_HOME": str(root / "xdg-data"),
                "APPIMAGE": str(appimage),
            }

            before = get_registration_status(platform_name="linux", env=env)
            self.assertTrue(before.supported)
            self.assertFalse(before.registered)
            self.assertEqual(before.target.kind, "appimage")
            self.assertEqual(before.target.executable, appimage.resolve())

            created = register_desktop_app(
                platform_name="linux",
                env=env,
                run_fn=lambda *a, **kw: subprocess.CompletedProcess(a[0], 0),
            )
            self.assertEqual(created, linux_desktop_entry_path(env))
            self.assertTrue(created.is_file())
            self.assertTrue(linux_icon_path(env).is_file())

            content = created.read_text(encoding="utf-8")
            expected_exec = f"Exec={_desktop_exec_quote(str(appimage.resolve()))} %F"
            self.assertIn("[Desktop Entry]", content)
            self.assertIn(expected_exec, content)
            self.assertIn(f"Icon={linux_icon_path(env)}", content)
            self.assertIn("Keywords=Typst;Editor;", content)
            self.assertIn("StartupWMClass=Sumi", content)

            after = get_registration_status(platform_name="linux", env=env)
            self.assertTrue(after.registered)

            removed = unregister_desktop_app(
                platform_name="linux",
                env=env,
                run_fn=lambda *a, **kw: subprocess.CompletedProcess(a[0], 0),
            )
            self.assertTrue(removed)
            self.assertFalse(created.exists())
            self.assertFalse(linux_icon_path(env).exists())

    def test_linux_register_bundle_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "Sumi" / "Sumi"
            binary.parent.mkdir(parents=True)
            binary.write_text("bin", encoding="utf-8")
            env = {"XDG_DATA_HOME": str(root / "xdg-data")}

            created = register_desktop_app(
                platform_name="linux",
                env=env,
                frozen=True,
                sys_executable=str(binary),
                run_fn=lambda *a, **kw: subprocess.CompletedProcess(a[0], 0),
            )
            content = created.read_text(encoding="utf-8")
            self.assertIn(f"Exec={_desktop_exec_quote(str(binary.resolve()))} %F", content)

    def test_windows_register_and_unregister_start_menu_shortcut(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {"APPDATA": str(root / "AppData" / "Roaming")}
            exe = root / "Sumi" / "Sumi.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"MZ")

            commands = []

            def fake_run(cmd, **kwargs):
                commands.append(cmd)
                shortcut = windows_shortcut_path(env)
                shortcut.parent.mkdir(parents=True, exist_ok=True)
                shortcut.write_bytes(b"LNK")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            created = register_desktop_app(
                platform_name="win32",
                env=env,
                frozen=True,
                sys_executable=str(exe),
                run_fn=fake_run,
            )
            self.assertEqual(created, windows_shortcut_path(env))
            self.assertTrue(created.is_file())
            self.assertEqual(len(commands), 1)
            ps_script = commands[0][-1]
            self.assertIn("WScript.Shell", ps_script)
            self.assertIn("Start Menu", ps_script)
            self.assertIn("Sumi.lnk", ps_script)
            self.assertIn("Sumi.exe", ps_script)

            status = get_registration_status(
                platform_name="win32",
                env=env,
                frozen=True,
                sys_executable=str(exe),
            )
            self.assertTrue(status.registered)
            self.assertIn("PowerToys", status.launcher_hint)

            removed = unregister_desktop_app(platform_name="win32", env=env)
            self.assertTrue(removed)
            self.assertFalse(created.exists())
            self.assertFalse(windows_icon_path(env).exists())

    def test_png_to_ico_bytes_header(self):
        fake_png = b"\x89PNG\r\n\x1a\nDATA"
        ico = png_to_ico_bytes(fake_png, size=256)
        reserved, kind, count = struct.unpack("<HHH", ico[:6])
        self.assertEqual((reserved, kind, count), (0, 1, 1))
        self.assertTrue(ico.endswith(fake_png))


class DesktopEntryDialogTests(unittest.TestCase):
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

    def test_dialog_register_and_unregister_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            appimage = root / "Sumi.AppImage"
            appimage.write_text("#!/bin/sh\n", encoding="utf-8")
            env = {
                "XDG_DATA_HOME": str(root / "xdg"),
                "APPIMAGE": str(appimage),
            }

            dialog = DesktopEntryDialog(
                platform_name="linux",
                env=env,
                register_fn=lambda **kw: register_desktop_app(
                    **kw,
                    run_fn=lambda *a, **k: subprocess.CompletedProcess(a[0], 0),
                ),
                unregister_fn=lambda **kw: unregister_desktop_app(
                    **kw,
                    run_fn=lambda *a, **k: subprocess.CompletedProcess(a[0], 0),
                ),
            )
            self.assertFalse(dialog.unregister_btn.isEnabled())
            self.assertEqual(dialog.register_btn.text(), "アプリとして登録")
            self.assertIn("Wofi", dialog.hint_label.text())

            dialog.register_app()
            self.assertTrue(dialog.unregister_btn.isEnabled())
            self.assertEqual(dialog.register_btn.text(), "登録を更新")
            self.assertTrue(linux_desktop_entry_path(env).is_file())

            dialog.unregister_app()
            self.assertFalse(dialog.unregister_btn.isEnabled())
            self.assertEqual(dialog.register_btn.text(), "アプリとして登録")
            self.assertFalse(linux_desktop_entry_path(env).exists())

            dialog.close()
            dialog.deleteLater()

    def test_window_help_menu_includes_register_app(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "main.typ"
            doc.write_text("= Test\n", encoding="utf-8")
            window = Window(doc)
            try:
                help_actions = [
                    action.text()
                    for menu_action in window.menu.actions()
                    if menu_action.text() == "ヘルプ" and menu_action.menu() is not None
                    for action in menu_action.menu().actions()
                ]
                self.assertIn("アプリランチャーに登録…", help_actions)
            finally:
                window.editor.document().setModified(False)
                window.close()
                window.deleteLater()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
