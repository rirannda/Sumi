import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from sumi import __version__
from sumi.style import apply_theme
from sumi.update_dialog import UpdateDialog
from sumi.updater import (
    ReleaseAsset,
    ReleaseInfo,
    UpdateError,
    _ssl_context,
    download_release_asset,
    extract_release_archive,
    is_newer_version,
    is_same_version,
    parse_releases_payload,
    parse_version,
    write_update_script,
)
from sumi.window import Window


SAMPLE_RELEASES = [
    {
        "tag_name": "mobile-v0.3.0-preview.1",
        "name": "Sumi Mobile Preview",
        "draft": False,
        "prerelease": True,
        "published_at": "2026-12-09T01:00:00Z",
        "html_url": "https://github.com/rirannda/Sumi/releases/tag/mobile-v0.3.0-preview.1",
        "body": "Android only",
        "assets": [
            {
                "name": "Sumi-Android-preview.apk",
                "browser_download_url": "https://example.invalid/Sumi-Android-preview.apk",
                "size": 12345,
            }
        ],
    },
    {
        "tag_name": "v0.3.0-preview.2",
        "name": "Sumi v0.3.0 Preview 2",
        "draft": False,
        "prerelease": True,
        "published_at": "2026-12-08T12:00:00Z",
        "html_url": "https://github.com/rirannda/Sumi/releases/tag/v0.3.0-preview.2",
        "body": "Preview 2 notes",
        "assets": [
            {
                "name": "Sumi-Linux-x64.tar.gz",
                "browser_download_url": "https://example.invalid/v0.3.0-preview.2/Sumi-Linux-x64.tar.gz",
                "size": 2048,
            },
            {
                "name": "Sumi-Windows-x64.zip",
                "browser_download_url": "https://example.invalid/v0.3.0-preview.2/Sumi-Windows-x64.zip",
                "size": 4096,
            },
        ],
    },
    {
        "tag_name": "v0.2.2",
        "name": "Sumi v0.2.2",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-12-07T10:00:00Z",
        "html_url": "https://github.com/rirannda/Sumi/releases/tag/v0.2.2",
        "body": "Stable release 0.2.2",
        "assets": [
            {
                "name": "Sumi-Linux-x64.tar.gz",
                "browser_download_url": "https://example.invalid/v0.2.2/Sumi-Linux-x64.tar.gz",
                "size": 1024,
            },
            {
                "name": "Sumi-Windows-x64.zip",
                "browser_download_url": "https://example.invalid/v0.2.2/Sumi-Windows-x64.zip",
                "size": 2048,
            },
        ],
    },
    {
        "tag_name": "v0.2.0",
        "name": "Sumi v0.2.0",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-12-01T10:00:00Z",
        "html_url": "https://github.com/rirannda/Sumi/releases/tag/v0.2.0",
        "body": "Older stable release",
        "assets": [
            {
                "name": "Sumi-Linux-x64.tar.gz",
                "browser_download_url": "https://example.invalid/v0.2.0/Sumi-Linux-x64.tar.gz",
                "size": 1000,
            },
            {
                "name": "Sumi-Windows-x64.zip",
                "browser_download_url": "https://example.invalid/v0.2.0/Sumi-Windows-x64.zip",
                "size": 2000,
            },
        ],
    },
    {
        "tag_name": "v0.4.0",
        "name": "Draft release",
        "draft": True,
        "prerelease": False,
        "published_at": "2026-12-09T02:00:00Z",
        "html_url": "https://github.com/rirannda/Sumi/releases/tag/v0.4.0",
        "body": "Draft",
        "assets": [
            {
                "name": "Sumi-Linux-x64.tar.gz",
                "browser_download_url": "https://example.invalid/v0.4.0/Sumi-Linux-x64.tar.gz",
                "size": 1000,
            }
        ],
    },
]


