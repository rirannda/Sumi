from math import ceil, floor, hypot, sqrt
import json

from PySide6.QtCore import QPointF, QRectF, Qt, QEvent, Signal, QMimeData
from PySide6.QtGui import (
    QInputDevice,
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QTransform,
    QUndoCommand,
    QUndoStack,
)
from PySide6.QtWidgets import QApplication, QWidget
from .document import SHAPES, duplicates, item, uid, validate
from .geometry import append_ink, line_path, matrix, outline, snap, transformed
from .templates import stencil


class Edit(QUndoCommand):
    def __init__(self, canvas, before, after, title):
        super().__init__(title)
        self.canvas, self.before, self.after = canvas, before, after

    def undo(self):
        self.canvas.install(self.before)

    def redo(self):
        self.canvas.install(self.after)


def split_stroke(o, center, radius):
    """Clip each segment against the eraser disc; interpolate boundary samples."""
    pts = o["points"]
    transform = matrix(o)
    world = [transform.map(QPointF(*p[:2])) - center for p in pts]
    if len(pts) == 1:
        return [] if hypot(world[0].x(), world[0].y()) <= radius else [o]
    pieces, run, cut = [], [], False
    for a, b, p, q in zip(pts, pts[1:], world, world[1:]):
        dx, dy = q.x() - p.x(), q.y() - p.y()
        length = dx * dx + dy * dy
        dot = p.x() * dx + p.y() * dy
        c = p.x() ** 2 + p.y() ** 2 - radius**2
        disc = dot * dot - length * c
        ts = [0, 1]
        if disc > 0 and length:
            ts[1:1] = [t for t in ((-dot - sqrt(disc)) / length, (-dot + sqrt(disc)) / length) if 0 < t < 1]
        for lo, hi in zip(ts, ts[1:]):
            mid = (lo + hi) / 2
            if (p.x() + dx * mid) ** 2 + (p.y() + dy * mid) ** 2 < radius**2:
                cut = True
                if run:
                    pieces.append(run)
                    run = []
            else:
                if not run:
                    run.append([u + (v - u) * lo for u, v in zip(a, b)])
                run.append([u + (v - u) * hi for u, v in zip(a, b)])
    if run:
        pieces.append(run)
    if not cut:
        return [o]
    return [dict(o, points=part, id=o["id"] if i == 0 else uid()) for i, part in enumerate(pieces)]


