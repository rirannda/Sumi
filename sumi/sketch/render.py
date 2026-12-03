"""Independent Typst labels and vector export, sharing the canvas geometry."""

from collections import OrderedDict
import json
import re
import xml.etree.ElementTree as ET
from PySide6.QtCore import QObject, QRectF, Signal
from PySide6.QtSvg import QSvgRenderer
from .geometry import matrix, outline
from ..jobs import RenderQueue

SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG)
ET.register_namespace("xlink", XLINK)


def label_source(o):
    width = f"{o['box_width']}pt" if o["box_width"] else "auto"
    font = json.dumps(o["font"], ensure_ascii=False)
    return (
        f"#set page(width:{width}, height:auto, margin:0pt, fill:none)\n"
        f'#set text(font:{font}, size:{o["size"]}pt, fill:rgb("{o["style"]["color"]}"))\n'
        f"#set align({o['align']})\n" + o["source"]
    )


class Labels(QObject):
    changed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.worker = RenderQueue(self)
        self.worker.done.connect(self.finished)
        self.wanted = {}
        self.pending = OrderedDict()
        self.active = None
        self.ready = {}
        self.errors = {}
        self.cache = OrderedDict()

    def update(self, objects):
        wanted = {o["id"]: label_source(o) for o in objects if o["kind"] == "text"}
        self.ready = {i: v for i, v in self.ready.items() if i in wanted}
        self.errors = {
            i: v for i, v in self.errors.items() if self.wanted.get(i) == wanted.get(i) and i in wanted
        }
        self.wanted = wanted
        self.pending.clear()
        for i, key in wanted.items():
            if key in self.cache:
                self.ready[i] = self.cache[key]
            elif i not in self.errors and (i, key) != self.active and self.ready.get(i, (None,))[0] != key:
                self.pending[i] = key
        self.dispatch()

    def dispatch(self):
        if self.active is None and self.pending:
            self.active = self.pending.popitem(last=False)
            self.worker.submit("sketch-label", None, self.active[1])

    def finished(self, seq, data, error, unused):
        i, key = self.active
        self.active = None
        if self.wanted.get(i) == key:
            if not error:
                renderer = QSvgRenderer(data)
                if renderer.isValid() and not renderer.viewBoxF().isEmpty():
                    self.ready[i] = self.cache[key] = (key, data, renderer)
                    if len(self.cache) > 96:
                        self.cache.popitem(last=False)
                else:
                    error = "テキストの寸法を取得できません。"
            if error:
                self.errors[i] = error
        self.dispatch()
        self.changed.emit()

    def bounds(self, o):
        entry = self.ready.get(o["id"])
        return QRectF(0, 0, *(entry[2].viewBoxF().size().toTuple() if entry else (100, 24)))


def path_data(path):
    result = []
    i = 0
    while i < path.elementCount():
        e = path.elementAt(i)
        if e.isCurveTo():
            a, b = path.elementAt(i + 1), path.elementAt(i + 2)
            result.append(f"C{e.x:.8g} {e.y:.8g} {a.x:.8g} {a.y:.8g} {b.x:.8g} {b.y:.8g}")
            i += 3
        else:
            result.append(f"{'M' if e.isMoveTo() else 'L'}{e.x:.8g} {e.y:.8g}")
            i += 1
    return " ".join(result)


def embed(group, data, prefix):
    tree = ET.fromstring(data)
    ids = {e.attrib["id"]: prefix + e.attrib["id"] for e in tree.iter() if "id" in e.attrib}
    for e in tree.iter():
        if "id" in e.attrib:
            e.set("id", ids[e.attrib["id"]])
        for k, v in list(e.attrib.items()):
            if k in ("href", f"{{{XLINK}}}href"):
                if v.startswith("#") and v[1:] in ids:
                    e.set(k, "#" + ids[v[1:]])
                elif not v.startswith("data:"):
                    raise ValueError("外部参照を含むSVGは挿入できません。")
            elif "url(" in v:
                e.set(k, re.sub(r"url\(#([^)]+)\)", lambda m: f"url(#{ids[m[1]]})", v))
    x, y, _, _ = map(float, tree.attrib["viewBox"].split())
    content = ET.SubElement(group, "g", transform=f"translate({-x} {-y})")
    content.extend(tree)


def export_svg(doc, labels):
    root = ET.Element("svg", xmlns=SVG)
    bounds = QRectF()
    for o in doc["objects"]:
        style = o["style"]
        group = ET.SubElement(
            root,
            "g",
            opacity=str(style["opacity"]),
            transform="matrix(" + " ".join(map(str, o["transform"])) + ")",
        )
        if o["kind"] == "text":
            entry = labels.ready.get(o["id"])
            if not entry or entry[0] != label_source(o) or o["id"] in labels.errors:
                raise ValueError("テキストの組版を完了してから挿入してください。")
            embed(group, entry[1], "t" + o["id"] + "-")
            rect = matrix(o).mapRect(labels.bounds(o))
        else:
            shape = outline(o)
            ET.SubElement(
                group, "path", d=path_data(shape), fill=style["color"], attrib={"fill-rule": "nonzero"}
            )
            rect = matrix(o).map(shape).boundingRect()
        bounds = bounds.united(rect)
    if bounds.isEmpty():
        raise ValueError("描画内容がありません。")
    bounds.adjust(-4, -4, 4, 4)
    root.set("viewBox", " ".join(map(str, bounds.getRect())))
    root.set("width", str(bounds.width()))
    root.set("height", str(bounds.height()))
    # ElementTree adds the default namespace itself when embedding namespaced Typst SVG.
    if any(e.tag.startswith("{" + SVG + "}") for e in root.iter()):
        del root.attrib["xmlns"]
    return ET.tostring(root, encoding="utf-8")