class UpdaterCoreTests(unittest.TestCase):
    def test_ssl_context_loads_ca_certificates(self):
        ctx = _ssl_context()
        self.assertGreater(ctx.cert_store_stats()["x509_ca"], 0)

    def test_version_parsing_and_comparison(self):
        self.assertTrue(is_newer_version("v0.2.2", "0.2.1"))
        self.assertTrue(is_newer_version("v0.2.1", "v0.2.1-preview.3"))
        self.assertTrue(is_newer_version("v0.2.1-preview.10", "v0.2.1-preview.2"))
        self.assertFalse(is_newer_version("v0.2.1", "0.2.1"))
        self.assertTrue(is_same_version("v0.2.1", "0.2.1"))
        self.assertIsNone(parse_version("not-a-version"))

    def test_parse_releases_filters_platform_draft_and_prerelease(self):
        stable_linux = parse_releases_payload(
            SAMPLE_RELEASES,
            include_prereleases=False,
            platform_name="linux",
        )
        self.assertEqual([r.tag_name for r in stable_linux], ["v0.2.2", "v0.2.0"])
        self.assertEqual(stable_linux[0].asset.name, "Sumi-Linux-x64.tar.gz")

        all_win = parse_releases_payload(
            SAMPLE_RELEASES,
            include_prereleases=True,
            platform_name="win32",
        )
        self.assertEqual([r.tag_name for r in all_win], ["v0.3.0-preview.2", "v0.2.2", "v0.2.0"])
        self.assertEqual(all_win[0].asset.name, "Sumi-Windows-x64.zip")

    def test_extract_zip_and_tar_gz_and_reject_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Valid Windows zip
            win_zip = root / "Sumi-Windows-x64.zip"
            with zipfile.ZipFile(win_zip, "w") as zf:
                zf.writestr("Sumi/Sumi.exe", b"MZ-new")
                zf.writestr("Sumi/_internal/data.txt", "ok")
            payload = extract_release_archive(win_zip, root / "win_out", platform_name="win32")
            self.assertTrue((payload / "Sumi.exe").is_file())
            self.assertEqual((payload / "_internal/data.txt").read_text(encoding="utf-8"), "ok")

            # Valid Linux tar.gz
            lin_tar = root / "Sumi-Linux-x64.tar.gz"
            src_bin = root / "Sumi_bin"
            src_bin.write_bytes(b"ELF-new")
            with tarfile.open(lin_tar, "w:gz") as tf:
                tf.add(src_bin, arcname="Sumi/Sumi")
            payload = extract_release_archive(lin_tar, root / "lin_out", platform_name="linux")
            self.assertTrue((payload / "Sumi").is_file())

            # Zip Slip should be rejected
            evil_zip = root / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../escape.txt", "bad")
            with self.assertRaises(UpdateError):
                extract_release_archive(evil_zip, root / "evil_out", platform_name="win32")

    def test_download_release_asset_reports_progress(self):
        data = b"abcdef" * 100

        class _FakeResponse:
            headers = {"Content-Length": str(len(data))}

            def __init__(self):
                self._bio = io.BytesIO(data)

            def read(self, size=-1):
                return self._bio.read(size)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        events = []
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "Sumi-Linux-x64.tar.gz"
            asset = ReleaseAsset("Sumi-Linux-x64.tar.gz", "https://example.invalid/a.tar.gz", len(data))
            out = download_release_asset(
                asset,
                dest,
                progress=lambda done, total: events.append((done, total)),
                opener=lambda req, timeout: _FakeResponse(),
            )
            self.assertEqual(out.read_bytes(), data)
            self.assertEqual(events[-1], (len(data), len(data)))

    @unittest.skipIf(sys.platform.startswith("win"), "POSIX shell script test runs on Linux")
    def test_linux_update_script_replaces_install_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_dir = root / "install"
            payload_dir = root / "staging" / "extracted" / "Sumi"
            staging_dir = root / "staging"
            install_dir.mkdir(parents=True)
            payload_dir.mkdir(parents=True)

            (install_dir / "Sumi").write_text("old-binary", encoding="utf-8")
            (install_dir / "obsolete.txt").write_text("old", encoding="utf-8")
            (payload_dir / "Sumi").write_text("new-binary", encoding="utf-8")
            (payload_dir / "fresh.txt").write_text("new", encoding="utf-8")

            script = write_update_script(
                payload_dir,
                install_dir,
                staging_dir=staging_dir,
                pid=99999999,  # non-existent PID so script proceeds immediately
                platform_name="linux",
                relaunch=False,
            )
            subprocess.run(["/bin/sh", str(script)], check=True, timeout=15)

            self.assertEqual((install_dir / "Sumi").read_text(encoding="utf-8"), "new-binary")
            self.assertEqual((install_dir / "fresh.txt").read_text(encoding="utf-8"), "new")
            self.assertFalse((install_dir / "obsolete.txt").exists())
            self.assertTrue(os.access(install_dir / "Sumi", os.X_OK))

    def test_windows_update_script_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = write_update_script(
                root / "payload",
                root / "install",
                staging_dir=root / "staging",
                pid=1234,
                platform_name="win32",
                relaunch=True,
            )
            self.assertEqual(script.name, "apply_update.ps1")
            text = script.read_text(encoding="utf-8")
            self.assertIn("Sumi.exe", text)
            self.assertIn("Start-Process", text)


