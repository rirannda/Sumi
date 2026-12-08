"""Project files and transformations shared by the desktop tools."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path

ASSETS = Path(__file__).parent / "assets"


def atomic_write(path: Path, data: bytes):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        if path.exists():
            shutil.copymode(path, temp)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def unique_copy_path(directory: Path, name: str, *, is_dir: bool = False) -> Path:
    candidate = directory / name
    if not candidate.exists():
        return candidate
    path = Path(name)
    is_dotfile = path.name.startswith(".") and path.name.count(".") == 1
    if is_dir or is_dotfile:
        stem, suffix = path.name, ""
    else:
        stem, suffix = path.stem, path.suffix
    index = 1
    while True:
        label = "copy" if index == 1 else f"copy {index}"
        candidate = directory / f"{stem} - {label}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def copy_entry(src: Path, dest_dir: Path) -> Path:
    src = src.resolve()
    dest_dir = dest_dir.resolve()
    if not src.exists():
        raise FileNotFoundError(f"コピー元が見つかりません: {src.name}")
    if src.is_dir() and dest_dir.is_relative_to(src):
        raise ValueError("フォルダーを自分自身の中にコピーすることはできません。")
    dest = unique_copy_path(dest_dir, src.name, is_dir=src.is_dir())
    if src.is_dir():
        shutil.copytree(src, dest)
    else:
        shutil.copy2(src, dest)
    return dest


def move_entry(src: Path, dest_dir: Path) -> Path:
    src = src.resolve()
    dest_dir = dest_dir.resolve()
    if not src.exists():
        raise FileNotFoundError(f"移動元が見つかりません: {src.name}")
    if src.parent == dest_dir:
        return src
    if src.is_dir() and dest_dir.is_relative_to(src):
        raise ValueError("フォルダーを自分自身の中に移動することはできません。")
    dest = unique_copy_path(dest_dir, src.name, is_dir=src.is_dir())
    shutil.move(str(src), str(dest))
    return dest


def install_highlighter(root: Path):
    target = root / "typ-hl"
    if target.exists():
        if not (target / "lib.typ").is_file():
            raise ValueError("typ-hl フォルダーに lib.typ がありません。")
        return
    with tempfile.TemporaryDirectory(dir=root) as staging:
        src = Path(staging) / "typ-hl"
        shutil.copytree(ASSETS / "typ-hl", src)
        src.rename(target)


def new_source(use_hl: bool, template: str | None = None) -> str:
    header = '#import "/typ-hl/lib.typ": hl-init\n#show: hl-init\n\n' if use_hl else ""
    if template is not None:
        return (header if "#show: hl-init" not in template else "") + template
    return header + '#set text(lang: "ja", font: ("Libertinus Serif", "Noto Serif CJK JP", "Yu Mincho", "MS Mincho"))\n\n= 新しい文書\n\n'


def table_source(cells: list[list[str]], header: bool, *, markup_cells=(), options=()) -> str:
    lines = [f"#table(\n  columns: {len(cells[0])},"]
    lines.extend(f"  {option}," for option in options)
    for i, values in enumerate(cells):
        body = ", ".join(
            "[" + (value if (i, j) in markup_cells else f"#text({json.dumps(value, ensure_ascii=False)})") + "]"
            for j, value in enumerate(values)
        )
        lines.append("  " + (f"table.header({body})" if header and i == 0 else body) + ",")
    return "\n".join(lines) + "\n)"


def math_span(text: str, start: int, end: int):
    """Locate dollar-delimited math, skipping escapes, raw text and comments."""
    from pygments.lexers.typst import TypstLexer
    from pygments.token import String
    # Quotes in prose may surround real math; quotes in code contain literals.
    strings = {pos: len(value) for pos, token, value in TypstLexer().get_tokens_unprocessed(text)
               if token in String.Double} if '"' in text else {}
    left = None
    i = 0
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif i in strings:
            i += strings[i]
        elif text.startswith(("https://", "http://"), i):
            i += len(re.match(r"https?://[^\s<>]*", text[i:])[0])
        elif text.startswith("//", i):
            newline = text.find("\n", i)
            i = len(text) if newline < 0 else newline + 1
        elif text.startswith("/*", i):
            depth = 1
            i += 2
            while i < len(text) and depth:
                if text.startswith("/*", i):
                    depth += 1
                    i += 2
                elif text.startswith("*/", i):
                    depth -= 1
                    i += 2
                else:
                    i += 1
        elif text[i] == "`":
            fence = re.match(r"`+", text[i:])[0]
            close = text.find(fence, i + len(fence))
            i = len(text) if close < 0 else close + len(fence)
        elif text[i] == "$":
            if left is None:
                left = i
            else:
                if left <= start <= end <= i + 1:
                    return left, i + 1
                left = None
            i += 1
        else:
            i += 1
    return None


class Formatter:
    """Minimal host for the bundled typstyle dprint v4 plugin."""
    def __init__(self):
        from wasmtime import Engine, Func, Instance, Module, Store
        engine = Engine()
        module = Module.from_file(engine, ASSETS / "typstyle/plugin.wasm")
        self.store = Store(engine)
        cancelled = Func(self.store, module.imports[0].type, lambda: 0)
        self.exports = Instance(self.store, module, [cancelled]).exports(self.store)
        self.memory = self.exports["memory"]
        self.width = None

    def call(self, name, *args):
        return self.exports[name](self.store, *args)

    def send(self, text):
        data = text.encode("utf-8")
        ptr = self.call("clear_shared_bytes", len(data))
        self.memory.write(self.store, data, ptr)

    def receive(self, length):
        ptr = self.call("get_shared_bytes_ptr")
        return self.memory.read(self.store, ptr, ptr + length).decode()

    def format(self, source: str, width: int):
        if self.width != width:
            self.call("release_config", 1)
            self.send(json.dumps({"global": {"lineWidth": width}, "plugin": {}}))
            self.call("register_config", 1)
            self.width = width
        self.send("document.typ")
        self.call("set_file_path")
        self.send(source)
        status = self.call("format", 1)
        if status == 0:
            return source
        if status == 1:
            return self.receive(self.call("get_formatted_text"))
        raise ValueError(self.receive(self.call("get_error_text")))
