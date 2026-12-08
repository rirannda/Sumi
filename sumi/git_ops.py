"""Lightweight Git CLI wrapper for Pull, Commit, Push, and status inspection."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import subprocess


@dataclass(frozen=True)
class GitFileStatus:
    code: str
    path: str


@dataclass(frozen=True)
class GitStatus:
    is_repo: bool
    branch: str = ""
    entries: list[GitFileStatus] = field(default_factory=list)
    error: str = ""


@dataclass(frozen=True)
class GitResult:
    ok: bool
    output: str


def _run_git(root: Path, args: list[str], *, timeout: int = 30) -> subprocess.CompletedProcess[str] | None:
    kwargs: dict = dict(
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=timeout,
    )
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(["git", *args], **kwargs)


def _format_output(proc: subprocess.CompletedProcess[str]) -> str:
    parts = [part.strip() for part in (proc.stdout, proc.stderr) if part and part.strip()]
    return "\n".join(parts)


def git_status(root: Path) -> GitStatus:
    try:
        probe = _run_git(root, ["rev-parse", "--is-inside-work-tree"], timeout=10)
    except FileNotFoundError:
        return GitStatus(is_repo=False, error="git コマンドが見つかりません。")
    except (OSError, subprocess.SubprocessError) as exc:
        return GitStatus(is_repo=False, error=str(exc))

    if probe.returncode != 0 or probe.stdout.strip() != "true":
        return GitStatus(is_repo=False, error="Git リポジトリではありません。")

    branch = ""
    try:
        head = _run_git(root, ["symbolic-ref", "--short", "HEAD"], timeout=10)
        if head.returncode == 0:
            branch = head.stdout.strip()
        else:
            rev = _run_git(root, ["rev-parse", "--abbrev-ref", "HEAD"], timeout=10)
            if rev.returncode == 0:
                branch = rev.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        branch = ""

    try:
        proc = _run_git(root, ["status", "--porcelain=v1", "-uall", "-z"], timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        return GitStatus(is_repo=True, branch=branch, error=str(exc))

    if proc.returncode != 0:
        return GitStatus(is_repo=True, branch=branch, error=_format_output(proc))

    entries: list[GitFileStatus] = []
    tokens = proc.stdout.split("\0")
    i = 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if not token or len(token) < 4:
            continue
        code = token[:2].strip() or "?"
        path = token[3:]
        # Renamed/copied entries in -z mode emit an extra NUL-terminated original path.
        if token[0] in ("R", "C") or token[1] in ("R", "C"):
            i += 1
        entries.append(GitFileStatus(code=code, path=path))

    return GitStatus(is_repo=True, branch=branch, entries=entries)


def git_pull(root: Path) -> GitResult:
    try:
        proc = _run_git(root, ["pull"], timeout=60)
    except FileNotFoundError:
        return GitResult(False, "git コマンドが見つかりません。")
    except subprocess.TimeoutExpired:
        return GitResult(False, "git pull がタイムアウトしました。")
    except (OSError, subprocess.SubprocessError) as exc:
        return GitResult(False, str(exc))
    output = _format_output(proc)
    return GitResult(proc.returncode == 0, output or ("Pull 完了" if proc.returncode == 0 else "Pull に失敗しました。"))


def git_commit(root: Path, message: str, paths: list[Path] | None = None) -> GitResult:
    text = message.strip()
    if not text:
        return GitResult(False, "コミットメッセージを入力してください。")
    try:
        if paths:
            rel_paths = [str(p.relative_to(root)) if p.is_absolute() and p.is_relative_to(root) else str(p) for p in paths]
            add = _run_git(root, ["add", "--", *rel_paths], timeout=30)
        else:
            add = _run_git(root, ["add", "-A"], timeout=30)
        if add.returncode != 0:
            return GitResult(False, _format_output(add) or "git add に失敗しました。")
        commit = _run_git(root, ["commit", "-m", text], timeout=30)
    except FileNotFoundError:
        return GitResult(False, "git コマンドが見つかりません。")
    except subprocess.TimeoutExpired:
        return GitResult(False, "git commit がタイムアウトしました。")
    except (OSError, subprocess.SubprocessError) as exc:
        return GitResult(False, str(exc))
    output = _format_output(commit)
    return GitResult(commit.returncode == 0, output or ("Commit 完了" if commit.returncode == 0 else "Commit に失敗しました。"))


def git_push(root: Path) -> GitResult:
    try:
        proc = _run_git(root, ["push"], timeout=60)
    except FileNotFoundError:
        return GitResult(False, "git コマンドが見つかりません。")
    except subprocess.TimeoutExpired:
        return GitResult(False, "git push がタイムアウトしました。")
    except (OSError, subprocess.SubprocessError) as exc:
        return GitResult(False, str(exc))
    output = _format_output(proc)
    return GitResult(proc.returncode == 0, output or ("Push 完了" if proc.returncode == 0 else "Push に失敗しました。"))
