"""Validated user defaults and partial project overrides for the drawing tools."""

import json
import re

from PySide6.QtGui import QKeySequence

from .pen_buttons import BUTTON_NAMES
from .document import BACKGROUNDS, DEFAULT_CANVAS, DEFAULT_STYLE, DEFAULT_TEXT, number

TOOLS = {
    "select": "選択",
    "lasso": "投げ縄",
    "pen": "ペン",
    "text": "テキスト",
    "eraser": "消しゴム",
    "line": "直線",
    "arrow": "矢印",
    "polyline": "折れ線",
    "rectangle": "矩形",
    "circle": "円",
    "ellipse": "楕円",
    "triangle": "三角形",
    "hexagon": "正六角形",
    "template": "テンプレート",
    "pan": "パン",
}
ACTIONS = {
    "open": "手書き図を開く",
    "commit": "確定・挿入",
    "cancel": "キャンセル",
    "mapping": "入力領域の切替",
    **TOOLS,
    "undo": "元に戻す",
    "redo": "やり直す",
    "copy": "コピー",
    "paste": "貼り付け",
    "duplicate": "複製",
    "delete": "削除",
    "zoom_in": "拡大",
    "zoom_out": "縮小",
    "zoom_reset": "倍率リセット",
    "fit": "図全体を表示",
    "text_commit": "テキスト確定",
    "text_cancel": "テキスト取消",
}
KEYS = dict.fromkeys(ACTIONS, "") | dict(
    open="Alt+D",
    commit="Ctrl+Return",
    cancel="Esc",
    mapping="F6",
    select="V",
    lasso="L",
    pen="P",
    eraser="E",
    text="T",
    line="I",
    arrow="A",
    rectangle="R",
    pan="H",
    undo="Ctrl+Z",
    redo="Ctrl+Shift+Z",
    copy="Ctrl+C",
    paste="Ctrl+V",
    duplicate="Ctrl+D",
    delete="Delete",
    zoom_in="+",
    zoom_out="-",
    zoom_reset="0",
    fit="F",
    text_commit="Ctrl+Return",
    text_cancel="Esc",
)
DEFAULTS = (
    DEFAULT_STYLE
    | DEFAULT_TEXT
    | dict(
        canvas_width=DEFAULT_CANVAS["width"],
        canvas_height=DEFAULT_CANVAS["height"],
        background=DEFAULT_CANVAS["background"],
        guides=True,
        spacing=24,
        grid_snap=False,
        angle_snap=False,
        angle=15,
        square=False,
        erase_mode="部分",
        eraser_size=20,
        aspect=1.6,
        autosave_seconds=5,
        note_mode=False,
        details=True,
        shortcuts=KEYS,
        pen_buttons=dict.fromkeys(ACTIONS, ""),
        presets=[["#25382e", 3], ["#ad453a", 3], ["#295886", 2]],
    )
)
RANGES = {
    "width": (0.1, 500),
    "opacity": (0, 1),
    "smoothing": (0, 1),
    "size": (1, 1000),
    "box_width": (0, 100000),
    "canvas_width": (1, 100000),
    "canvas_height": (1, 100000),
    "spacing": (1, 10000),
    "angle": (1, 90),
    "eraser_size": (1, 500),
    "aspect": (0.2, 5),
    "autosave_seconds": (1, 300),
}
OPTIONS = {
    "background": BACKGROUNDS,
    "align": ("left", "center", "right"),
    "erase_mode": ("部分", "ストローク", "オブジェクト"),
}


def valid_color(v):
    return isinstance(v, str) and re.fullmatch("#[a-fA-F0-9]{6}", v)


def validate_preferences(values):
    valid, errors = {}, []
    if not isinstance(values, dict):
        return {}, ["sketch"]
    for k, v in values.items():
        if k == "pen_buttons" and isinstance(v, dict):
            buttons = {}
            for action, name in v.items():
                if action in ACTIONS and (name == "" or name in BUTTON_NAMES.values()):
                    buttons[action] = name
                else:
                    errors.append("sketch.pen_buttons." + action)
            valid[k] = buttons
            continue
        if k == "shortcuts" and isinstance(v, dict):
            keys = {}
            for action, seq in v.items():
                if action in KEYS and isinstance(seq, str) and (not seq or QKeySequence(seq).toString()):
                    keys[action] = QKeySequence(seq).toString()
                else:
                    errors.append("sketch.shortcuts." + action)
            valid[k] = keys
            continue
        if k in RANGES:
            ok = number(v, *RANGES[k]) and (type(DEFAULTS[k]) is not int or type(v) is int)
        elif k in OPTIONS:
            ok = v in OPTIONS[k]
        elif k == "color":
            ok = valid_color(v)
        elif k == "presets":
            ok = (
                isinstance(v, list)
                and len(v) <= 64
                and all(
                    isinstance(p, list) and len(p) == 2 and valid_color(p[0]) and number(p[1], 0.1, 500)
                    for p in v
                )
            )
        elif k == "font":
            ok = isinstance(v, str) and bool(v.strip())
        else:
            ok = k in DEFAULTS and type(DEFAULTS[k]) is bool and type(v) is bool
        if ok:
            valid[k] = v
        else:
            errors.append("sketch." + k)
    return valid, errors


class Preferences:
    def __init__(self, settings, overrides):
        self.settings, self.overrides = settings, overrides
        try:
            self.stored, _ = validate_preferences(json.loads(settings.value("sketch/preferences", "{}")))
        except (TypeError, ValueError):
            self.stored = {}
        self.values = DEFAULTS | self.stored | overrides
        for key in ("shortcuts", "pen_buttons"):
            self.values[key] = DEFAULTS[key] | self.stored.get(key, {}) | overrides.get(key, {})

    def set(self, key, value):
        if key in ("shortcuts", "pen_buttons"):
            locked = self.overrides.get(key, {})
            self.stored[key] = self.stored.get(key, {}) | {k: v for k, v in value.items() if k not in locked}
            self.values[key] = DEFAULTS[key] | self.stored[key] | locked
        else:
            self.values[key] = value
            if key not in self.overrides:
                self.stored[key] = value
        self.settings.setValue("sketch/preferences", json.dumps(self.stored, ensure_ascii=False))
