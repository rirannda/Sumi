"""Left-pane Git panel with Pull, Commit, Push and note-mode commit message helper."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .git_ops import GitResult, git_commit, git_pull, git_push, git_status


class _GitWorker(QThread):
    finished = Signal(object)

    def __init__(self, fn: Callable[[], GitResult], parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        self.finished.emit(self._fn())


class GitPanel(QWidget):
    noteCommitFillRequested = Signal()
    statusMessage = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("side")
        self.root: Path | None = None
        self.note_mode = False
        self.has_current_file = False
        self.is_repo = False
        self._worker: _GitWorker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self.branch_label = QLabel("Git")
        self.branch_label.setObjectName("section")
        self.branch_label.setTextFormat(Qt.PlainText)
        head.addWidget(self.branch_label, 1)
        self.refresh_btn = QPushButton("更新")
        self.refresh_btn.clicked.connect(self.refresh)
        head.addWidget(self.refresh_btn)
        layout.addLayout(head)

        self.note_commit_btn = QPushButton("現在のファイルをコミット")
        self.note_commit_btn.setToolTip("編集中のノートの日時・時限からコミットメッセージを補完します")
        self.note_commit_btn.clicked.connect(self.noteCommitFillRequested.emit)
        self.note_commit_btn.hide()
        layout.addWidget(self.note_commit_btn)

        self.message_input = QLineEdit()
        self.message_input.setPlaceholderText("コミットメッセージ")
        self.message_input.returnPressed.connect(self.commit)
        layout.addWidget(self.message_input)

        self.commit_btn = QPushButton("Commit")
        self.commit_btn.clicked.connect(self.commit)
        layout.addWidget(self.commit_btn)

        sync_row = QHBoxLayout()
        sync_row.setContentsMargins(0, 0, 0, 0)
        sync_row.setSpacing(6)
        self.pull_btn = QPushButton("Pull")
        self.pull_btn.clicked.connect(self.pull)
        self.push_btn = QPushButton("Push")
        self.push_btn.clicked.connect(self.push)
        sync_row.addWidget(self.pull_btn, 1)
        sync_row.addWidget(self.push_btn, 1)
        layout.addLayout(sync_row)

        changes_label = QLabel("変更ファイル")
        changes_label.setObjectName("sub")
        layout.addWidget(changes_label)

        self.changes = QListWidget()
        layout.addWidget(self.changes, 1)

        self.status_label = QLabel("")
        self.status_label.setObjectName("sub")
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status_label)

        self._update_controls()

    def set_root(self, root: Path | None):
        self.root = root
        self.refresh()

    def set_note_mode(self, enabled: bool, has_file: bool):
        self.note_mode = bool(enabled)
        self.has_current_file = bool(has_file)
        self.note_commit_btn.setVisible(self.note_mode)
        self._update_controls()

    def set_commit_message(self, message: str):
        self.message_input.setText(message)
        self.message_input.setFocus()
        self.message_input.setCursorPosition(len(message))

    def _busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _update_controls(self):
        busy = self._busy()
        ready = self.is_repo and self.root is not None and not busy
        self.refresh_btn.setEnabled(self.root is not None and not busy)
        self.message_input.setEnabled(ready)
        self.commit_btn.setEnabled(ready)
        self.pull_btn.setEnabled(ready)
        self.push_btn.setEnabled(ready)
        self.note_commit_btn.setEnabled(self.note_mode and self.has_current_file and not busy)

    def refresh(self):
        self.changes.clear()
        if self.root is None:
            self.is_repo = False
            self.branch_label.setText("プロジェクト未選択")
            self.status_label.setText("")
            self._update_controls()
            return
        status = git_status(self.root)
        self.is_repo = status.is_repo
        if not status.is_repo:
            self.branch_label.setText("Git なし")
            self.status_label.setText(status.error or "Git リポジトリではありません。")
            self._update_controls()
            return
        self.branch_label.setText(f"ブランチ: {status.branch or 'HEAD'}")
        if status.entries:
            for entry in status.entries:
                item = QListWidgetItem(f"{entry.code:>2}  {entry.path}")
                item.setToolTip(entry.path)
                self.changes.addItem(item)
            self.status_label.setText(f"{len(status.entries)} 件の変更")
        else:
            self.status_label.setText("変更はありません")
        if status.error:
            self.status_label.setText(status.error)
        self._update_controls()

    def _run_action(self, label: str, fn: Callable[[], GitResult], *, clear_message_on_ok: bool = False):
        if self._busy() or self.root is None:
            return
        self.status_label.setText(f"{label} 実行中…")
        self._worker = _GitWorker(fn, self)

        def done(result: GitResult):
            self._worker = None
            summary = result.output.splitlines()[0] if result.output else (f"{label} 完了" if result.ok else f"{label} 失敗")
            self.status_label.setText(summary)
            self.status_label.setToolTip(result.output)
            self.statusMessage.emit(f"Git {label}: {summary}")
            if result.ok and clear_message_on_ok:
                self.message_input.clear()
            self.refresh()

        self._worker.finished.connect(done)
        self._worker.finished.connect(self._worker.deleteLater)
        self._update_controls()
        self._worker.start()

    def pull(self):
        if self.root is None:
            return
        root = self.root
        self._run_action("Pull", lambda: git_pull(root))

    def commit(self):
        if self.root is None:
            return
        message = self.message_input.text().strip()
        if not message:
            self.status_label.setText("コミットメッセージを入力してください。")
            self.message_input.setFocus()
            return
        root = self.root
        self._run_action("Commit", lambda: git_commit(root, message), clear_message_on_ok=True)

    def push(self):
        if self.root is None:
            return
        root = self.root
        self._run_action("Push", lambda: git_push(root))

    def stop(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(2000)
