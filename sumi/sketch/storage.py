"""Paired asset commits and per-document crash drafts."""

from contextlib import contextmanager
from hashlib import sha256
import base64
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from PySide6.QtCore import QLockFile, QStandardPaths
import typst_syntax as syntax
from typst_syntax import SyntaxKind as K
from ..core import atomic_write
from .document import validate


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def digest(data):
    return sha256(data).hexdigest()


@contextmanager
def locked(svg):
    lock = QLockFile(str(svg) + ".lock")
    if not lock.tryLock(0):
        raise ValueError("この図は他のウィンドウで保存中です。")
    try:
        yield
    finally:
        lock.unlock()


def recover_pair(svg):
    journal = svg.with_suffix(".transaction")
    if not journal.exists():
        return
    record = json.loads(journal.read_bytes())
    paths = [svg.with_suffix(".json"), svg]
    if not isinstance(record, dict):
        raise ValueError("手書き図の復旧記録を読み込めません。")
    new, old = record.get("new"), record.get("old")
    if not (
        isinstance(new, list)
        and len(new) == 2
        and isinstance(old, list)
        and len(old) == 2
        and all(isinstance(h, str) and re.fullmatch("[a-f0-9]{64}", h) for h in new)
        and all(v is None or isinstance(v, str) for v in old)
    ):
        raise ValueError("手書き図の復旧記録が不正です。")
    backups = [base64.b64decode(v, validate=True) if v is not None else None for v in old]
    current = [digest(p.read_bytes()) if p.exists() else None for p in paths]
    previous = [digest(v) if v is not None else None for v in backups]
    if any(h not in (before, after) for h, before, after in zip(current, previous, new)):
        raise ValueError("復旧中の図が外部で変更されています。")
    if current != new:
        for path, backup, actual, before in zip(paths, backups, current, previous):
            if actual == before:
                continue
            if backup is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write(path, backup)
    journal.unlink()


def read_pair(svg):
    with locked(svg):
        recover_pair(svg)
        data = svg.with_suffix(".json").read_bytes()
        doc = validate(json.loads(data))
        if doc["id"] != svg.stem or doc.get("svg_sha256") != digest(svg.read_bytes()):
            raise ValueError("SVG と編集データの組み合わせが一致しません。")
        return doc, digest(data)


def save_pair(svg, doc, drawing, expected=None):
    validate(doc)
    if doc["id"] != svg.stem or ET.fromstring(drawing).tag != "{http://www.w3.org/2000/svg}svg":
        raise ValueError("図の保存内容を検証できません。")
    data = encoded(dict(doc, svg_sha256=digest(drawing)))
    svg.parent.mkdir(parents=True, exist_ok=True)
    sidecar = svg.with_suffix(".json")
    with locked(svg):
        recover_pair(svg)
        old = [p.read_bytes() if p.exists() else None for p in (sidecar, svg)]
        if old == [data, drawing]:
            return
        if expected is None:
            if any(v is not None for v in old):
                raise FileExistsError("同名の図が既にあります。")
        elif (
            old[0] is None
            or old[1] is None
            or digest(old[0]) != expected
            or json.loads(old[0]).get("svg_sha256") != digest(old[1])
        ):
            raise ValueError("元の図が外部で更新されています。下書きは保持されます。")
        journal = svg.with_suffix(".transaction")
        atomic_write(
            journal,
            encoded(
                dict(
                    new=[digest(data), digest(drawing)],
                    old=[base64.b64encode(v).decode() if v is not None else None for v in old],
                )
            ),
        )
        try:
            atomic_write(sidecar, data)
            atomic_write(svg, drawing)
        except OSError:
            recover_pair(svg)
            raise
        journal.unlink()


def draft_path(source, existing):
    key = digest((str(source.resolve()) + "\n" + str(existing or "")).encode())
    return (
        Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
        / "sketch-drafts"
        / (key + ".json")
    )


def image_target(text, start, end, source, root):
    if not source or not root or "sketch-" not in text:
        return None
    from ..tables import call_span

    span = call_span("image", text, start, end)
    if not span:
        return None
    call = syntax.parse_code(text[slice(*span)].removeprefix("#")).children()[0]
    args = call.children()[-1].children()
    literal = next(
        (
            c
            for c in args
            if c.kind()
            not in (K.SPACE, K.PARBREAK, K.LEFT_PAREN, K.COMMA, K.NAMED, K.LINE_COMMENT, K.BLOCK_COMMENT)
        ),
        None,
    )
    if literal is None or literal.kind() != K.STR:
        return None
    name = syntax.ast.cast_node(literal).get()
    root = root.resolve()
    path = (root / name[1:] if name.startswith("/") else source.parent / name).resolve()
    if (
        path.is_relative_to(root)
        and re.fullmatch(r"sketch-[0-9a-f]{32}\.svg", path.name)
        and (path.with_suffix(".transaction").is_file() or path.with_suffix(".json").is_file())
    ):
        return path
    return None
