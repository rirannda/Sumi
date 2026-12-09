"""Register or unregister Sumi in desktop app launchers (Linux .desktop / Windows Start Menu)."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from typing import Callable

from .core import ASSETS


class DesktopEntryError(RuntimeError):
    """Raised when registering or unregistering the desktop app entry fails."""


@dataclass(frozen=True)
class LaunchTarget:
    executable: Path
    arguments: tuple[str, ...]
    working_dir: Path
    kind: str  # "appimage" | "bundle" | "python"


@dataclass(frozen=True)
class RegistrationStatus:
    supported: bool
    registered: bool
    entry_path: Path | None
    platform_label: str
    launcher_hint: str
    target: LaunchTarget | None


def _is_windows(platform_name: str | None = None) -> bool:
    plat = (platform_name or sys.platform).lower()
    return plat.startswith("win") or plat == "cygwin"


def _is_linux(platform_name: str | None = None) -> bool:
    plat = (platform_name or sys.platform).lower()
    return plat.startswith("linux")


def resolve_launch_target(
    *,
    platform_name: str | None = None,
    override_executable: Path | None = None,
    env: dict[str, str] | None = None,
    frozen: bool | None = None,
    sys_executable: str | None = None,
) -> LaunchTarget:
    """Determine what executable and arguments the launcher entry should invoke."""
    environ = os.environ if env is None else env
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    exe_str = sys.executable if sys_executable is None else sys_executable

    if override_executable is not None:
        override = Path(override_executable).expanduser().resolve()
        kind = "appimage" if override.name.lower().endswith(".appimage") else "bundle"
        return LaunchTarget(
            executable=override,
            arguments=(),
            working_dir=override.parent,
            kind=kind,
        )

    if _is_linux(platform_name):
        appimage = (environ.get("APPIMAGE") or "").strip()
        if appimage:
            appimage_path = Path(appimage).expanduser().resolve()
            return LaunchTarget(
                executable=appimage_path,
                arguments=(),
                working_dir=appimage_path.parent,
                kind="appimage",
            )

    exe_path = Path(exe_str).resolve()
    if is_frozen:
        return LaunchTarget(
            executable=exe_path,
            arguments=(),
            working_dir=exe_path.parent,
            kind="bundle",
        )

    if _is_windows(platform_name):
        pythonw = exe_path.with_name("pythonw.exe")
        if pythonw.is_file():
            exe_path = pythonw
    return LaunchTarget(
        executable=exe_path,
        arguments=("-m", "sumi"),
        working_dir=Path.cwd(),
        kind="python",
    )


def linux_data_home(env: dict[str, str] | None = None) -> Path:
    environ = os.environ if env is None else env
    raw = (environ.get("XDG_DATA_HOME") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".local" / "share"


def linux_desktop_entry_path(env: dict[str, str] | None = None) -> Path:
    return linux_data_home(env) / "applications" / "sumi.desktop"


def linux_icon_path(env: dict[str, str] | None = None) -> Path:
    return linux_data_home(env) / "icons" / "hicolor" / "scalable" / "apps" / "sumi.svg"


def windows_shortcut_path(env: dict[str, str] | None = None) -> Path:
    environ = os.environ if env is None else env
    appdata = (environ.get("APPDATA") or "").strip()
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return base / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Sumi.lnk"


def windows_icon_path(env: dict[str, str] | None = None) -> Path:
    environ = os.environ if env is None else env
    appdata = (environ.get("APPDATA") or "").strip()
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return base / "Sumi" / "sumi.ico"


def _desktop_exec_quote(arg: str) -> str:
    """Quote an argument according to the Freedesktop Desktop Entry Exec specification."""
    needs_quote = any(ch in arg for ch in ' \t\n"\'\\><~|&;$*?#()`')
    if not needs_quote:
        return arg
    escaped = arg.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    return f'"{escaped}"'


def format_desktop_entry(target: LaunchTarget, icon_path: Path) -> str:
    exec_parts = [_desktop_exec_quote(str(target.executable))]
    exec_parts.extend(_desktop_exec_quote(arg) for arg in target.arguments)
    exec_parts.append("%F")
    lines = [
        "[Desktop Entry]",
        "Version=1.0",
        "Type=Application",
        "Name=Sumi",
        "GenericName=Typst Editor",
        "Comment=Typst desktop workspace for writing, math, tables, and sketches",
        "Comment[ja]=数式・表・手書き図に対応した Typst デスクトップエディター",
        f"Exec={' '.join(exec_parts)}",
        f"TryExec={target.executable}",
        f"Icon={icon_path}",
        "Terminal=false",
        "Categories=Office;TextEditor;Utility;",
        "Keywords=Typst;Editor;Math;Note;Sumi;エディタ;数式;",
        "StartupWMClass=Sumi",
        "MimeType=text/plain;",
        "",
    ]
    return "\n".join(lines)


def png_to_ico_bytes(png_bytes: bytes, size: int = 256) -> bytes:
    """Wrap a PNG image in a single-entry Windows .ico container (Vista+ PNG-in-ICO)."""
    dim = 0 if size >= 256 else size
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png_bytes), 6 + 16)
    return header + entry + png_bytes


def render_windows_icon(dest_path: Path) -> Path | None:
    """Render sumi/assets/mark.svg into a Windows .ico file using Qt."""
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QGuiApplication, QIcon

        if QGuiApplication.instance() is None:
            return None
        icon = QIcon(str(ASSETS / "mark.svg"))
        pixmap = icon.pixmap(256, 256)
        if pixmap.isNull():
            return None
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.WriteOnly)
        ok = pixmap.save(buf, "PNG")
        buf.close()
        if not ok or ba.isEmpty():
            return None
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(png_to_ico_bytes(bytes(ba), size=256))
        return dest_path
    except Exception:
        return None


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _build_windows_shortcut_script(
    shortcut_path: Path,
    target: LaunchTarget,
    icon_path: Path | None,
) -> str:
    args_str = subprocess.list2cmdline(list(target.arguments)) if target.arguments else ""
    icon_line = (
        f"$shortcut.IconLocation = {_ps_quote(str(icon_path) + ',0')}"
        if icon_path is not None
        else f"$shortcut.IconLocation = {_ps_quote(str(target.executable) + ',0')}"
    )
    return "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "$shell = New-Object -ComObject WScript.Shell",
        f"$shortcut = $shell.CreateShortcut({_ps_quote(str(shortcut_path))})",
        f"$shortcut.TargetPath = {_ps_quote(str(target.executable))}",
        f"$shortcut.Arguments = {_ps_quote(args_str)}",
        f"$shortcut.WorkingDirectory = {_ps_quote(str(target.working_dir))}",
        "$shortcut.Description = 'Sumi — Typst Editor'",
        icon_line,
        "$shortcut.Save()",
    ])


def get_registration_status(
    *,
    platform_name: str | None = None,
    env: dict[str, str] | None = None,
    override_executable: Path | None = None,
    frozen: bool | None = None,
    sys_executable: str | None = None,
) -> RegistrationStatus:
    if _is_linux(platform_name):
        entry = linux_desktop_entry_path(env)
        target = resolve_launch_target(
            platform_name=platform_name,
            override_executable=override_executable,
            env=env,
            frozen=frozen,
            sys_executable=sys_executable,
        )
        return RegistrationStatus(
            supported=True,
            registered=entry.is_file(),
            entry_path=entry,
            platform_label="Linux (.desktop)",
            launcher_hint="Wofi・Rofi・アプリケーションメニューなどのアプリ検索から「Sumi」を起動できます。",
            target=target,
        )

    if _is_windows(platform_name):
        shortcut = windows_shortcut_path(env)
        target = resolve_launch_target(
            platform_name=platform_name,
            override_executable=override_executable,
            env=env,
            frozen=frozen,
            sys_executable=sys_executable,
        )
        return RegistrationStatus(
            supported=True,
            registered=shortcut.is_file(),
            entry_path=shortcut,
            platform_label="Windows (スタートメニュー)",
            launcher_hint="PowerToys Run や Windows スタートメニューのアプリ検索から「Sumi」を起動できます。",
            target=target,
        )

    return RegistrationStatus(
        supported=False,
        registered=False,
        entry_path=None,
        platform_label="未対応 OS",
        launcher_hint="現在の OS はアプリランチャー登録に対応していません。",
        target=None,
    )


def register_desktop_app(
    *,
    platform_name: str | None = None,
    env: dict[str, str] | None = None,
    override_executable: Path | None = None,
    frozen: bool | None = None,
    sys_executable: str | None = None,
    run_fn: Callable | None = None,
) -> Path:
    """Register Sumi in the OS app launcher and return the created entry path."""
    target = resolve_launch_target(
        platform_name=platform_name,
        override_executable=override_executable,
        env=env,
        frozen=frozen,
        sys_executable=sys_executable,
    )
    runner = run_fn or subprocess.run

    if _is_linux(platform_name):
        entry_path = linux_desktop_entry_path(env)
        icon_path = linux_icon_path(env)
        try:
            icon_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ASSETS / "mark.svg", icon_path)
            entry_path.parent.mkdir(parents=True, exist_ok=True)
            entry_path.write_text(format_desktop_entry(target, icon_path), encoding="utf-8")
        except OSError as exc:
            raise DesktopEntryError(f".desktop ファイルの登録に失敗しました: {exc}") from exc

        update_db = shutil.which("update-desktop-database")
        if update_db:
            try:
                runner(
                    [update_db, str(entry_path.parent)],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                )
            except Exception:
                pass
        return entry_path

    if _is_windows(platform_name):
        shortcut_path = windows_shortcut_path(env)
        shortcut_path.parent.mkdir(parents=True, exist_ok=True)
        ico_path = render_windows_icon(windows_icon_path(env))
        script = _build_windows_shortcut_script(shortcut_path, target, ico_path)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            result = runner(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    script,
                ],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=creationflags,
            )
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "").strip()
                raise DesktopEntryError(f"ショートカットの作成に失敗しました: {detail}")
        except DesktopEntryError:
            raise
        except Exception as exc:
            raise DesktopEntryError(f"ショートカットの作成に失敗しました: {exc}") from exc
        return shortcut_path

    raise DesktopEntryError("現在の OS はアプリランチャー登録に対応していません。")


def unregister_desktop_app(
    *,
    platform_name: str | None = None,
    env: dict[str, str] | None = None,
    run_fn: Callable | None = None,
) -> bool:
    """Remove Sumi from the OS app launcher. Returns True if an entry was removed."""
    runner = run_fn or subprocess.run
    removed = False

    if _is_linux(platform_name):
        entry_path = linux_desktop_entry_path(env)
        icon_path = linux_icon_path(env)
        if entry_path.exists():
            entry_path.unlink()
            removed = True
        if icon_path.exists():
            icon_path.unlink()
        update_db = shutil.which("update-desktop-database")
        if update_db and entry_path.parent.is_dir():
            try:
                runner(
                    [update_db, str(entry_path.parent)],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                )
            except Exception:
                pass
        return removed

    if _is_windows(platform_name):
        shortcut_path = windows_shortcut_path(env)
        ico_path = windows_icon_path(env)
        if shortcut_path.exists():
            shortcut_path.unlink()
            removed = True
        if ico_path.exists():
            ico_path.unlink()
        return removed

    raise DesktopEntryError("現在の OS はアプリランチャー登録に対応していません。")
