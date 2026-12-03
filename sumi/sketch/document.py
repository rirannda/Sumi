"""Portable sketch schema. Objects are replaced, never mutated by history commands."""

from copy import deepcopy
from math import isfinite
import re
from uuid import uuid4

IDENTITY = [1, 0, 0, 1, 0, 0]
BACKGROUNDS = ("無地", "方眼", "ドット方眼", "横罫線")
SHAPES = ("line", "arrow", "polyline", "rectangle", "circle", "ellipse", "triangle", "hexagon")
KINDS = (*SHAPES, "stroke", "text")
DEFAULT_STYLE = dict(color="#25382e", width=3.0, opacity=1.0, pressure=True, smoothing=0.35)
DEFAULT_CANVAS = dict(width=1000, height=650, background="方眼", spacing=24, guides=True)
DEFAULT_TEXT = dict(font="Libertinus Serif", size=18.0, align="left", box_width=0.0)


def uid():
    return uuid4().hex


def new_document(canvas=None):
    return dict(schema_version=1, id="sketch-" + uid(), canvas=DEFAULT_CANVAS | (canvas or {}), objects=[])


def item(kind, points=(), style=None, **extra):
    return (
        dict(
            id=uid(),
            kind=kind,
            points=list(points),
            transform=IDENTITY.copy(),
            groups=[],
            style=DEFAULT_STYLE | (style or {}),
        )
        | extra
    )


def number(value, low=-1e8, high=1e8):
    return type(value) in (float, int) and isfinite(value) and low <= value <= high


def require(condition):
    if not condition:
        raise ValueError("手書きデータの形式または値が正しくありません。")


def validate(doc):
    require(isinstance(doc, dict) and type(doc.get("schema_version")) is int and doc["schema_version"] == 1)
    try:
        require(re.fullmatch(r"sketch-[0-9a-f]{32}", doc["id"]))
        c = doc["canvas"]
        require(all(number(c[k], 1, 100000) for k in ("width", "height", "spacing")))
        require(c["background"] in BACKGROUNDS and type(c["guides"]) is bool)
        require(isinstance(doc["objects"], list))
        seen = set()
        for o in doc["objects"]:
            require(re.fullmatch("[0-9a-f]{32}", o["id"]) and o["id"] not in seen and o["kind"] in KINDS)
            seen.add(o["id"])
            m = o["transform"]
            require(len(m) == 6 and all(number(v) for v in m) and abs(m[0] * m[3] - m[1] * m[2]) > 1e-12)
            require(
                isinstance(o["groups"], list) and all(re.fullmatch("[0-9a-f]{32}", g) for g in o["groups"])
            )
            s = o["style"]
            require(re.fullmatch("#[0-9a-fA-F]{6}", s["color"]) and number(s["width"], 0.1, 500))
            require(
                number(s["opacity"], 0, 1) and number(s["smoothing"], 0, 1) and type(s["pressure"]) is bool
            )
            pts = o["points"]
            require(isinstance(pts, list))
            if o["kind"] == "text":
                require(isinstance(o["source"], str) and isinstance(o["font"], str))
                require(number(o["size"], 1, 1000) and number(o["box_width"], 0, 100000))
                require(o["align"] in ("left", "center", "right"))
            elif o["kind"] == "stroke":
                require(
                    pts
                    and all(
                        len(p) == 4
                        and number(p[0])
                        and number(p[1])
                        and number(p[2], 0, 1)
                        and number(p[3], 0, 1e15)
                        for p in pts
                    )
                )
            else:
                require(len(pts) >= 2 and all(len(p) == 2 and all(number(v) for v in p) for p in pts))
    except (KeyError, TypeError, IndexError, OverflowError) as exc:
        raise ValueError("手書きデータを読み込めません。") from exc
    return doc


def duplicates(objects):
    groups = {}
    result = deepcopy(objects)
    for o in result:
        o["id"] = uid()
        o["groups"] = [groups.setdefault(g, uid()) for g in o["groups"]]
    return result
