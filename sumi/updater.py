"""GitHub Releases updater for Sumi desktop builds."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
from typing import Callable
import urllib.error
import urllib.request
import zipfile

from . import GITHUB_REPO, __version__

API_BASE = "https://api.github.com"
_SEMVER_RE = re.compile(
    r"^[vV]?(?P<major>\d+)\.(?P<minor>\d+)(?:\.(?P<patch>\d+))?"
    r"(?:-(?P<pre>[0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)


class UpdateError(RuntimeError):
    """Raised when checking, downloading, or applying an update fails."""


class UpdateCancelled(UpdateError):
    """Raised when the user cancels a download."""


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    download_url: str
    size: int = 0


@dataclass(frozen=True)
class ReleaseInfo:
    tag_name: str
    name: str
    prerelease: bool
    published_at: str
    html_url: str
    body: str
    asset: ReleaseAsset

    @property
    def display_version(self) -> str:
        return self.tag_name


def current_version() -> str:
    return __version__


def normalize_version(tag: str) -> str:
    return (tag or "").strip().lstrip("vV")


def _prerelease_key(pre: str) -> tuple[tuple[int, int | str], ...]:
    parts: list[tuple[int, int | str]] = []
    for token in re.split(r"[.-]", pre):
        if not token:
            continue
        if token.isdigit():
            parts.append((0, int(token)))
        else:
            parts.append((1, token.lower()))
    return tuple(parts)


def parse_version(tag: str) -> tuple[int, int, int, int, tuple[tuple[int, int | str], ...]] | None:
    """Parse a release tag like 'v0.2.1' or 'v0.2.1-preview.2' into a comparable tuple."""
    match = _SEMVER_RE.match((tag or "").strip())
    if not match:
        return None
    major = int(match.group("major"))
    minor = int(match.group("minor"))
    patch = int(match.group("patch") or 0)
    pre = match.group("pre")
    if pre:
        return (major, minor, patch, 0, _prerelease_key(pre))
    return (major, minor, patch, 1, ())


def is_newer_version(candidate: str, current: str | None = None) -> bool:
    cur = current if current is not None else current_version()
    cand_parsed = parse_version(candidate)
    cur_parsed = parse_version(cur)
    if cand_parsed is not None and cur_parsed is not None:
        return cand_parsed > cur_parsed
    return normalize_version(candidate) != normalize_version(cur)


def is_same_version(candidate: str, current: str | None = None) -> bool:
    cur = current if current is not None else current_version()
    cand_parsed = parse_version(candidate)
    cur_parsed = parse_version(cur)
    if cand_parsed is not None and cur_parsed is not None:
        return cand_parsed == cur_parsed
    return normalize_version(candidate) == normalize_version(cur)


def _is_windows(platform_name: str | None = None) -> bool:
    plat = (platform_name or sys.platform).lower()
    return plat.startswith("win") or plat == "cygwin"


def _is_linux(platform_name: str | None = None) -> bool:
    plat = (platform_name or sys.platform).lower()
    return plat.startswith("linux")


def expected_executable_name(platform_name: str | None = None) -> str:
    return "Sumi.exe" if _is_windows(platform_name) else "Sumi"


def is_frozen_app() -> bool:
    return bool(getattr(sys, "frozen", False))


def current_install_dir() -> Path | None:
    if not is_frozen_app():
        return None
    return Path(sys.executable).resolve().parent


def select_platform_asset(
    assets: list[dict],
    platform_name: str | None = None,
) -> ReleaseAsset | None:
    """Pick the desktop release archive matching the current OS."""
    parsed: list[ReleaseAsset] = []
    for raw in assets or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "")
        url = str(raw.get("browser_download_url") or "")
        size = int(raw.get("size") or 0)
        if name and url:
            parsed.append(ReleaseAsset(name=name, download_url=url, size=size))

    if _is_windows(platform_name):
        for asset in parsed:
            if asset.name.lower() == "sumi-windows-x64.zip":
                return asset
        for asset in parsed:
            lower = asset.name.lower()
            if "windows" in lower and lower.endswith(".zip"):
                return asset
        return None

    if _is_linux(platform_name):
        for asset in parsed:
            if asset.name.lower() == "sumi-linux-x64.tar.gz":
                return asset
        for asset in parsed:
            lower = asset.name.lower()
            if "linux" in lower and (lower.endswith(".tar.gz") or lower.endswith(".tgz")):
                return asset
        return None

    return None


_LINUX_CA_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/ca-certificates/extracted/tls-ca-bundle.pem",
    "/etc/ssl/cert.pem",
)


def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if sys.platform.startswith("linux"):
        for bundle in _LINUX_CA_BUNDLES:
            if os.path.isfile(bundle):
                try:
                    ctx.load_verify_locations(cafile=bundle)
                except OSError:
                    pass
    try:
        import certifi

        cafile = certifi.where()
        if cafile and os.path.isfile(cafile):
            ctx.load_verify_locations(cafile=cafile)
    except Exception:
        pass
    return ctx


def _default_open(request: urllib.request.Request, timeout: float):
    return urllib.request.urlopen(request, timeout=timeout, context=_ssl_context())


def _release_sort_key(release: ReleaseInfo):
    parsed = parse_version(release.tag_name)
    if parsed is not None:
        return (1, parsed, release.published_at)
    return (0, (0, 0, 0, 0, ()), release.published_at)


def parse_releases_payload(
    payload: object,
    *,
    include_prereleases: bool = False,
    platform_name: str | None = None,
) -> list[ReleaseInfo]:
    if not isinstance(payload, list):
        raise UpdateError("GitHub Releases の応答形式が不正です。")
    releases: list[ReleaseInfo] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        if item.get("draft"):
            continue
        is_pre = bool(item.get("prerelease"))
        if is_pre and not include_prereleases:
            continue
        asset = select_platform_asset(item.get("assets") or [], platform_name=platform_name)
        if asset is None:
            continue
        tag = str(item.get("tag_name") or "").strip()
        if not tag:
            continue
        releases.append(
            ReleaseInfo(
                tag_name=tag,
                name=str(item.get("name") or tag).strip() or tag,
                prerelease=is_pre,
                published_at=str(item.get("published_at") or ""),
                html_url=str(item.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases/tag/{tag}"),
                body=str(item.get("body") or "").strip(),
                asset=asset,
            )
        )
    releases.sort(key=_release_sort_key, reverse=True)
    return releases


def fetch_releases(
    repo: str = GITHUB_REPO,
    *,
    include_prereleases: bool = False,
    platform_name: str | None = None,
    timeout: float = 15.0,
    opener: Callable | None = None,
) -> list[ReleaseInfo]:
    """Fetch desktop-compatible releases from GitHub Releases API."""
    url = f"{API_BASE}/repos/{repo}/releases?per_page=50"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Sumi/{__version__}",
        },
    )
    open_fn = opener or _default_open
    try:
        with open_fn(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            raise UpdateError("GitHub API のレート制限に達しました。しばらく待ってから再試行してください。") from exc
        if exc.code == 404:
            raise UpdateError(f"リポジトリ ({repo}) のリリースが見つかりませんでした。") from exc
        raise UpdateError(f"GitHub からのリリース取得に失敗しました (HTTP {exc.code})。") from exc
    except urllib.error.URLError as exc:
        raise UpdateError(f"GitHub に接続できませんでした: {exc.reason}") from exc
    except OSError as exc:
        raise UpdateError(f"ネットワークエラーが発生しました: {exc}") from exc

    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise UpdateError("GitHub API の JSON 応答を解析できませんでした。") from exc

    return parse_releases_payload(
        payload,
        include_prereleases=include_prereleases,
        platform_name=platform_name,
    )


def latest_release(releases: list[ReleaseInfo]) -> ReleaseInfo | None:
    return releases[0] if releases else None


def format_size(num_bytes: int) -> str:
    if num_bytes <= 0:
        return ""
    units = ("B", "KB", "MB", "GB")
    value = float(num_bytes)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"


def download_release_asset(
    asset: ReleaseAsset,
    dest_path: Path,
    *,
    progress: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    timeout: float = 30.0,
    opener: Callable | None = None,
) -> Path:
    """Download a release archive to dest_path with progress and cancellation support."""
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(
        asset.download_url,
        headers={
            "Accept": "application/octet-stream",
            "User-Agent": f"Sumi/{__version__}",
        },
    )
    open_fn = opener or _default_open
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    try:
        with open_fn(request, timeout=timeout) as response, tmp_path.open("wb") as out:
            header_len = response.headers.get("Content-Length") if hasattr(response, "headers") and response.headers else None
            total = int(header_len) if header_len and str(header_len).isdigit() else asset.size
            downloaded = 0
            if progress:
                progress(0, total)
            while True:
                if cancel_check and cancel_check():
                    raise UpdateCancelled("ダウンロードをキャンセルしました。")
                chunk = response.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if progress:
                    progress(downloaded, total)
        os.replace(tmp_path, dest_path)
        return dest_path
    except UpdateCancelled:
        tmp_path.unlink(missing_ok=True)
        raise
    except urllib.error.HTTPError as exc:
        tmp_path.unlink(missing_ok=True)
        raise UpdateError(f"アーカイブのダウンロードに失敗しました (HTTP {exc.code})。") from exc
    except urllib.error.URLError as exc:
        tmp_path.unlink(missing_ok=True)
        raise UpdateError(f"ダウンロード中に接続が切れました: {exc.reason}") from exc
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise UpdateError(f"アーカイブの保存に失敗しました: {exc}") from exc


def _ensure_within(base: Path, target: Path) -> None:
    resolved_base = base.resolve()
    resolved_target = target.resolve()
    if resolved_target != resolved_base and not resolved_target.is_relative_to(resolved_base):
        raise UpdateError("アーカイブ内に不正なパスが含まれています。")


def _locate_payload_dir(extract_dir: Path, *, platform_name: str | None = None) -> Path:
    exe_name = expected_executable_name(platform_name)
    if (extract_dir / exe_name).is_file():
        return extract_dir
    nested = extract_dir / "Sumi"
    if (nested / exe_name).is_file():
        return nested
    entries = [p for p in extract_dir.iterdir() if p.is_dir()]
    if len(entries) == 1 and (entries[0] / exe_name).is_file():
        return entries[0]
    raise UpdateError(f"展開したアーカイブに実行ファイル ({exe_name}) が見つかりませんでした。")


def extract_release_archive(
    archive_path: Path,
    extract_dir: Path,
    *,
    platform_name: str | None = None,
) -> Path:
    """Safely extract a .zip or .tar.gz release archive and return the Sumi payload directory."""
    archive_path = Path(archive_path)
    extract_dir = Path(extract_dir)
    extract_dir.mkdir(parents=True, exist_ok=True)
    lower = archive_path.name.lower()

    try:
        if lower.endswith(".zip"):
            with zipfile.ZipFile(archive_path, "r") as zf:
                for info in zf.infolist():
                    target = extract_dir / info.filename
                    _ensure_within(extract_dir, target)
                zf.extractall(extract_dir)
        elif lower.endswith(".tar.gz") or lower.endswith(".tgz"):
            with tarfile.open(archive_path, "r:gz") as tf:
                for member in tf.getmembers():
                    if member.name.startswith("/") or ".." in Path(member.name).parts:
                        raise UpdateError("アーカイブ内に不正なパスが含まれています。")
                    target = extract_dir / member.name
                    _ensure_within(extract_dir, target)
                    if member.issym() or member.islnk():
                        link_target = (target.parent / member.linkname).resolve()
                        _ensure_within(extract_dir, link_target)
                try:
                    tf.extractall(extract_dir, filter="data")
                except TypeError:
                    tf.extractall(extract_dir)
        else:
            raise UpdateError(f"未対応のアーカイブ形式です: {archive_path.name}")
    except UpdateError:
        raise
    except (zipfile.BadZipFile, tarfile.TarError, OSError) as exc:
        raise UpdateError(f"アーカイブの展開に失敗しました: {exc}") from exc

    return _locate_payload_dir(extract_dir, platform_name=platform_name)


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def write_update_script(
    payload_dir: Path,
    install_dir: Path,
    *,
    staging_dir: Path,
    pid: int | None = None,
    executable_name: str | None = None,
    platform_name: str | None = None,
    relaunch: bool = True,
) -> Path:
    """Create the OS-specific helper script that swaps install_dir after Sumi exits."""
    payload_dir = Path(payload_dir).resolve()
    install_dir = Path(install_dir).resolve()
    staging_dir = Path(staging_dir).resolve()
    staging_dir.mkdir(parents=True, exist_ok=True)
    backup_dir = staging_dir / "backup"
    exe_name = executable_name or expected_executable_name(platform_name)
    wait_pid = os.getpid() if pid is None else int(pid)

    if _is_windows(platform_name):
        script_path = staging_dir / "apply_update.ps1"
        relaunch_line = (
            'Start-Process -FilePath (Join-Path $installDir $exeName) -WorkingDirectory $installDir'
            if relaunch
            else ""
        )
        script = f"""$ErrorActionPreference = 'Stop'
