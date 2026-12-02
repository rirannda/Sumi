"""Typst call-site completion. All catalog data is local to the application."""
from dataclasses import dataclass
from functools import lru_cache
import json

import typst_syntax as syntax
from typst_syntax import SyntaxKind as K

from .core import ASSETS


@lru_cache(maxsize=1)
def builtins():
    return json.loads((ASSETS / "completion.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def font_families():
    import typst
    return typst.Fonts().families()


def local_signatures(source):
    if "let" not in source:
        return {}
    signatures = {}
    pending = [syntax.parse(source)]
    while pending:
        node = pending.pop()
        children = node.children()
        if node.kind() == K.CLOSURE and children and children[0].kind() == K.IDENT:
            params = next((n for n in children if n.kind() == K.PARAMS), None)
            if params is not None:
                named = {}
                for arg in params.children():
                    if arg.kind() == K.NAMED:
                        parts = arg.children()
                        default = parts[-1]
                        values = ["false", "true"] if default.kind() == K.BOOL else []
                        if default.kind() in (K.STR, K.INT, K.FLOAT, K.NUMERIC):
                            values = [default.text()]
                        named[parts[0].text()] = values
                signatures[children[0].text()] = dict(named=named, positional=[], settable=[])
        pending.extend(reversed([c for c in children if not c.is_leaf()]))
    return signatures


@dataclass
class Suggestions:
    start: int
    end: int
    choices: list[str]


def syntax_path(parsed, target):
    path = [(parsed, 0)]
    while not path[-1][0].is_leaf():
        parent, offset = path[-1]
        for child in parent.children():
            if offset <= target < offset + len(child):
                path.append((child, offset))
                break
            offset += len(child)
        else:
            return []
    return path


def other_arguments(args, offset, current, source, recovering):
    used = set()
    positional = 0
    unfinished = None
    separators = (K.SPACE, K.PARBREAK, K.LINE_COMMENT, K.BLOCK_COMMENT, K.LEFT_PAREN, K.COMMA, K.ERROR)
    for arg in args.children():
        if arg.kind() == K.NAMED:
            if offset != current:
                name = arg.children()[0].text()
                used.add(name)
                # An unfinished string can be a sibling of its named pair.
                if recovering and offset < current and arg.full_text().endswith(":"):
                    if not source.encode()[offset + len(arg):current].strip():
                        unfinished = name
        elif offset < current and arg.kind() not in separators:
            positional += 1
        offset += len(arg)
    return used, positional, unfinished


def context_suggestions(source, pos, local, fonts=font_families):
    if "(" not in source[:pos]:
        return None
    # A temporary identifier gives empty/incomplete arguments a syntax node.
    # The actual buffer is untouched. Syntax nodes use UTF-8 byte offsets.
    marker = "sumiCaret"
    parsed = syntax.parse(source[:pos] + marker + source[pos:])
    target = len(source[:pos].encode())
    path = syntax_path(parsed, target)
    args_index = next((i for i in reversed(range(1, len(path))) if path[i][0].kind() == K.ARGS), None)
    if args_index is None or args_index + 1 >= len(path):
        return None
    parent = path[args_index - 1][0]
    args, args_start = path[args_index]
    if parent.kind() not in (K.FUNC_CALL, K.SET_RULE):
        return None
    callee = next((n.full_text() for n in parent.children() if n.kind() in (K.IDENT, K.MATH_IDENT, K.FIELD_ACCESS)), "")
    if parent.children()[0].kind() == K.MATH_IDENT:
        callee = "math." + callee
    catalog = builtins()
    callee = callee.removeprefix("std.")
    spec = local.get(callee, catalog.get(callee))
    if spec is None:
        return None

    current, start = path[args_index + 1]
    leaf, leaf_start = path[-1]
    if leaf.kind() not in (K.IDENT, K.MATH_IDENT, K.STR, K.ERROR):
        return None
    named_value = None
    if current.kind() == K.NAMED:
        parts = current.children()
        if path[args_index + 2][1] != start:
            named_value = parts[0].text()
            if len(path) != args_index + 3:
                return None
    elif len(path) != args_index + 2:
        return None  # Inside nested content, a dictionary, or another expression.

    used, positional, unfinished = other_arguments(args, args_start, start, source, leaf.kind() == K.ERROR)
    named_value = named_value or unfinished

    raw = leaf.full_text()
    start_char = pos - len(raw.encode()[:target - leaf_start].decode())
    end_char = start_char + len(raw) - len(marker)
    prefix = source[start_char:pos]
    quoted = raw.startswith('"')
    if leaf.kind() == K.ERROR and not quoted:
        return None
    if quoted and leaf.kind() == K.ERROR:
        end_char = pos  # Never consume following lines of an unterminated string.
    choices = set()
    if named_value is not None:
        choices.update(spec["named"].get(named_value, ()))
        if callee == "text" and named_value == "font":
            choices.update(json.dumps(f, ensure_ascii=False) for f in fonts())
    else:
        if not quoted:
            names = spec["settable"] if parent.kind() == K.SET_RULE else spec["named"]
            choices.update(name + ": " for name in names if name not in used)
        if current.kind() != K.NAMED and positional < len(spec["positional"]):
            choices.update(spec["positional"][positional])
        if current.kind() == K.NAMED:
            colon = source.find(":", end_char)
            if colon >= end_char and not source[end_char:colon].strip():
                end_char = colon + 1
                while end_char < len(source) and source[end_char] in " \t":
                    end_char += 1

    matches = sorted(c for c in choices if (not quoted or c.startswith('"'))
                     and c.lstrip('"').casefold().startswith(prefix.lstrip('"').casefold()))
    return Suggestions(start_char, end_char, matches) if matches or quoted else None
