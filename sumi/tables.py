"""Find Typst table calls and recover rectangular tables for the cell editor."""
import json
import re

import typst_syntax
from typst_syntax import SyntaxKind as K


def table_span(text, start, end):
    return call_span("table", text, start, end)


def call_span(name, text, start, end):
    """Return the innermost named call containing this selection, in Python characters."""
    if name not in text:
        return None
    if start < end:
        selection = text[start:end]
        if not selection.strip():
            return None
        start += len(selection) - len(selection.lstrip())
        end -= len(selection) - len(selection.rstrip())
    data = text.encode()
    left, right = len(text[:start].encode()), len(text[:end].encode())
    result = None
    pending = [(typst_syntax.parse(text), 0)]
    while pending:
        node, offset = pending.pop()
        children = node.children()
        if (node.kind() == K.FUNC_CALL and children[0].kind() == K.IDENT
                and children[0].text() == name and not node.is_erroneous()):
            begin = offset - int(offset > 0 and data[offset - 1:offset] == b"#")
            stop = offset + len(node)
            if begin <= left < stop and right <= stop:
                result = begin, stop
        for child in children:
            stop = offset + len(child)
            # In markup the introductory hash is a sibling of the function call.
            if offset - 1 <= left < stop and right <= stop and not child.is_leaf():
                pending.append((child, offset))
            offset = stop
    if result is not None:
        begin, stop = result
        return len(data[:begin].decode()), len(data[:stop].decode())


def arguments(node):
    punctuation = (K.LEFT_PAREN, K.RIGHT_PAREN, K.COMMA, K.SPACE, K.PARBREAK)
    return [child for child in node.children() if child.kind() not in punctuation]


def table_grid(source):
    """Read cell values and markup flags. Other valid tables use the source editor."""
    calls = typst_syntax.parse_code(source.removeprefix("#")).children()
    if len(calls) != 1 or calls[0].kind() != K.FUNC_CALL or calls[0].is_erroneous():
        return None
    callee, args = calls[0].children()
    if callee.full_text() != "table":
        return None

    columns = 1
    options = []
    cells = []
    header_size = 0
    for arg in arguments(args):
        if arg.kind() == K.NAMED:
            match = re.fullmatch(r"columns\s*:\s*([0-9]{1,2})", arg.full_text())
            if match:
                columns = int(match[1])
            elif not cells and arg.children()[0].text() != "columns":
                options.append(arg.full_text())
            else:
                return None
        elif arg.kind() == K.FUNC_CALL and not cells:
            name, header_args = arg.children()
            if name.full_text() != "table.header":
                return None
            cells.extend(arguments(header_args))
            header_size = len(cells)
            if not header_size:
                return None
        else:
            cells.append(arg)
    if not (1 <= columns <= 32 and 0 < len(cells) <= 100 * columns
            and len(cells) % columns == 0 and header_size in (0, columns)):
        return None

    values = []
    for node in cells:
        if node.kind() != K.CONTENT_BLOCK:
            return None
        content = node.full_text()[1:-1]
        literal = re.fullmatch(r'#text\(\s*("(?:[^"\\]|\\.)*")\s*,?\s*\)', content, re.S)
        if literal:
            try:
                values.append((json.loads(literal[1]), False))
                continue
            except ValueError:
                pass  # A Typst-specific string escape is still editable as markup.
        values.append((content, True))
    rows = [values[i:i + columns] for i in range(0, len(values), columns)]
    return rows, bool(header_size), options
