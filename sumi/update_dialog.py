"""Update checker and version installer dialog backed by GitHub Releases."""
from __future__ import annotations

from pathlib import Path
import shutil

from PySide6.QtCore import QSettings, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from . import GITHUB_REPO
from .updater import (
    ReleaseInfo,
    UpdateCancelled,
    UpdateError,
    copy_payload_to_directory,
    create_staging_dir,
    current_install_dir,
    current_version,
    download_release_asset,
    extract_release_archive,
    fetch_releases,
    format_size,
    is_frozen_app,
    is_newer_version,
    is_same_version,
    latest_release,
    launch_self_update,
)


class _FetchReleasesWorker(QThread):
    loaded = Signal(list)
    failed = Signal(str)

    def __init__(self, fetch_fn, repo: str, include_prereleases: bool, parent=None):
        super().__init__(parent)
        self._fetch_fn = fetch_fn
        self._repo = repo
        self._include_prereleases = include_prereleases

    def run(self):
        try:
            releases = self._fetch_fn(
                self._repo,
                include_prereleases=self._include_prereleases,
            )
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.loaded.emit(releases)


class _DownloadInstallWorker(QThread):
    progress = Signal(int, int)
    stage = Signal(str)
    ready = Signal(object, str, str)
    cancelled = Signal()
    failed = Signal(str)

    def __init__(
        self,
        release: ReleaseInfo,
        *,
        download_fn,
        extract_fn,
        parent=None,
    ):
        super().__init__(parent)
        self._release = release
        self._download_fn = download_fn
        self._extract_fn = extract_fn
        self._cancel_requested = False

    def request_cancel(self):
        self._cancel_requested = True

    def run(self):
        staging_dir = create_staging_dir()
        archive_path = staging_dir / self._release.asset.name
        extract_dir = staging_dir / "extracted"
        try:
            self.stage.emit(f"{self._release.tag_name} をダウンロード中…")
            self._download_fn(
                self._release.asset,
                archive_path,
                progress=lambda done, total: self.progress.emit(done, total),
                cancel_check=lambda: self._cancel_requested,
            )
            if self._cancel_requested:
                raise UpdateCancelled("ダウンロードをキャンセルしました。")
            self.stage.emit("アーカイブを展開中…")
            payload_dir = self._extract_fn(archive_path, extract_dir)
            self.ready.emit(self._release, str(payload_dir), str(staging_dir))
        except UpdateCancelled:
            shutil.rmtree(staging_dir, ignore_errors=True)
            self.cancelled.emit()
        except Exception as exc:
            shutil.rmtree(staging_dir, ignore_errors=True)
            self.failed.emit(str(exc))


