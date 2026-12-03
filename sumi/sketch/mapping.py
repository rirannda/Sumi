"""Temporary Hyprland settings are owned by a separate, pipe-watching process."""

import json
import multiprocessing as mp
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

from PySide6.QtCore import QObject, QPoint, QTimer, Signal
from PySide6.QtWidgets import QApplication


def ipc_socket():
    return (
        Path(os.getenv("XDG_RUNTIME_DIR", ""))
        / "hypr"
        / os.getenv("HYPRLAND_INSTANCE_SIGNATURE", "")
        / ".socket.sock"
    )


def available():
    return (
        sys.platform.startswith("linux")
        and bool(os.getenv("HYPRLAND_INSTANCE_SIGNATURE"))
        and (ipc_socket().is_socket() or bool(shutil.which("hyprctl")))
    )


def hypr(*args, json_result=True):
    path = ipc_socket()
    if path.is_socket():
        # hyprctl uses the same request socket. Polling it directly avoids starting
        # multiple CLI processes per frame of a window move or resize.
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(3)
            connection.connect(str(path))
            request = ("j/" if json_result else "/") + " ".join(args)
            connection.sendall(request.encode())
            with connection.makefile("rb") as stream:
                reply = stream.read().decode()
    else:
        result = subprocess.run(
            ["hyprctl", *(["-j"] if json_result else []), *args],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
        reply = result.stdout
    if json_result:
        return json.loads(reply)
    if reply.strip().lower() != "ok":
        raise ValueError(reply.strip() or "Hyprland が変更を拒否しました。")


def canvas_region(window, geometry, aspect):
    left, top, width, height, dw, dh = geometry
    sx, sy = window["size"][0] / dw, window["size"][1] / dh
    x, y = window["at"][0] + left * sx, window["at"][1] + top * sy
    w, h = width * sx, height * sy
    rw, rh = min(w, h * aspect), min(h, w / aspect)
    return round(x + (w - rw) / 2), round(y + (h - rh) / 2), max(1, round(rw)), max(1, round(rh))


class HyprlandBackend:
    names = ("absolute_region_position", "region_position", "region_size")

    def __init__(self):
        self.original = {}
        self.device = self.last = None

    def tablet(self):
        tablets = [
            d
            for d in hypr("devices")["tablets"]
            if d.get("name") and d.get("type") not in ("tabletPad", "tabletTool")
        ]
        if len(tablets) != 1:
            raise ValueError("対象のペンタブレットを一台に特定できません。")
        return tablets[0]["name"], tablets[0]["address"]

    def option(self, prefix, name):
        info = hypr("getoption", prefix + name)
        if "vec2" in info:
            return " ".join(map(str, info["vec2"]))
        return str(info["int"] if "int" in info else info["str"])

    def acquire(self):
        if not hypr("version"):
            raise ValueError("Hyprland のバージョンを確認できません。")
        self.device = self.tablet()
        global_prefix = "input:tablet:"
        device_prefix = f"device[{self.device[0]}]:"
        # Do not materialize inherited per-device overrides. Global changes are
        # safe only with one tablet; explicit per-device values take precedence.
        self.prefixes = {}
        for name in (*self.names, "output", "relative_input"):
            prefix = global_prefix
            try:
                if hypr("getoption", device_prefix + name).get("set"):
                    prefix = device_prefix
            except (ValueError, OSError, subprocess.SubprocessError):
                pass
            self.prefixes[name] = prefix
        if int(self.option(self.prefixes["relative_input"], "relative_input")):
            raise ValueError("Canvas Mode には絶対座標入力のタブレットが必要です。")
        self.output = self.option(self.prefixes["output"], "output")
        self.snapshot = {name: self.option(self.prefixes[name], name) for name in self.names}

    def apply(self, rect):
        x, y, w, h = rect
        if self.output not in ("", "[[EMPTY]]"):
            monitors = hypr("monitors")
            monitor = next(
                (
                    m
                    for m in monitors
                    if m["name"] == self.output or self.output == "current" and m["focused"]
                ),
                None,
            )
            if not monitor:
                raise ValueError("タブレットの出力先を特定できません。")
            x, y = x - monitor["x"], y - monitor["y"]
        values = ("1", f"{x} {y}", f"{w} {h}")
        if values != self.last:
            for name, value in zip(self.names, values):
                key = self.prefixes[name] + name
                self.original.setdefault(key, self.snapshot[name])
                hypr("keyword", key, value, json_result=False)
            self.last = values

    def restore(self):
        failures = []
        for key, value in reversed(list(self.original.items())):
            try:
                hypr("keyword", key, value, json_result=False)
                del self.original[key]
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                failures.append(str(exc))
        self.last = None
        if failures:
            raise ValueError("入力領域の復元を再試行しています。" + " ".join(failures))


def watch(pipe, pid, title):
    backend = HyprlandBackend()
    import fcntl

    lock = None
    workspace = None
    mode = False
    try:
        while True:
            if not mode and backend.original:
                try:
                    backend.restore()
                except ValueError:
                    time.sleep(0.3)
                    if not pipe.poll():
                        continue
            if lock and not mode and not backend.original:
                lock.close()
                lock = None
            message = pipe.recv()
            if message is None:
                break
            try:
                if message is False:
                    backend.restore()
                    mode = False
                else:
                    geometry, aspect, drawing = message
                    window = hypr("activewindow")
                    if window.get("pid") != pid or window.get("title") != title:
                        raise ValueError("キャンバスからフォーカスが移動しました。")
                    if not mode:
                        if backend.original:
                            raise ValueError("以前の入力領域を復元中です。")
                        lock = (
                            Path(os.environ["XDG_RUNTIME_DIR"])
                            / ("sumi-tablet-" + os.environ["HYPRLAND_INSTANCE_SIGNATURE"] + ".lock")
                        ).open("a")
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        workspace = hypr("activeworkspace")["id"]
                        backend.acquire()
                    elif hypr("activeworkspace")["id"] != workspace:
                        raise ValueError("ワークスペースが切り替わりました。")
                    elif backend.tablet() != backend.device:
                        raise ValueError("タブレットの接続が変わりました。")
                    if not drawing:
                        backend.apply(canvas_region(window, geometry, aspect))
                    mode = True
                pipe.send((mode, ""))
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                error = str(exc)
                try:
                    backend.restore()
                except ValueError as restoring:
                    error = str(restoring)
                pipe.send((False, error))
                mode = False
    except (OSError, EOFError):
        pass
    finally:
        # Transient IPC failures during monitor hotplug must not strand the mapping.
        while backend.original:
            try:
                backend.restore()
            except ValueError:
                if not ipc_socket().is_socket():
                    break
                time.sleep(0.3)
        if lock:
            lock.close()
        pipe.close()


class Mapping(QObject):
    changed = Signal(str)

    def __init__(self, dialog, canvas):
        super().__init__(dialog)
        self.dialog, self.canvas = dialog, canvas
        self.enabled = available()
        self.requested = self.busy = self.active = False
        self.process = self.pipe = None
        self.timer = QTimer(self, interval=220)
        self.timer.timeout.connect(self.tick)
        QApplication.instance().applicationStateChanged.connect(self.focus_changed)

    def focus_changed(self, *_):
        if not self.dialog.isActiveWindow():
            self.disable()

    def toggle(self):
        if self.requested:
            self.disable()
        elif self.enabled:
            if self.canvas.gesture:
                self.changed.emit("ペンを離してから切り替えてください。")
                return
            if self.process is None:
                ctx = mp.get_context("spawn")
                self.pipe, child = ctx.Pipe()
                self.process = ctx.Process(target=watch, args=(child, os.getpid(), self.dialog.windowTitle()))
                self.process.start()
                child.close()
            self.requested = True
            self.timer.start()
            self.tick()

    def disable(self):
        if self.requested:
            self.requested = False
            self.tick()

    def tick(self):
        try:
            if self.busy:
                if not self.pipe.poll():
                    return
                self.active, error = self.pipe.recv()
                self.busy = False
                if error:
                    self.requested = False
                    self.changed.emit(error)
                else:
                    self.changed.emit("")
            if not self.dialog.isVisible() or not self.dialog.isActiveWindow():
                self.requested = False
            if self.requested:
                c, d = self.canvas, self.dialog
                pos = c.mapTo(d, QPoint(0, 0))
                self.pipe.send(
                    (
                        (pos.x(), pos.y(), c.width(), c.height(), d.width(), d.height()),
                        c.prefs["aspect"],
                        bool(c.gesture),
                    )
                )
            elif self.active:
                self.pipe.send(False)
            else:
                self.timer.stop()
                return
            self.busy = True
        except (OSError, EOFError) as exc:
            self.close()
            self.changed.emit(str(exc))

    def close(self):
        self.timer.stop()
        if self.pipe:
            try:
                self.pipe.send(None)
            except OSError:
                pass
            self.pipe.close()
            self.process.join(0.3)
        self.pipe = self.process = None
        self.active = self.requested = self.busy = False
