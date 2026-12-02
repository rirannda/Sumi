"""Match visible Typst text to glyphs in a particular compiled PDF snapshot."""
from bisect import bisect_left
from functools import lru_cache
import json
from operator import attrgetter
from typing import NamedTuple
import unicodedata

import typst_syntax as syntax
from typst_syntax import SyntaxKind as K


class Glyph(NamedTuple):
    offset: int  # QTextCursor UTF-16 units
    page: int
    left: float
    top: float
    right: float
    bottom: float


class SourceMap:
    def __init__(self, glyphs, page_count):
        self.glyphs = glyphs  # in source order
        self.pages = [[] for _ in range(page_count)]
        for glyph in glyphs:
            self.pages[glyph.page].append(glyph)

    def at_source(self, offset):
        if not self.glyphs:
            return None
        pos = bisect_left(self.glyphs, offset, key=attrgetter("offset"))
        candidates = self.glyphs[max(0, pos - 1):pos + 1]
        return min(candidates, key=lambda g: abs(g.offset - offset))

    def at_point(self, page, x, y):
        # A small tolerance includes inter-word spaces, without selecting
        # an unrelated line when the user clicks a margin or an illustration.
        nearest = None
        distance = 3.0 ** 2
        for g in self.pages[page]:
            dx = max(g.left - x, x - g.right, 0)
            dy = max(g.top - y, y - g.bottom, 0)
            score = dx * dx + dy * dy
            if score < distance:
                nearest, distance = g, score
                if not score:
                    break
        return nearest


@lru_cache(maxsize=2048)
def normalized(ch):
    if ch.isspace() or ch == "\u00ad":
        return ""
    return unicodedata.normalize("NFKC", ch).casefold().translate(QUOTES)


QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "−": "-"})


@lru_cache(maxsize=1)
def math_symbols():
    import typst
    pairs = typst.eval(b"", "dictionary(sym).pairs().filter(p => type(p.last()) == symbol)"
                            ".map(p => (p.first(), str(p.last())))")
    return dict(json.loads(pairs))


def source_characters(source):
    """Yield normalized printable characters with their original editor offsets."""
    pending = [syntax.parse(source)]
    offset = 0
    while pending:
        node = pending.pop()
        kind = node.kind()
        if kind in (K.SET_RULE, K.SHOW_RULE, K.MODULE_IMPORT, K.MODULE_INCLUDE, K.LINE_COMMENT, K.BLOCK_COMMENT):
            offset += len(node.full_text().encode("utf-16-le")) // 2
            continue
        if not node.is_leaf():
            pending.extend(reversed(node.children()))
            continue
        text = node.text()
        start = offset
        offset += len(text.encode("utf-16-le")) // 2
        if kind == K.STR:
            text = text[1:-1]
            start += 1
        elif kind == K.MATH_IDENT:
            text = math_symbols().get(text, text)
        elif kind in (K.ESCAPE, K.SHORTHAND):
            text = syntax.ast.cast_node(node).get()
        elif kind not in (K.TEXT, K.MATH_TEXT, K.MATH_SHORTHAND, K.SMART_QUOTE, K.LINK, K.INT, K.FLOAT):
            continue
        for ch in text:
            for value in normalized(ch):
                yield value, start
            start += 2 if ord(ch) > 0xffff else 1


def pdf_characters(data):
    import pypdfium2 as pdfium
    chars, boxes = [], []
    with pdfium.PdfDocument(data) as document:
        for page_index in range(len(document)):
            page = document[page_index]
            try:
                text = page.get_textpage()
                height = page.get_height()
                i = 0
                count = text.count_chars()
                while i < count:
                    index = i
                    point = pdfium.raw.FPDFText_GetUnicode(text, i)
                    i += 1
                    # PDFium can expose one non-BMP glyph as two UTF-16 units.
                    if 0xd800 <= point <= 0xdbff and i < count:
                        low = pdfium.raw.FPDFText_GetUnicode(text, i)
                        if 0xdc00 <= low <= 0xdfff:
                            point = 0x10000 + ((point - 0xd800) << 10) + low - 0xdc00
                            i += 1
                    value = normalized(chr(point))
                    if not value:
                        continue
                    left, bottom, right, top = text.get_charbox(index, loose=True)
                    if left >= right or bottom >= top:
                        continue
                    box = (page_index, left, height - top, right, height - bottom)
                    chars.append(value)
                    boxes.extend([box] * len(value))
            finally:
                page.close()
        return "".join(chars), boxes, len(document)


def build_source_map(source, pdf):
    from fast_diff_match_patch import diff
    src, offsets = [], []
    for ch, offset in source_characters(source):
        src.append(ch)
        offsets.append(offset)
    printed, boxes, pages = pdf_characters(pdf)
    # Align the whole document in reading order, so repeated sentences remain
    # distinct. Inserted page numbers and unprinted markup consume one side only.
    edits = diff("".join(src), printed, timelimit=0.5, checklines=False, cleanup="No")
    a = b = 0
    glyphs = []
    for op, length in edits:
        if op == "=":
            for j in range(length):
                glyphs.append(Glyph(offsets[a + j], *boxes[b + j]))
        if op != "+":
            a += length
        if op != "-":
            b += length
    return SourceMap(glyphs, pages)