class Canvas(QWidget):
    changed = Signal()
    selectionChanged = Signal()
    editText = Signal(object, object)
    gestureStarted = Signal()
    gestureEnded = Signal()
    beforePress = Signal()

    def __init__(self, doc, labels, prefs, parent=None):
        super().__init__(parent)
        self.doc, self.labels, self.prefs = doc, labels, prefs
        self.history = QUndoStack(self)
        self.tool = "pen"
        self.selected = set()
        self.scale = 1.0
        self.pan = QPointF(12, 12)
        self.gesture = None
        self.tablet_device = None
        self.mouse_button = Qt.NoButton
        self.poly = []
        self.overlay = None
        self.transient = None
        self.drag = QPointF()
        self.template = "二次元座標軸"
        self.cache = {}
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(250, 180)
        self.setAccessibleName("手書き描画領域")

    def install(self, doc):
        self.doc = doc
        self.selected.intersection_update(o["id"] for o in self.objects)
        self.cache = {
            o["id"]: self.cache[o["id"]]
            for o in self.objects
            if o["id"] in self.cache and self.cache[o["id"]][0] is o
        }
        self.changed.emit()
        self.selectionChanged.emit()
        self.update()

    @property
    def objects(self):
        return self.doc["objects"]

    def commit(self, title, **changes):
        after = self.doc | changes
        if after != self.doc:
            self.history.push(Edit(self, self.doc, after, title))

    def insert(self, objects, title):
        self.selected = {o["id"] for o in objects}
        self.commit(title, objects=self.objects + objects)

    def path(self, o):
        if o["kind"] == "text":
            p = QPainterPath()
            p.addRect(self.labels.bounds(o))
            return p
        cached = self.cache.get(o["id"])
        if cached is None or cached[0] is not o:
            cached = (o, outline(o))
            self.cache[o["id"]] = cached
        return cached[1]

    def world_path(self, o):
        return matrix(o).map(self.path(o))

    def bounds(self, objects):
        r = QRectF()
        for o in objects:
            r = r.united(self.world_path(o).boundingRect())
        return r

    def view_transform(self):
        return QTransform(self.scale, 0, 0, self.scale, self.pan.x(), self.pan.y())

    def zoom(self, factor, anchor=None):
        anchor = anchor if anchor is not None else QPointF(self.rect().center())
        point = (anchor - self.pan) / self.scale
        self.scale = max(0.03, min(20.0, self.scale * factor))
        self.pan = anchor - point * self.scale
        self.update()

    def fit(self, content=False):
        c = self.doc["canvas"]
        r = self.bounds(self.objects) if content and self.objects else QRectF(0, 0, c["width"], c["height"])
        self.scale = max(
            0.005,
            min(12.0, (self.width() - 24) / max(1, r.width()), (self.height() - 24) / max(1, r.height())),
        )
        self.pan = QPointF(self.rect().center()) - r.center() * self.scale
        self.update()

    def wheelEvent(self, e):
        self.zoom(1.2 ** (e.angleDelta().y() / 120), e.position())
        e.accept()

    def choose(self, tool):
        self.cancel_gesture()
        self.tool = tool
        self.setCursor(
            Qt.OpenHandCursor if tool == "pan" else Qt.ArrowCursor if tool == "select" else Qt.CrossCursor
        )

    def cancel_gesture(self):
        self.end_tablet_contact()
        self.gesture = self.transient = None
        self.poly = []
        self.drag = QPointF()
        self.update()
        self.gestureEnded.emit()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(event.rect(), QColor("#29352e"))
        p.setTransform(self.view_transform())
        c = self.doc["canvas"]
        sheet = QRectF(0, 0, c["width"], c["height"])
        p.fillRect(sheet, QColor("#fffef9"))
        visible = self.view_transform().inverted()[0].mapRect(QRectF(event.rect()))
        r = sheet.intersected(visible)
        step = c["spacing"]
        if c["guides"] and step * self.scale >= 4 and c["background"] != "無地":
            xs = range(ceil(r.left() / step), floor(r.right() / step) + 1)
            ys = range(ceil(r.top() / step), floor(r.bottom() / step) + 1)
            p.setPen(QPen(QColor("#d5ded5"), 0))
            if c["background"] == "ドット方眼":
                for x in xs:
                    for y in ys:
                        p.drawPoint(QPointF(x * step, y * step))
            else:
                if c["background"] == "方眼":
                    for x in xs:
                        p.drawLine(QPointF(x * step, r.top()), QPointF(x * step, r.bottom()))
                for y in ys:
                    p.drawLine(QPointF(r.left(), y * step), QPointF(r.right(), y * step))
        visible_objects = self.working if self.gesture == "erase" else self.objects
        if self.overlay:
            visible_objects = [self.overlay if o["id"] == self.overlay["id"] else o for o in visible_objects]
            if not any(o is self.overlay for o in visible_objects):
                visible_objects.append(self.overlay)
        for o in visible_objects:
            if self.gesture == "ink" and not matrix(o).mapRect(self.path(o).boundingRect()).intersects(
                visible
            ):
                continue
            p.save()
            if self.gesture == "move" and o["id"] in self.selected:
                p.translate(self.drag)
            p.setTransform(matrix(o), True)
            p.setOpacity(o["style"]["opacity"])
            if o["kind"] == "text":
                cached = self.labels.ready.get(o["id"])
                if cached:
                    cached[2].render(p, self.labels.bounds(o))
                else:
                    p.setPen(QColor("#47594b"))
                    p.drawText(self.labels.bounds(o), Qt.AlignLeft, o["source"][:30] or "テキスト")
            else:
                p.fillPath(self.path(o), QColor(o["style"]["color"]))
            if self.tool in ("select", "lasso") and o["id"] in self.selected:
                p.setOpacity(1)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor("#378366"), 0, Qt.DashLine))
                p.drawRect(self.path(o).boundingRect().adjusted(-2, -2, 2, 2))
            p.restore()
        if self.transient is not None:
            p.setOpacity(self.prefs["opacity"])
            p.fillPath(self.transient, QColor(self.prefs["color"]))
        if self.gesture in ("rectselect", "lasso"):
            p.setPen(QPen(QColor("#398261"), 0, Qt.DashLine))
            p.setBrush(QColor(70, 150, 110, 32))
            p.drawPath(self.region())
        p.end()

    def region(self):
        if self.gesture == "lasso":
            return line_path(self.trail, True)
        p = QPainterPath()
        p.addRect(QRectF(self.start, self.last).normalized())
        return p

    def related(self, o):
        if not o["groups"]:
            return {o["id"]}
        return {v["id"] for v in self.objects if v["groups"] and v["groups"][-1] == o["groups"][-1]}

    def hit(self, point, radius):
        for o in reversed(self.objects):
            if self.world_path(o).intersects(
                QRectF(point.x() - radius, point.y() - radius, radius * 2, radius * 2)
            ):
                return o

    def style(self):
        return {k: self.prefs[k] for k in ("width", "color", "opacity", "smoothing", "pressure")}

    def snapped(self, pos, anchor=None, square=False):
        return snap(
            *pos.toTuple(),
            anchor,
            self.doc["canvas"]["spacing"] if self.prefs["grid_snap"] else 0,
            self.prefs["angle"] if self.prefs["angle_snap"] else 0,
            square,
        )

    def press(self, viewpos, pressure, timestamp, button, modifiers):
        self.beforePress.emit()
        self.setFocus()
        pos = (viewpos - self.pan) / self.scale
        self.start = self.last = pos
        tool = self.tool
        if button == Qt.MiddleButton or tool == "pan":
            self.gesture, self.pan_start, self.view_start = "pan", self.pan, viewpos
        elif button != Qt.LeftButton:
            self.cancel_gesture()
        elif tool == "text":
            self.editText.emit(None, pos)
        elif tool == "template":
            self.insert(stencil(self.template, *self.snapped(pos), self.style()), self.template)
        elif tool == "pen":
            self.gesture = "ink"
            self.samples = []
            self.previous = None
            self.transient = QPainterPath()
            self.ink(pos, pressure, timestamp)
        elif tool == "eraser":
            self.gesture = "erase"
            self.working = list(self.objects)
            self.erase(pos)
        elif tool in ("select", "lasso"):
            hit = self.hit(pos, 4 / self.scale)
            self.initial_selection = self.selected.copy() if modifiers & Qt.ShiftModifier else set()
            if hit and tool == "select":
                ids = self.related(hit)
                if modifiers & Qt.ShiftModifier:
                    self.selected ^= ids
                elif not ids <= self.selected:
                    self.selected = ids
                self.gesture = "move"
            else:
                self.gesture = "lasso" if tool == "lasso" else "rectselect"
                self.trail = [pos.toTuple()]
                self.selected = self.initial_selection.copy()
            self.selectionChanged.emit()
        elif tool == "polyline":
            self.poly.append(self.snapped(pos, self.poly[-1] if self.poly else None))
        elif tool in SHAPES:
            self.gesture = "shape"
            self.origin = self.snapped(pos)
        if self.gesture:
            self.gestureStarted.emit()
        self.update()

    def ink(self, pos, pressure, timestamp):
        sample = [*pos.toTuple(), pressure, timestamp]
        self.samples.append(sample)
        self.previous = append_ink(self.transient, self.style(), sample, self.previous)

    def shape(self, pos, modifiers):
        square = self.tool == "circle" or (
            self.tool == "rectangle" and (self.prefs["square"] or modifiers & Qt.ShiftModifier)
        )
        return item(self.tool, [self.origin, self.snapped(pos, self.origin, square)], self.style())

    def move(self, viewpos, pressure, timestamp, modifiers):
        pos = (viewpos - self.pan) / self.scale
        g = self.gesture
        if g == "pan":
            self.pan = self.pan_start + viewpos - self.view_start
        elif g == "ink":
            previous = QPointF(*self.previous[:2])
            self.ink(pos, pressure, timestamp)
            radius = self.prefs["width"] / 2 + 2 / self.scale
            dirty = (
                QRectF(previous, QPointF(*self.previous[:2]))
                .normalized()
                .adjusted(-radius, -radius, radius, radius)
            )
            self.last = pos
            self.update(self.view_transform().mapRect(dirty).toAlignedRect())
            return
        elif g == "shape":
            self.transient = outline(self.shape(pos, modifiers))
        elif g == "move":
            self.drag = pos - self.start
        elif g == "lasso":
            self.trail.append(pos.toTuple())
        elif g == "erase":
            radius = self.prefs["eraser_size"] / 2
            delta = pos - self.last
            steps = max(1, ceil(hypot(delta.x(), delta.y()) / max(1, radius)))
            for i in range(1, steps + 1):
                self.erase(self.last + delta * (i / steps))
        elif self.poly:
            self.transient = outline(
                item("polyline", self.poly + [self.snapped(pos, self.poly[-1])], self.style())
            )
        elif g != "rectselect":
            return
        self.last = pos
        self.update()

    def erase(self, point):
        mode, radius = self.prefs["erase_mode"], self.prefs["eraser_size"] / 2
        area = QPainterPath()
        area.addEllipse(point, radius, radius)
        keep, removed = [], set()
        for o in self.working:
            if mode != "オブジェクト" and o["kind"] != "stroke":
                keep.append(o)
            elif not self.world_path(o).intersects(area):
                keep.append(o)
            elif mode == "部分":
                keep.extend(split_stroke(o, point, radius + o["style"]["width"] / 2))
            elif mode == "オブジェクト":
                removed.update(self.related(o))
        self.working = [o for o in keep if o["id"] not in removed]

    def release(self, viewpos, pressure, timestamp, modifiers):
        pos = (viewpos - self.pan) / self.scale
        g = self.gesture
        if g == "ink":
            if pos != self.last:
                self.ink(pos, pressure, timestamp)
            self.insert([item("stroke", self.samples, self.style())], "ペン")
        elif g == "shape" and pos != self.start:
            self.insert([self.shape(pos, modifiers)], "図形")
        elif g == "move" and pos != self.start:
            self.transform(QTransform.fromTranslate(*(pos - self.start).toTuple()), "移動")
        elif g in ("rectselect", "lasso"):
            self.last = pos
            area = self.region()
            for o in self.objects:
                if area.intersects(self.world_path(o)):
                    self.selected.update(self.related(o))
            self.selectionChanged.emit()
        elif g == "erase":
            self.move(viewpos, pressure, timestamp, modifiers)
            self.commit("消去", objects=self.working)
        self.gesture = self.transient = None
        self.drag = QPointF()
        self.update()
        self.gestureEnded.emit()

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton and not self.gesture and self.poly:
            self.cancel_gesture()
        if (
            self.tablet_device is None
            and self.mouse_button == Qt.NoButton
            and e.button() in (Qt.LeftButton, Qt.MiddleButton)
        ):
            self.mouse_button = e.button()
            self.press(e.position(), 1, e.timestamp(), e.button(), e.modifiers())

    def mouseMoveEvent(self, e):
        if self.tablet_device is None:
            self.move(e.position(), 1, e.timestamp(), e.modifiers())

    def mouseReleaseEvent(self, e):
        if e.button() == self.mouse_button:
            self.mouse_button = Qt.NoButton
            self.release(e.position(), 1, e.timestamp(), e.modifiers())

    def finish_poly(self):
        if len(self.poly) >= 2:
            self.insert([item("polyline", self.poly.copy(), self.style())], "折れ線")
        self.cancel_gesture()

    def mouseDoubleClickEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if self.tool == "polyline":
            self.finish_poly()
        else:
            pos = (e.position() - self.pan) / self.scale
            o = self.hit(pos, 4 / self.scale)
            if o and o["kind"] == "text":
                self.editText.emit(o, pos)

    def end_tablet_contact(self):
        if self.tablet_device is not None:
            QApplication.instance().removeEventFilter(self)
            self.tablet_device = None

    def eventFilter(self, watched, event):
        # Some Wayland compositors deliver tip-up and proximity-out in the same
        # frame. Qt can then deliver only the application-wide proximity event.
        if (
            event.type() == QEvent.TabletLeaveProximity
            and self.tablet_device is not None
            and event.pointingDevice() == self.tablet_device
        ):
            self.end_tablet_contact()
            if self.gesture:
                self.release(self.view_transform().map(self.last), 0, event.timestamp(), event.modifiers())
        return super().eventFilter(watched, event)

    def tabletEvent(self, e):
        typ = e.type()
        pressure = e.pressure() if e.pointingDevice().hasCapability(QInputDevice.Capability.Pressure) else 1.0
        if typ == QEvent.TabletPress and e.button() == Qt.LeftButton and e.buttons() & Qt.LeftButton:
            self.press(e.position(), pressure, e.timestamp(), Qt.LeftButton, e.modifiers())
            if self.gesture:
                self.tablet_device = e.pointingDevice()
                QApplication.instance().installEventFilter(self)
        elif typ == QEvent.TabletMove and self.gesture and self.tablet_device == e.pointingDevice():
            self.move(e.position(), pressure, e.timestamp(), e.modifiers())
        elif (
            typ == QEvent.TabletRelease
            and e.button() == Qt.LeftButton
            and self.tablet_device == e.pointingDevice()
        ):
            self.end_tablet_contact()
            self.release(e.position(), pressure, e.timestamp(), e.modifiers())
        e.accept()

    def chosen(self):
        return [o for o in self.objects if o["id"] in self.selected]

    def change_selected(self, fn, title):
        self.commit(title, objects=[fn(o) if o["id"] in self.selected else o for o in self.objects])

    def transform(self, op, title):
        self.change_selected(lambda o: transformed(o, op), title)

    def rotate_scale(self, angle, sx, sy):
        center = self.bounds(self.chosen()).center()
        op = (
            QTransform()
            .translate(center.x(), center.y())
            .rotate(angle)
            .scale(sx, sy)
            .translate(-center.x(), -center.y())
        )
        self.transform(op, "変形")

    def arrange(self, front):
        other = [o for o in self.objects if o["id"] not in self.selected]
        self.commit("描画順", objects=other + self.chosen() if front else self.chosen() + other)

    def group(self, combine):
        group = uid()
        self.change_selected(
            lambda o: dict(o, groups=o["groups"] + [group] if combine else o["groups"][:-1]), "グループ"
        )

    def delete(self):
        self.commit("削除", objects=[o for o in self.objects if o["id"] not in self.selected])

    def clone(self, objects):
        if objects:
            self.insert(
                [transformed(o, QTransform.fromTranslate(12, 12)) for o in duplicates(objects)], "複製"
            )

    def copy(self):
        if self.selected:
            mime = QMimeData()
            mime.setData("application/x-sumi-sketch", json.dumps(self.chosen()).encode())
            QApplication.clipboard().setMimeData(mime)

    def paste(self):
        data = QApplication.clipboard().mimeData()
        if data and data.hasFormat("application/x-sumi-sketch"):
            try:
                objects = json.loads(bytes(data.data("application/x-sumi-sketch")))
                validate(dict(self.doc, objects=objects))
                self.clone(objects)
            except (ValueError, TypeError):
                return
