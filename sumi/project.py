"""Read partial project preferences without modifying the user's global settings."""
import json
import re

RANGES = {"size": (8, 32), "tab": (1, 8), "delay": (100, 3000), "width": (30, 200)}
CHOICES = {"paper": ("生成り", "白", "薄緑"), "zoom": ("幅に合わせる", "ページ全体", "100%")}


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
        if (key not in defaults or type(value) is not type(defaults[key])
                or key in RANGES and not RANGES[key][0] <= value <= RANGES[key][1]
                or key in CHOICES and value not in CHOICES[key]):
            invalid.append(key)
        else:
            valid[key] = value
    return valid, invalid


IDENT = r"[^\W\d][\w-]*"
DEFINITION = re.compile(r"(?:\#let\s+|(?m:^\s*let\s+))(" + IDENT + ")")
IMPORT = re.compile(r'#import\s+"([^"\n]+)"(?:\s+as\s+(' + IDENT + r'))?(?:[ \t]*:[ \t]*([^\n;]+))?')


def completion_names(source, path, root):
    names = set(DEFINITION.findall(source))
    for filename, alias, members in IMPORT.findall(source):
        if members and members.strip() != "*":
            for part in members.split(","):
                name = part.split(" as ")[-1].strip()
                if re.fullmatch(IDENT, name):
                    names.add(name)
            continue
        if not path or not root or filename.startswith("@"):
            continue
        imported = ((root / filename[1:]) if filename.startswith("/") else path.parent / filename).resolve()
        if not imported.is_relative_to(root) or imported.suffix != ".typ":
            continue
        try:
            definitions = DEFINITION.findall(imported.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError):
            continue
        if members:
            names.update(definitions)
        else:
            module = alias or imported.stem
            names.add(module)
            names.update(module + "." + name for name in definitions)
    return names
