"""Read partial project preferences without modifying the user's global settings."""
import json
import re

from .style import THEMES, format_font_list

RANGES = {"size": (8, 32), "ui_size": (8, 24), "tab": (1, 8), "delay": (100, 3000), "width": (30, 200)}
CHOICES = {
    "paper": ("墨", "生成り", "白", "薄緑"),
    "zoom": ("幅に合わせる", "ページ全体", "100%"),
    "theme": tuple(THEMES),
}

SHORTCUT_LABELS = {
    "new_file": "新規ファイル",
    "open_file": "ファイルを開く",
    "open_folder": "フォルダーを開く",
    "save": "保存",
    "export_pdf": "PDF 書き出し",
    "quit": "終了",
    "undo": "元に戻す",
    "redo": "やり直す",
    "find": "検索",
    "replace": "置換",
    "format": "文書を整形",
    "preferences": "環境設定",
    "bold": "太字",
    "italic": "斜体",
    "math": "数式",
    "table": "表",
    "toggle_side": "エクスプローラー",
    "toggle_outline": "アウトライン",
    "toggle_git": "Git",
    "toggle_preview": "プレビュー",
    "toggle_reference": "資料ビューアー",
    "zen_mode": "Zen モード",
    "compile": "コンパイル",
}

DEFAULT_SHORTCUTS = {
    "new_file": "Ctrl+N",
    "open_file": "Ctrl+O",
    "open_folder": "Ctrl+Shift+O",
    "save": "Ctrl+S",
    "export_pdf": "Ctrl+Shift+E",
    "quit": "Ctrl+Q",
    "undo": "Ctrl+Z",
    "redo": "Ctrl+Y",
    "find": "Ctrl+F",
    "replace": "Ctrl+H",
    "format": "Ctrl+Shift+I",
    "preferences": "Ctrl+,",
    "bold": "Ctrl+B",
    "italic": "Ctrl+I",
    "math": "Alt+M",
    "table": "Alt+T",
    "toggle_side": "Ctrl+Shift+B",
    "toggle_outline": "",
    "toggle_git": "Ctrl+Shift+G",
    "toggle_preview": "Ctrl+Shift+P",
    "toggle_reference": "Ctrl+Shift+R",
    "zen_mode": "F11",
    "compile": "F5",
}


def validate_shortcuts(values):
    from PySide6.QtGui import QKeySequence

    if not isinstance(values, dict):
        return {}, ["shortcuts"]
    valid, errors = {}, []
    for action, seq in values.items():
        if action in DEFAULT_SHORTCUTS and isinstance(seq, str) and (not seq or QKeySequence(seq).toString()):
            valid[action] = QKeySequence(seq).toString() if seq else ""
        else:
            errors.append("shortcuts." + str(action))
    return valid, errors


def project_preferences(root, defaults):
    path = root / "sumi.json"
    if not path.exists():
        return {}, []
    try:
        values = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(values, dict):
            raise ValueError("設定は JSON オブジェクトで指定してください。")
    except (OSError, ValueError) as exc:
        return {}, [str(exc)]
    valid, invalid = {}, []
    for key, value in values.items():
        if key == "sketch":
            from .sketch.preferences import validate_preferences
            valid[key], errors = validate_preferences(value)
            invalid.extend(errors)
        elif key == "shortcuts":
            valid[key], errors = validate_shortcuts(value)
            invalid.extend(errors)
        elif key in ("font_fallbacks", "ui_font_fallbacks"):
            if isinstance(value, str):
                valid[key] = value
            elif isinstance(value, list) and all(isinstance(item, str) for item in value):
                valid[key] = format_font_list(value)
            else:
                invalid.append(key)
        elif (key not in defaults or type(value) is not type(defaults[key])
                or key in RANGES and not RANGES[key][0] <= value <= RANGES[key][1]
                or key in CHOICES and value not in CHOICES[key]):
            invalid.append(key)
        else:
            valid[key] = value
    return valid, invalid


IDENT = r"[^\W\d][\w-]*"
DEFINITION = re.compile(r"(?:\#let\s+|(?m:^\s*let\s+))(" + IDENT + ")")
IMPORT = re.compile(r'#import\s+"([^"\n]+)"(?:\s+as\s+(' + IDENT + r'))?(?:[ \t]*:[ \t]*([^\n;]+))?')


def completion_index(source, path, root):
    from .completion import local_signatures

    root = root.resolve() if root else None
    names = set(DEFINITION.findall(source))
    signatures = local_signatures(source)
    for filename, alias, members in IMPORT.findall(source):
        explicit = {}
        if members and members.strip() != "*":
            for part in members.split(","):
                original, _, renamed = part.strip().partition(" as ")
                name = renamed.strip() or original
                if re.fullmatch(IDENT, name):
                    explicit[original] = name
                    names.add(name)
        if not path or not root or filename.startswith("@"):
            continue
        imported = ((root / filename[1:]) if filename.startswith("/") else path.parent / filename).resolve()
        if not imported.is_relative_to(root) or imported.suffix != ".typ":
            continue
        try:
            text = imported.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
        definitions = DEFINITION.findall(text)
        functions = local_signatures(text)
        if explicit:
            bindings = explicit
        elif members:
            bindings = {name: name for name in definitions}
        else:
            module = alias or imported.stem
            names.add(module)
            bindings = {name: module + "." + name for name in definitions}
        names.update(bindings.values())
        for original, visible in bindings.items():
            if original in functions:
                signatures.setdefault(visible, functions[original])
    return names, signatures