$waitPid = {wait_pid}
$payloadDir = {_ps_quote(str(payload_dir))}
$installDir = {_ps_quote(str(install_dir))}
$backupDir = {_ps_quote(str(backup_dir))}
$stagingDir = {_ps_quote(str(staging_dir))}
$exeName = {_ps_quote(exe_name)}

for ($i = 0; $i -lt 150; $i++) {{
    if (-not (Get-Process -Id $waitPid -ErrorAction SilentlyContinue)) {{ break }}
    Start-Sleep -Milliseconds 200
}}
Start-Sleep -Milliseconds 400

if (Test-Path $backupDir) {{ Remove-Item -Recurse -Force $backupDir }}
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null

$moved = @()
try {{
    Get-ChildItem -LiteralPath $installDir -Force | ForEach-Object {{
        Move-Item -LiteralPath $_.FullName -Destination (Join-Path $backupDir $_.Name) -Force
        $moved += $_.Name
    }}
    Get-ChildItem -LiteralPath $payloadDir -Force | ForEach-Object {{
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $installDir $_.Name) -Recurse -Force
    }}
}} catch {{
    Get-ChildItem -LiteralPath $installDir -Force -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem -LiteralPath $backupDir -Force -ErrorAction SilentlyContinue | ForEach-Object {{
        Move-Item -LiteralPath $_.FullName -Destination (Join-Path $installDir $_.Name) -Force -ErrorAction SilentlyContinue
    }}
    throw
}}