class UpdateDialog(QDialog):
    """Check GitHub Releases, optionally include prereleases, and install latest or any version."""

    def __init__(
        self,
        parent=None,
        *,
        repo: str = GITHUB_REPO,
        current_ver: str | None = None,
        settings: QSettings | None = None,
        fetch_fn=fetch_releases,
        download_fn=download_release_asset,
        extract_fn=extract_release_archive,
        apply_fn=launch_self_update,
        frozen_fn=is_frozen_app,
        install_dir_fn=current_install_dir,
        auto_check: bool = True,
    ):
        super().__init__(parent)
        self.setWindowTitle("更新を確認")
        self.resize(560, 440)
        self.repo = repo
        self.current_ver = current_ver if current_ver is not None else current_version()
        self.settings = settings or QSettings("Sumi", "TypstEditor")
        self._fetch_fn = fetch_fn
        self._download_fn = download_fn
        self._extract_fn = extract_fn
        self._apply_fn = apply_fn
        self._frozen_fn = frozen_fn
        self._install_dir_fn = install_dir_fn

        self.releases: list[ReleaseInfo] = []
        self._latest: ReleaseInfo | None = None
        self._fetch_worker: _FetchReleasesWorker | None = None
        self._install_worker: _DownloadInstallWorker | None = None
        self._pending_target_dir: Path | None = None
        self._busy = False

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.version_label = QLabel(f"現在のバージョン: v{self.current_ver.lstrip('vV')}")
        self.version_label.setObjectName("section")
        header.addWidget(self.version_label)
        header.addStretch()
        self.refresh_btn = QPushButton("再確認")
        self.refresh_btn.setAutoDefault(False)
        self.refresh_btn.clicked.connect(self.check_for_updates)
        header.addWidget(self.refresh_btn)
        layout.addLayout(header)

        self.status_label = QLabel("GitHub Releases から更新情報を確認しています…")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        options_row = QHBoxLayout()
        self.include_prereleases = QCheckBox("プレリリースを含む")
        saved_pre = self.settings.value("updater/include_prereleases", False, type=bool)
        self.include_prereleases.setChecked(bool(saved_pre))
        self.include_prereleases.toggled.connect(self._on_prerelease_toggled)
        options_row.addWidget(self.include_prereleases)
        options_row.addStretch()
        layout.addLayout(options_row)

        picker_row = QHBoxLayout()
        picker_row.addWidget(QLabel("バージョンを選択:"))
        self.version_combo = QComboBox()
        self.version_combo.currentIndexChanged.connect(self._update_selected_details)
        picker_row.addWidget(self.version_combo, 1)
        layout.addLayout(picker_row)

        self.meta_label = QLabel("")
        self.meta_label.setObjectName("sub")
        self.meta_label.setWordWrap(True)
        layout.addWidget(self.meta_label)

        layout.addWidget(QLabel("リリースノート"))
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setPlaceholderText("リリースノートはありません。")
        layout.addWidget(self.notes, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        actions = QHBoxLayout()
        self.open_page_btn = QPushButton("GitHub で開く")
        self.open_page_btn.setAutoDefault(False)
        self.open_page_btn.setEnabled(False)
        self.open_page_btn.clicked.connect(self.open_selected_release_page)
        actions.addWidget(self.open_page_btn)
        actions.addStretch()

        self.install_selected_btn = QPushButton("選択したバージョンをインストール")
        self.install_selected_btn.setAutoDefault(False)
        self.install_selected_btn.setEnabled(False)
        self.install_selected_btn.clicked.connect(self.install_selected_version)
        actions.addWidget(self.install_selected_btn)

        self.update_latest_btn = QPushButton("最新版に更新")
        self.update_latest_btn.setObjectName("export")
        self.update_latest_btn.setEnabled(False)
        self.update_latest_btn.clicked.connect(self.update_to_latest)
        actions.addWidget(self.update_latest_btn)

        self.close_btn = QPushButton("閉じる")
        self.close_btn.setAutoDefault(False)
        self.close_btn.clicked.connect(self._on_close_clicked)
        actions.addWidget(self.close_btn)
        layout.addLayout(actions)

        if auto_check:
            self.check_for_updates()

    def _on_prerelease_toggled(self, checked: bool):
        self.settings.setValue("updater/include_prereleases", bool(checked))
        if not self._busy:
            self.check_for_updates()

    def _set_controls_enabled(self, enabled: bool):
        self.refresh_btn.setEnabled(enabled)
        self.include_prereleases.setEnabled(enabled)
        self.version_combo.setEnabled(enabled and bool(self.releases))
        selected = self.selected_release()
        self.open_page_btn.setEnabled(enabled and selected is not None)
        self.install_selected_btn.setEnabled(enabled and selected is not None)
        can_update_latest = (
            enabled
            and self._latest is not None
            and is_newer_version(self._latest.tag_name, self.current_ver)
        )
        self.update_latest_btn.setEnabled(can_update_latest)

    def selected_release(self) -> ReleaseInfo | None:
        index = self.version_combo.currentIndex()
        if 0 <= index < len(self.releases):
            return self.releases[index]
        return None

    def check_for_updates(self):
        if self._busy:
            return
        if self._fetch_worker is not None and self._fetch_worker.isRunning():
            return
        self.status_label.setText("GitHub Releases から更新情報を取得しています…")
        self._set_controls_enabled(False)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()

        worker = _FetchReleasesWorker(
            self._fetch_fn,
            self.repo,
            self.include_prereleases.isChecked(),
            self,
        )
        worker.loaded.connect(self._on_releases_loaded)
        worker.failed.connect(self._on_releases_failed)
        worker.finished.connect(self._on_fetch_finished)
        self._fetch_worker = worker
        worker.start()

    def _on_fetch_finished(self):
        if not self._busy:
            self.progress_bar.hide()
            self.progress_bar.setRange(0, 100)
        self._fetch_worker = None

    def _format_combo_label(self, release: ReleaseInfo, *, is_latest: bool) -> str:
        tags = []
        if is_latest:
            tags.append("最新")
        if is_same_version(release.tag_name, self.current_ver):
            tags.append("現在")
        if release.prerelease:
            tags.append("プレリリース")
        date_part = release.published_at[:10] if release.published_at else ""
        badge = f" [{', '.join(tags)}]" if tags else ""
        date_suffix = f" ({date_part})" if date_part else ""
        return f"{release.tag_name}{badge}{date_suffix}"

    def _on_releases_loaded(self, releases: list[ReleaseInfo]):
        self.releases = list(releases)
        self._latest = latest_release(self.releases)
        self.version_combo.blockSignals(True)
        self.version_combo.clear()
        for idx, rel in enumerate(self.releases):
            self.version_combo.addItem(
                self._format_combo_label(rel, is_latest=(idx == 0)),
                rel,
            )
        self.version_combo.blockSignals(False)

        if not self.releases:
            if not self.include_prereleases.isChecked():
                self.status_label.setText(
                    "この OS 向けの正式リリースが見つかりませんでした。"
                    "「プレリリースを含む」を有効にするとプレビュー版を確認できます。"
                )
            else:
                self.status_label.setText("この OS で利用可能なリリースが見つかりませんでした。")
            self.update_latest_btn.setText("最新版に更新")
            self._update_selected_details()
            self._set_controls_enabled(True)
            return

        assert self._latest is not None
        if is_newer_version(self._latest.tag_name, self.current_ver):
            self.status_label.setText(
                f"新しいバージョン {self._latest.tag_name} が利用可能です。"
            )
            self.update_latest_btn.setText(f"最新版に更新 ({self._latest.tag_name})")
        else:
            self.status_label.setText(
                f"現在のバージョン (v{self.current_ver.lstrip('vV')}) は最新です。"
                "下のリストから別バージョンを選んでインストールすることもできます。"
            )
            self.update_latest_btn.setText("最新版に更新")

        self.version_combo.setCurrentIndex(0)
        self._update_selected_details()
        self._set_controls_enabled(True)

    def _on_releases_failed(self, message: str):
        self.status_label.setText(f"更新の確認に失敗しました: {message}")
        self._set_controls_enabled(True)

    def _update_selected_details(self):
        rel = self.selected_release()
        if rel is None:
            self.meta_label.setText("")
            self.notes.setPlainText("")
            self.open_page_btn.setEnabled(False)
            self.install_selected_btn.setEnabled(False)
            return
        details = [rel.name]
        if rel.published_at:
            details.append(f"公開日: {rel.published_at[:10]}")
        size_text = format_size(rel.asset.size)
        asset_text = f"{rel.asset.name} ({size_text})" if size_text else rel.asset.name
        details.append(f"パッケージ: {asset_text}")
        self.meta_label.setText("  /  ".join(details))
        self.notes.setPlainText(rel.body or "リリースノートはありません。")
        if not self._busy:
            self.open_page_btn.setEnabled(True)
            self.install_selected_btn.setEnabled(True)

    def open_selected_release_page(self):
        rel = self.selected_release()
        if rel and rel.html_url:
            QDesktopServices.openUrl(QUrl(rel.html_url))

    def update_to_latest(self):
        if self._latest is not None:
            self._start_install(self._latest)

    def install_selected_version(self):
        rel = self.selected_release()
        if rel is not None:
            self._start_install(rel)

    def _start_install(self, release: ReleaseInfo):
        if self._busy:
            return
        frozen = self._frozen_fn()
        target_dir: Path | None = None
        if frozen:
            install_dir = self._install_dir_fn()
            if install_dir is None:
                QMessageBox.warning(self, "更新エラー", "現在のインストール先フォルダーを特定できませんでした。")
                return
            action = (
                "更新"
                if is_newer_version(release.tag_name, self.current_ver)
                else "再インストール"
                if is_same_version(release.tag_name, self.current_ver)
                else "バージョン変更"
            )
            answer = QMessageBox.question(
                self,
                f"Sumi の{action}",
                f"Sumi {release.tag_name} をダウンロードしてインストールします。\n"
                f"インストール先: {install_dir}\n\n"
                "適用時に Sumi は自動的に再起動します。続行しますか？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if answer != QMessageBox.Yes:
                return
        else:
            answer = QMessageBox.question(
                self,
                "パッケージ版以外の実行環境",
                f"現在はソースコードから実行しているため、実行中のアプリを自動上書きできません。\n"
                f"Sumi {release.tag_name} をダウンロードして指定フォルダーに展開しますか？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if answer != QMessageBox.Yes:
                return
            chosen = QFileDialog.getExistingDirectory(self, "展開先フォルダーを選択")
            if not chosen:
                return
            target_dir = Path(chosen) / f"Sumi-{release.tag_name}"

        self._pending_target_dir = target_dir
        self._busy = True
        self._set_controls_enabled(False)
        self.close_btn.setText("キャンセル")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.show()

        worker = _DownloadInstallWorker(
            release,
            download_fn=self._download_fn,
            extract_fn=self._extract_fn,
            parent=self,
        )
        worker.stage.connect(self._on_install_stage)
        worker.progress.connect(self._on_download_progress)
        worker.ready.connect(self._on_payload_ready)
        worker.cancelled.connect(self._on_install_cancelled)
        worker.failed.connect(self._on_install_failed)
        worker.finished.connect(self._on_install_finished)
        self._install_worker = worker
        worker.start()

    def _on_install_stage(self, text: str):
        self.status_label.setText(text)
        if "展開" in text:
            self.progress_bar.setRange(0, 0)

    def _on_download_progress(self, downloaded: int, total: int):
        if total > 0:
            self.progress_bar.setRange(0, 100)
            pct = min(100, int(downloaded * 100 / total))
            self.progress_bar.setValue(pct)
            self.status_label.setText(
                f"ダウンロード中… {format_size(downloaded)} / {format_size(total)} ({pct}%)"
            )
        else:
            self.progress_bar.setRange(0, 0)
            self.status_label.setText(f"ダウンロード中… {format_size(downloaded)}")

    def _on_payload_ready(self, release: ReleaseInfo, payload_dir_str: str, staging_dir_str: str):
        payload_dir = Path(payload_dir_str)
        staging_dir = Path(staging_dir_str)

        if not self._frozen_fn():
            target_dir = self._pending_target_dir
            try:
                assert target_dir is not None
                copy_payload_to_directory(payload_dir, target_dir)
            except Exception as exc:
                shutil.rmtree(staging_dir, ignore_errors=True)
                self._on_install_failed(f"展開先へのコピーに失敗しました: {exc}")
                return
            shutil.rmtree(staging_dir, ignore_errors=True)
            self.status_label.setText(f"{release.tag_name} を {target_dir} に展開しました。")
            QMessageBox.information(
                self,
                "展開完了",
                f"Sumi {release.tag_name} を次のフォルダーに展開しました。\n{target_dir}",
            )
            return

        parent = self.parent()
        if parent is not None and hasattr(parent, "leave"):
            if not parent.leave():
                shutil.rmtree(staging_dir, ignore_errors=True)
                self.status_label.setText("未保存の変更があるため、更新の適用をキャンセルしました。")
                return

        install_dir = self._install_dir_fn()
        try:
            assert install_dir is not None
            self._apply_fn(payload_dir, install_dir, staging_dir=staging_dir)
        except Exception as exc:
            shutil.rmtree(staging_dir, ignore_errors=True)
            self._on_install_failed(f"アップデートの適用開始に失敗しました: {exc}")
            return

        self.status_label.setText(f"{release.tag_name} を適用するため再起動します…")
        if parent is not None and hasattr(parent, "editor"):
            parent.editor.document().setModified(False)
        self.accept()
        if parent is not None and hasattr(parent, "close"):
            parent.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _on_install_cancelled(self):
        self.status_label.setText("ダウンロードをキャンセルしました。")

    def _on_install_failed(self, message: str):
        self.status_label.setText(f"インストールに失敗しました: {message}")
        QMessageBox.warning(self, "更新エラー", message)

    def _on_install_finished(self):
        self._busy = False
        self._install_worker = None
        self._pending_target_dir = None
        self.close_btn.setText("閉じる")
        self.close_btn.setEnabled(True)
        self.progress_bar.hide()
        self.progress_bar.setRange(0, 100)
        self._set_controls_enabled(True)

    def _on_close_clicked(self):
        if self._busy and self._install_worker is not None:
            self._install_worker.request_cancel()
            self.status_label.setText("キャンセルしています…")
            self.close_btn.setEnabled(False)
            return
        self.reject()

    def closeEvent(self, event):
        if self._busy and self._install_worker is not None:
            self._install_worker.request_cancel()
            self._install_worker.wait(5000)
        if self._fetch_worker is not None and self._fetch_worker.isRunning():
            self._fetch_worker.wait(3000)
        super().closeEvent(event)