class UpdateDialogTests(unittest.TestCase):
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

    def wait(self, condition, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            time.sleep(0.02)
        self.fail("Condition timed out")

    def test_dialog_prerelease_checkbox_and_version_selection_and_install(self):
        applied = []

        def fake_fetch(repo, *, include_prereleases=False):
            return parse_releases_payload(
                SAMPLE_RELEASES,
                include_prereleases=include_prereleases,
                platform_name="linux",
            )

        def fake_download(asset, dest_path, *, progress=None, cancel_check=None):
            if progress:
                progress(100, 100)
            dest_path.write_bytes(b"fake-archive")
            return dest_path

        def fake_extract(archive_path, extract_dir):
            payload = extract_dir / "Sumi"
            payload.mkdir(parents=True, exist_ok=True)
            (payload / "Sumi").write_text("binary", encoding="utf-8")
            return payload

        def fake_apply(payload_dir, install_dir, *, staging_dir):
            applied.append((payload_dir, install_dir, staging_dir))

        settings = QSettings("SumiTest", f"UpdaterDialog-{time.time_ns()}")
        settings.setValue("updater/include_prereleases", False)

        with tempfile.TemporaryDirectory() as tmp:
            install_dir = Path(tmp) / "SumiInstall"
            install_dir.mkdir()

            dialog = UpdateDialog(
                current_ver="0.2.1",
                settings=settings,
                fetch_fn=fake_fetch,
                download_fn=fake_download,
                extract_fn=fake_extract,
                apply_fn=fake_apply,
                frozen_fn=lambda: True,
                install_dir_fn=lambda: install_dir,
                auto_check=True,
            )
            self.wait(lambda: dialog._fetch_worker is None and len(dialog.releases) == 2)

            # Without prereleases: v0.2.2 and v0.2.0 only
            self.assertEqual([r.tag_name for r in dialog.releases], ["v0.2.2", "v0.2.0"])
            self.assertTrue(dialog.update_latest_btn.isEnabled())
            self.assertIn("v0.2.2", dialog.update_latest_btn.text())

            # Toggle prereleases ON -> should reload and include v0.3.0-preview.2
            dialog.include_prereleases.setChecked(True)
            self.wait(lambda: dialog._fetch_worker is None and len(dialog.releases) == 3)
            self.assertEqual(
                [r.tag_name for r in dialog.releases],
                ["v0.3.0-preview.2", "v0.2.2", "v0.2.0"],
            )
            self.assertIn("v0.3.0-preview.2", dialog.update_latest_btn.text())
            self.assertTrue(settings.value("updater/include_prereleases", False, type=bool))

            # Select older version v0.2.0 and verify details update
            dialog.version_combo.setCurrentIndex(2)
            self.assertEqual(dialog.selected_release().tag_name, "v0.2.0")
            self.assertIn("Older stable release", dialog.notes.toPlainText())

            # Install selected version (v0.2.0)
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                 patch.object(QApplication, "quit"):
                dialog.install_selected_version()
                self.wait(lambda: len(applied) == 1)
                self.wait(lambda: dialog._install_worker is None)

            self.assertEqual(applied[0][1], install_dir)
            dialog.close()
            dialog.deleteLater()

    def test_window_exposes_update_button_and_help_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "main.typ"
            doc.write_text("= Test\n", encoding="utf-8")
            window = Window(doc)
            try:
                self.assertEqual(window.update_btn.text(), "更新を確認")
                help_actions = [
                    action.text()
                    for menu_action in window.menu.actions()
                    if menu_action.text() == "ヘルプ" and menu_action.menu() is not None
                    for action in menu_action.menu().actions()
                ]
                self.assertIn("更新を確認…", help_actions)
            finally:
                window.editor.document().setModified(False)
                window.close()
                window.deleteLater()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
