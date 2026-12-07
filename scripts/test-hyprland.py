"""Run in a dedicated Hyprland session with /dev/uinput and python-evdev."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sumi.sketch.mapping import Mapping, available, hypr


def wait(probe, message, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if value := probe():
            return value
        time.sleep(0.12)
    raise AssertionError(message)


def client(folder):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QLabel, QVBoxLayout
    from sumi.sketch.canvas import Canvas
    from sumi.sketch.document import new_document
    from sumi.sketch.pen_buttons import PenButtons
    from sumi.sketch.preferences import DEFAULTS

    app = QApplication([])
    dialog = QDialog()
    dialog.setWindowTitle("Sumi mapping test")
    dialog.resize(700, 460)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel("Toolbar"))
    canvas = Canvas(new_document(), None, DEFAULTS.copy())
    layout.addWidget(canvas)
    clicks = []

    def record(name):
        clicks.append(name)
        (folder / "buttons").write_text(json.dumps(clicks))

    PenButtons(canvas, lambda name: lambda: record(name))
    mapping = Mapping(dialog, canvas)
    mapping.changed.connect(lambda error: print(error, flush=True) if error else None)
    canvas.changed.connect(lambda: (folder / "stroke").write_text(json.dumps(canvas.objects)))

    def command():
        path = folder / "command"
        if path.exists():
            cmd = path.read_text()
            path.unlink()
            if cmd == "toggle":
                mapping.toggle()
            elif cmd == "resize":
                layout.setContentsMargins(70, 50, 80, 60)
            elif cmd == "close":
                dialog.close()

    timer = QTimer(interval=80)
    timer.timeout.connect(command)
    timer.start()
    dialog.show()
    app.aboutToQuit.connect(mapping.close)
    app.exec()


def verify():
    from evdev import AbsInfo, UInput, ecodes as e

    if not available() or os.getenv("QT_QPA_PLATFORM") == "offscreen":
        raise SystemExit("Run inside an isolated Hyprland session with the Wayland Qt platform.")
    assert not [t for t in hypr("devices")["tablets"] if t.get("name")], "Use a session without other tablets"

    def region():
        return [
            hypr("getoption", "input:tablet:" + name)[kind]
            for name, kind in (
                ("region_position", "vec2"),
                ("region_size", "vec2"),
                ("absolute_region_position", "int"),
            )
        ]

    original = region()
    axes = [
        (code, AbsInfo(0, 0, limit, 0, 0, res))
        for code, limit, res in ((e.ABS_X, 16000, 100), (e.ABS_Y, 10000, 100), (e.ABS_PRESSURE, 1023, 0))
    ]
    device = {e.EV_KEY: [e.BTN_TOOL_PEN, e.BTN_TOUCH, e.BTN_STYLUS, e.BTN_STYLUS2], e.EV_ABS: axes}
    with (
        UInput(device, name="Sumi Virtual Pen", vendor=0x1234, product=0x1234) as tablet,
        UInput({e.EV_REL: [e.REL_X, e.REL_Y], e.EV_KEY: [e.BTN_LEFT]}, name="Sumi Test Mouse") as mouse,
        tempfile.TemporaryDirectory() as tmp,
    ):
        wait(
            lambda: any(t.get("name") for t in hypr("devices")["tablets"]),
            "Tablet not detected by compositor",
        )
        folder = Path(tmp)

        def send(cmd):
            (folder / "tmp").write_text(cmd)
            (folder / "tmp").replace(folder / "command")

        for termination in ("close", "kill"):
            process = subprocess.Popen([sys.executable, __file__, "--client", tmp])
            try:
                wait(
                    lambda: hypr("activewindow").get("pid") == process.pid, "Qt client did not acquire focus"
                )
                send("toggle")
                wait(lambda: region()[2] == 1 and region()[:2] != original[:2], "Canvas Mode was not applied")
                before = region()[1]
                send("resize")
                wait(lambda: region()[1] != before, "Canvas bounds did not track resize")
                if termination == "close":
                    mouse.write(e.EV_REL, e.REL_X, 1)
                    mouse.syn()
                    time.sleep(0.2)
                    tablet.write(e.EV_KEY, e.BTN_TOOL_PEN, 1)
                    tablet.write(e.EV_ABS, e.ABS_X, 8000)
                    tablet.write(e.EV_ABS, e.ABS_Y, 5000)
                    tablet.syn()
                    time.sleep(0.2)
                    # Linux Artist Mode emits BTN_STYLUS2 for Button 1 and BTN_STYLUS for Button 2.
                    for button in (e.BTN_STYLUS2, e.BTN_STYLUS):
                        tablet.write(e.EV_KEY, button, 1)
                        tablet.syn()
                        time.sleep(0.08)
                        tablet.write(e.EV_KEY, button, 0)
                        tablet.syn()
                        time.sleep(0.08)
                    wait(
                        lambda: (
                            (folder / "buttons").exists()
                            and json.loads((folder / "buttons").read_text()) == ["Button1", "Button2"]
                        ),
                        "Artist Mode side-button events were not received once each",
                    )
                    assert not (folder / "stroke").exists(), "Barrel button drew an unintended stroke"
                    tablet.write(e.EV_KEY, e.BTN_TOUCH, 1)
                    tablet.write(e.EV_ABS, e.ABS_PRESSURE, 250)
                    tablet.syn()
                    time.sleep(0.2)
                    tablet.write(e.EV_ABS, e.ABS_X, 8500)
                    tablet.write(e.EV_ABS, e.ABS_PRESSURE, 800)
                    tablet.syn()
                    time.sleep(0.2)
                    tablet.write(e.EV_KEY, e.BTN_TOUCH, 0)
                    tablet.write(e.EV_ABS, e.ABS_PRESSURE, 0)
                    tablet.syn()
                    tablet.write(e.EV_KEY, e.BTN_TOOL_PEN, 0)
                    tablet.syn()
                    wait(lambda: (folder / "stroke").is_file(), "Mapped pen did not draw on the Qt canvas")
                    points = json.loads((folder / "stroke").read_text())[-1]["points"]
                    assert max(p[2] for p in points) > min(p[2] for p in points), points
                    send("close")
                else:
                    process.kill()
                process.wait(timeout=10)
                wait(lambda: region() == original, "Previous tablet region was not restored")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
    print(
        "PASS: pen side buttons, virtual tablet pressure, canvas mapping, resize, close, and crash recovery",
        flush=True,
    )


if __name__ == "__main__":
    if sys.argv[1:2] == ["--client"]:
        client(Path(sys.argv[2]))
    else:
        verify()
