"""Shared filled vector outlines for painting, selection, erasing and SVG export."""

from math import atan2, cos, hypot, pi, sin
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainterPath, QPainterPathStroker, QPolygonF, QTransform


def matrix(o):
    return QTransform(*o["transform"])


def transformed(o, operation):
    m = matrix(o) * operation
    return dict(o, transform=[m.m11(), m.m12(), m.m21(), m.m22(), m.dx(), m.dy()])


def snap(x, y, origin, grid, angle, square=False):
    if grid:
        x, y = round(x / grid) * grid, round(y / grid) * grid
    if origin:
        a, b = origin
        dx, dy = x - a, y - b
        if square:
            side = max(abs(dx), abs(dy))
            x, y = a + (-side if dx < 0 else side), b + (-side if dy < 0 else side)
        elif angle:
            step = angle * pi / 180
            theta = round(atan2(dy, dx) / step) * step
            x, y = a + hypot(dx, dy) * cos(theta), b + hypot(dx, dy) * sin(theta)
    return x, y


def line_path(pts, closed=False):
    p = QPainterPath(QPointF(*pts[0]))
    for x, y in pts[1:]:
        p.lineTo(x, y)
    if closed:
        p.closeSubpath()
    return p


def stroke_segment(path, start, end, r1, r2):
    x, y = start
    a, b = end
    length = hypot(a - x, b - y)
    if length:
        nx, ny = (y - b) / length, (a - x) / length
        path.addPolygon(
            QPolygonF(
                [
                    QPointF(x - nx * r1, y - ny * r1),
                    QPointF(a - nx * r2, b - ny * r2),
                    QPointF(a + nx * r2, b + ny * r2),
                    QPointF(x + nx * r1, y + ny * r1),
                ]
            )
        )
        path.closeSubpath()
    path.addEllipse(QPointF(a, b), r2, r2)


def ink_sample(style, sample, previous=None):
    x, y, pressure, _ = sample
    if previous:
        k = style["smoothing"] * 0.65
        x, y = x * (1 - k) + previous[0] * k, y * (1 - k) + previous[1] * k
    r = style["width"] * (0.18 + 0.82 * pressure if style["pressure"] else 1) / 2
    return x, y, r


def append_ink(path, style, sample, previous):
    x, y, r = ink_sample(style, sample, previous)
    if previous:
        stroke_segment(path, previous[:2], (x, y), previous[2], r)
    else:
        path.setFillRule(Qt.WindingFill)
        path.addEllipse(QPointF(x, y), r, r)
    return x, y, r


def outline(o):
    kind, pts, style = o["kind"], o["points"], o["style"]
    if kind == "stroke":
        path, previous = QPainterPath(), None
        for sample in pts:
            previous = append_ink(path, style, sample, previous)
        return path
    a, b = QPointF(*pts[0]), QPointF(*pts[-1])
    rect = QRectF(a, b).normalized()
    cx, cy = rect.center().toTuple()
    w, h = rect.width() / 2, rect.height() / 2
    path = QPainterPath()
    if kind in ("line", "polyline", "arrow"):
        path = line_path(pts)
        if kind == "arrow":
            theta = atan2(b.y() - a.y(), b.x() - a.x())
            size = min(hypot(w, h), max(9, style["width"] * 4))
            for turn in (-0.48, 0.48):
                path.moveTo(b)
                path.lineTo(b.x() - size * cos(theta + turn), b.y() - size * sin(theta + turn))
    elif kind == "rectangle":
        path.addRect(rect)
    elif kind in ("ellipse", "circle"):
        path.addEllipse(rect)
    elif kind == "triangle":
        path = line_path([(cx, cy - h), (cx + w, cy + h), (cx - w, cy + h)], True)
    elif kind == "hexagon":
        r = min(w, h * 2 / (3**0.5))
        path = line_path([(cx + r * cos(i * pi / 3), cy + r * sin(i * pi / 3)) for i in range(6)], True)
    stroker = QPainterPathStroker()
    stroker.setWidth(style["width"])
    stroker.setCapStyle(Qt.RoundCap)
    stroker.setJoinStyle(Qt.RoundJoin)
    return stroker.createStroke(path)
