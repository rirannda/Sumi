"""Classroom stencils in document coordinates; insertion produces ordinary objects."""

from math import cos, sin, pi
from .document import item, uid

CATEGORIES = {
    "数学": ["二次元座標軸", "三次元座標軸", "数直線", "ベクトル", "行列括弧", "連立方程式括弧"],
    "物理": [
        "力の矢印",
        "ばね",
        "物体",
        "電気抵抗",
        "コンデンサ",
        "コイル",
        "電源",
        "スイッチ",
        "正電荷",
        "負電荷",
    ],
    "化学": [
        "ベンゼン環（ケクレ）",
        "ベンゼン環（円）",
        "五員環",
        "六員環",
        "単結合",
        "二重結合",
        "三重結合",
        "反応矢印",
        "可逆反応矢印",
    ],
    "情報・論理回路": [
        "AND",
        "OR",
        "NOT",
        "NAND",
        "NOR",
        "XOR",
        "XNOR",
        "接続点",
        "配線",
        "タイミングチャート",
    ],
}


def stencil(name, x=0, y=0, style=None):
    objects = []

    def add(kind, *points):
        objects.append(item(kind, [list(p) for p in points], style, transform=[1, 0, 0, 1, x, y]))

    def line(*points):
        add("polyline", *points)

    def arrow(a, b):
        add("arrow", a, b)

    def arc(cx, cy, rx, ry, start, end):
        return [
            (cx + rx * cos(start + (end - start) * i / 24), cy + ry * sin(start + (end - start) * i / 24))
            for i in range(25)
        ]

    if name in ("二次元座標軸", "三次元座標軸", "数直線"):
        arrow((-60, 0), (60, 0))
        if name == "数直線":
            for n in range(-50, 51, 10):
                line((n, -4), (n, 4))
        else:
            arrow((0, 40), (0, -50))
            if name == "三次元座標軸":
                arrow((20, -18), (-36, 32))
    elif name in ("ベクトル", "力の矢印", "反応矢印"):
        arrow((-45, 0), (45, 0))
    elif name == "可逆反応矢印":
        arrow((-45, -5), (45, -5))
        arrow((45, 5), (-45, 5))
    elif name == "行列括弧":
        for side in (-1, 1):
            line((30 * side, -28), (40 * side, -28), (40 * side, 28), (30 * side, 28))
    elif name == "連立方程式括弧":
        line(
            (0, -32),
            (-6, -29),
            (-8, -22),
            (-8, -8),
            (-11, -3),
            (-15, 0),
            (-11, 3),
            (-8, 8),
            (-8, 22),
            (-6, 29),
            (0, 32),
        )
    elif name in ("ばね", "電気抵抗"):
        h = 12 if name == "ばね" else 7
        line((-50, 0), (-32, 0), *[(i * 5 - 30, h * (-1) ** i) for i in range(13)], (32, 0), (50, 0))
    elif name == "物体":
        add("rectangle", (-32, -18), (32, 18))
    elif name in ("コンデンサ", "電源"):
        line((-40, 0), (-5, 0))
        line((-5, -18), (-5, 18))
        h = 18 if name == "コンデンサ" else 10
        line((5, -h), (5, h))
        line((5, 0), (40, 0))
    elif name == "コイル":
        line((-50, 0), (-32, 0))
        for i in range(4):
            line(*arc(-24 + i * 16, 0, 8, 14, pi, 2 * pi))
        line((32, 0), (50, 0))
    elif name == "スイッチ":
        line((-40, 0), (-14, 0), (12, -12))
        line((14, 0), (40, 0))
    elif name in ("正電荷", "負電荷", "接続点"):
        r = 4 if name == "接続点" else 15
        add("circle", (-r, -r), (r, r))
        if r > 4:
            line((-7, 0), (7, 0))
            if name == "正電荷":
                line((0, -7), (0, 7))
    elif "環" in name:
        n = 5 if name == "五員環" else 6
        vertices = [(34 * cos(i * 2 * pi / n), 34 * sin(i * 2 * pi / n)) for i in range(n)]
        line(*vertices, vertices[0])
        if "円" in name:
            add("circle", (-20, -20), (20, 20))
        if "ケクレ" in name:
            for i in (0, 2, 4):
                line(*[(a * 0.76, b * 0.76) for a, b in vertices[i : i + 2]])
    elif "結合" in name:
        for h in {"単結合": [0], "二重結合": [-4, 4], "三重結合": [-7, 0, 7]}[name]:
            line((-28, h), (28, h))
    elif name == "配線":
        line((-45, 15), (-10, 15), (-10, -15), (45, -15))
    elif name == "タイミングチャート":
        for h in (-20, 0, 20):
            line((-55, h), (55, h))
        for v in range(-50, 51, 20):
            line((v, -28), (v, 28))
    else:
        invert = name in ("NOT", "NAND", "NOR", "XNOR")
        if name == "NOT":
            line((-22, -20), (-22, 20), (24, 0), (-22, -20))
            line((-44, 0), (-22, 0))
        else:
            for h in (-10, 10):
                line((-44, h), (-18, h))
            if name in ("AND", "NAND"):
                line((-19, -20), (4, -20), *arc(4, 0, 20, 20, -pi / 2, pi / 2), (-19, 20), (-19, -20))
            else:
                line(
                    (-24, -20),
                    (-8, -19),
                    (8, -14),
                    (24, 0),
                    (8, 14),
                    (-8, 19),
                    (-24, 20),
                    *arc(-24, 0, 9, 20, pi / 2, -pi / 2),
                )
                if name in ("XOR", "XNOR"):
                    line(*arc(-31, 0, 9, 20, pi / 2, -pi / 2))
        if invert:
            add("circle", (24, -4), (32, 4))
        line((32 if invert else 24, 0), (46, 0))
    if len(objects) > 1:
        group = uid()
        for obj in objects:
            obj["groups"] = [group]
    return objects
