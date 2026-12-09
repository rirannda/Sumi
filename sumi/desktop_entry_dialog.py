"""Dialog to register or unregister Sumi in the desktop app launcher."""
from __future__ import annotations

from pathlib import Path
import sys

from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from .desktop_entry import (
    DesktopEntryError,
    get_registration_status,
    register_desktop_app,
    unregister_desktop_app,
)


class DesktopEntryDialog(QDialog):
    """Manage OS app launcher registration (.desktop on Linux, Start Menu shortcut on Windows)."""

    def __init__(
        self,
        parent=None,
        *,
        platform_name: str | None = None,
        env: dict[str, str] | None = None,
        status_fn=get_registration_status,
        register_fn=register_desktop_app,
        unregister_fn=unregister_desktop_app,
    ):
        super().__init__(parent)
        self.setWindowTitle("アプリとして登録")
        self.resize(540, 260)
        self._platform_name = platform_name
        self._env = env
        self._status_fn = status_fn
        self._register_fn = register_fn
        self._unregister_fn = unregister_fn
        self._override_path: Path | None = None

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.hint_label = QLabel("")
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

        form = QFormLayout()
        self.status_value = QLabel("")
        self.status_value.setObjectName("section")
        form.addRow("現在の状態:", self.status_value)

        self.entry_path_value = QLabel("")
        self.entry_path_value.setObjectName("sub")
        self.entry_path_value.setWordWrap(True)
        form.addRow("登録先:", self.entry_path_value)

        target_row = QHBoxLayout()
        self.target_edit = QLineEdit()
        self.target_edit.setReadOnly(True)
        target_row.addWidget(self.target_edit, 1)
        self.browse_btn = QPushButton("参照…")
        self.browse_btn.setAutoDefault(False)
        self.browse_btn.setToolTip("登録する AppImage または実行ファイルを選択")
        self.browse_btn.clicked.connect(self._browse_executable)
        target_row.addWidget(self.browse_btn)
        form.addRow("実行ファイル:", target_row)
        layout.addLayout(form)

        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        layout.addWidget(self.result_label)
        layout.addStretch(1)

        actions = QHBoxLayout()
        self.unregister_btn = QPushButton("登録を解除")
        self.unregister_btn.setAutoDefault(False)
        self.unregister_btn.clicked.connect(self.unregister_app)
        actions.addWidget(self.unregister_btn)
        actions.addStretch()

        self.register_btn = QPushButton("アプリとして登録")
        self.register_btn.setObjectName("export")
        self.register_btn.clicked.connect(self.register_app)
        actions.addWidget(self.register_btn)

        self.close_btn = QPushButton("閉じる")
        self.close_btn.setAutoDefault(False)
        self.close_btn.clicked.connect(self.accept)
        actions.addWidget(self.close_btn)
        layout.addLayout(actions)

        self.refresh_status()

    def _browse_executable(self):
        plat = (self._platform_name or sys.platform).lower()
        file_filter = (
            "実行ファイル (*.exe);;すべてのファイル (*)"
            if plat.startswith("win")
            else "AppImage / 実行ファイル (*.AppImage *.appimage *);;すべてのファイル (*)"
        )
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "登録する実行ファイル / AppImage を選択",
            "",
            file_filter,
        )
        if chosen:
            self._override_path = Path(chosen)
            self.refresh_status()

    def refresh_status(self):
        status = self._status_fn(
            platform_name=self._platform_name,
            env=self._env,
            override_executable=self._override_path,
        )
        self.hint_label.setText(status.launcher_hint)
        if not status.supported:
            self.status_value.setText("未対応 OS")
            self.entry_path_value.setText("-")
            self.target_edit.setText("")
            self.browse_btn.setEnabled(False)
            self.register_btn.setEnabled(False)
            self.unregister_btn.setEnabled(False)
            return

        self.status_value.setText(
            f"登録済み ({status.platform_label})" if status.registered else f"未登録 ({status.platform_label})"
        )
        self.entry_path_value.setText(str(status.entry_path or ""))
        if status.target is not None:
            cmd = str(status.target.executable)
            if status.target.arguments:
                cmd += " " + " ".join(status.target.arguments)
            self.target_edit.setText(cmd)
        self.register_btn.setText("登録を更新" if status.registered else "アプリとして登録")
        self.register_btn.setEnabled(True)
        self.unregister_btn.setEnabled(status.registered)

    def register_app(self):
        try:
            created = self._register_fn(
                platform_name=self._platform_name,
                env=self._env,
                override_executable=self._override_path,
            )
        except DesktopEntryError as exc:
            QMessageBox.warning(self, "登録エラー", str(exc))
            return
        self.result_label.setText(f"アプリランチャーに登録しました: {created}")
        self.refresh_status()

    def unregister_app(self):
        try:
            removed = self._unregister_fn(
                platform_name=self._platform_name,
                env=self._env,
            )
        except DesktopEntryError as exc:
            QMessageBox.warning(self, "解除エラー", str(exc))
            return
        self.result_label.setText(
            "アプリランチャーの登録を解除しました。" if removed else "登録ファイルは見つかりませんでした。"
        )
        self.refresh_status()