{relaunch_line}
try {{ Remove-Item -LiteralPath $stagingDir -Recurse -Force -ErrorAction SilentlyContinue }} catch {{}}
"""
        script_path.write_text(script, encoding="utf-8")
        return script_path

    script_path = staging_dir / "apply_update.sh"
    relaunch_line = (
        '"$INSTALL_DIR/$EXE_NAME" >/dev/null 2>&1 &\n'
        if relaunch
        else ""
    )
    script = f"""#!/bin/sh
set -eu
WAIT_PID={wait_pid}
PAYLOAD_DIR={_sh_quote(str(payload_dir))}
INSTALL_DIR={_sh_quote(str(install_dir))}
BACKUP_DIR={_sh_quote(str(backup_dir))}
STAGING_DIR={_sh_quote(str(staging_dir))}
EXE_NAME={_sh_quote(exe_name)}

i=0
while [ "$i" -lt 150 ]; do
    if ! kill -0 "$WAIT_PID" 2>/dev/null; then
        break
    fi
    sleep 0.2
    i=$((i + 1))
done
sleep 0.2

rm -rf "$BACKUP_DIR"
mkdir -p "$BACKUP_DIR"

rollback() {{
    rm -rf "$INSTALL_DIR"/* "$INSTALL_DIR"/.[!.]* "$INSTALL_DIR"/..?* 2>/dev/null || true
    cp -a "$BACKUP_DIR"/. "$INSTALL_DIR"/ 2>/dev/null || true
}}

for entry in "$INSTALL_DIR"/* "$INSTALL_DIR"/.[!.]* "$INSTALL_DIR"/..?*; do
    [ -e "$entry" ] || [ -L "$entry" ] || continue
    mv "$entry" "$BACKUP_DIR"/
done

if ! cp -a "$PAYLOAD_DIR"/. "$INSTALL_DIR"/; then
    rollback
    exit 1
fi

chmod +x "$INSTALL_DIR/$EXE_NAME" 2>/dev/null || true
{relaunch_line}rm -rf "$STAGING_DIR" 2>/dev/null || true
"""
    script_path.write_text(script, encoding="utf-8")
    script_path.chmod(script_path.stat().st_mode | stat.S_IXUSR)
    return script_path


def launch_self_update(
    payload_dir: Path,
    install_dir: Path,
    *,
    staging_dir: Path,
    pid: int | None = None,
    executable_name: str | None = None,
    platform_name: str | None = None,
    relaunch: bool = True,
) -> Path:
    """Spawn the detached helper script that replaces the current installation and restarts Sumi."""
    script_path = write_update_script(
        payload_dir,
        install_dir,
        staging_dir=staging_dir,
        pid=pid,
        executable_name=executable_name,
        platform_name=platform_name,
        relaunch=relaunch,
    )
    if _is_windows(platform_name):
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-File",
                str(script_path),
            ],
            close_fds=True,
            creationflags=flags,
        )
    else:
        subprocess.Popen(
            ["/bin/sh", str(script_path)],
            start_new_session=True,
            close_fds=True,
        )
    return script_path


def create_staging_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="sumi-update-"))


def copy_payload_to_directory(payload_dir: Path, target_dir: Path) -> Path:
    """Copy an extracted Sumi payload into a user-selected directory (non-frozen mode)."""
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    for entry in Path(payload_dir).iterdir():
        dest = target_dir / entry.name
        if entry.is_dir():
            shutil.copytree(entry, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(entry, dest)
    return target_dir
