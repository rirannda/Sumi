"""Stylus shortcut input on a drawing surface, editor viewport, or binding field."""

import sys

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent, QInputDevice

# OTD's Adaptive Binding uses right/middle for Button 1/2 in mouse mode.
# Linux Artist Mode exposes BTN_STYLUS2/BTN_STYLUS, respectively, to Qt.
BUTTON_NAMES = {Qt.RightButton: "Button1", Qt.MiddleButton: "Button2", Qt.BackButton: "Button3"}
TABLET = (QEvent.TabletPress, QEvent.TabletRelease)
MOUSE = (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.MouseButtonRelease)


class PenButtons(QObject):
    """Look up the action in the receiving widget's scope. Leave unbound input to Qt."""

    def __init__(self, widget, lookup):
        super().__init__(widget)
        self.lookup = lookup
        self.mouse_output = sys.platform == "win32"
        self.context_claimed = False
        self.tablet_button = None
        self.tablet_time = 0
        widget.installEventFilter(self)

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind == QEvent.ContextMenu and event.reason() == QContextMenuEvent.Mouse and self.context_claimed:
            self.context_claimed = False
            event.accept()
            return True
        if kind not in TABLET and kind not in MOUSE:
            return False
        button = event.button()
        name = BUTTON_NAMES.get(button)
        pressed = kind not in (QEvent.TabletRelease, QEvent.MouseButtonRelease)
        if pressed:
            self.context_claimed = False
        if kind in MOUSE:
            from_pen = event.pointingDevice().type() in (
                QInputDevice.DeviceType.Stylus,
                QInputDevice.DeviceType.Airbrush,
            )
            if not self.mouse_output and not from_pen:
                return False
            # Qt or Windows may promote an already handled tablet packet to a
            # mouse packet. A mouse-only OTD output has no preceding tablet packet.
            if (
                (from_pen or event.source() != Qt.MouseEventNotSynthesized)
                and self.tablet_button == button
                and 0 <= event.timestamp() - self.tablet_time <= 250
            ):
                self.context_claimed = button == Qt.RightButton
                if not pressed:
                    self.tablet_button = None
                event.accept()
                return True
        if not name:
            self.tablet_button = None
            return False
        callback = self.lookup(name)
        if callback is None:
            if kind in TABLET:
                self.tablet_button = None
            return False
        if kind in TABLET:
            self.tablet_button = button
            self.tablet_time = event.timestamp()
        self.context_claimed = button == Qt.RightButton
        if pressed:
            # Opening a modal dialog synchronously would re-enter Qt before it
            # finishes updating the state of the pressed tablet button.
            QTimer.singleShot(0, widget, callback)
        event.accept()
        return True
