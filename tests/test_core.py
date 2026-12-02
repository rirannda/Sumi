import tempfile
import unittest
from pathlib import Path

import typst

from sumi.compiler import compile_snapshot
from sumi.core import Formatter, install_highlighter, math_span, new_source, table_source


class DocumentTests(unittest.TestCase):
    def test_highlighter_project_is_portable_and_preserves_existing_theme(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            install_highlighter(root)
            theme = root / "typ-hl/theme.typ"
            custom = theme.read_bytes() + b"\n// custom\n"
            theme.write_bytes(custom)
            install_highlighter(root)
            self.assertEqual(theme.read_bytes(), custom)
            nested = root / "chapters"
            nested.mkdir()
            file = nested / "notes.typ"
            file.write_text(new_source(True) + '\n```diff_py :main.py\n+ x = 1\n```\n', encoding="utf-8")
            self.assertTrue(typst.compile(file, root=root).startswith(b"%PDF"))

    def test_preview_uses_unsaved_nested_file_and_resolves_both_import_forms(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sub = root / "sub"
            sub.mkdir()
            for target in [root / "global.typ", sub / "local.typ"]:
                target.write_text("Text")
            file = sub / "chapter.typ"
            file.write_text("Original")
            result = compile_snapshot(root, file, '#include "/global.typ"\n#include "local.typ"', typst.Fonts())
            self.assertTrue(result.startswith(b"%PDF"))
            self.assertEqual(file.read_text(), "Original")
            self.assertFalse(list(sub.glob(".sumi-*")))

    def test_source_map_tracks_unicode_markup_math_and_line_wraps(self):
        from sumi.source_map import build_source_map
        from sumi.editor import units

        source = ('// 🌿 UTF-16 offsets\n#set page(width: 175pt, margin: 14pt)\n'
                  '= First\n\n*Multiple words* here are long enough to wrap across lines.\n'
                  '#pagebreak()\n= Second\n\n#table([文字], [#text("Price")])\n'
                  '$alpha + x$')
        positions = build_source_map(source, typst.compile(source.encode()))
        for word, page in [("Multiple", 0), ("lines", 0), ("Second", 1), ("Price", 1), ("alpha", 1)]:
            with self.subTest(word=word):
                offset = units(source[:source.index(word)])
                glyph = positions.at_source(offset)
                self.assertEqual((glyph.offset, glyph.page), (offset, page))
                self.assertEqual(positions.at_point(page, (glyph.left + glyph.right) / 2,
                                                     (glyph.top + glyph.bottom) / 2).offset, offset)
        self.assertIsNone(positions.at_point(0, 0, 0))
        self.assertGreater(positions.at_source(units(source[:source.index("lines")])).top,
                           positions.at_source(units(source[:source.index("Multiple")])).top)

    def test_context_completion_uses_innermost_call_and_imported_signatures(self):
        from sumi.completion import context_suggestions
        from sumi.project import completion_index

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "lib.typ").write_text("#let badge(body, rounded: true) = body")
            source = '#import "lib.typ": badge as tag\n#let card(body, loud: false) = body\n'
            (root / "sub").mkdir()
            _, signatures = completion_index(source, root / "main.typ", root / "sub" / "..")
            def options(call):
                pos = len(source) + call.index("|")
                result = context_suggestions(source + call.replace("|", ""), pos, signatures)
                return result.choices if result else []
            self.assertEqual(options('#tag(rou|)'), ['rounded: '])
            self.assertEqual(options('#card(loud: |)'), ['false', 'true'])
            self.assertIn("style: ", options('#text(fill: red,\n /* ignored , ) */ st|yle: "normal")'))
            self.assertIn('"a4"', options('#set page(paper: "a|")'))
            self.assertIn("center", options('#block[inside #align(|)]'))
            self.assertNotIn("fill: ", options('#text(fill: red, |)'))
            self.assertEqual(options('#text[plain |]'), [])
            self.assertIn('"skewed"', options('$frac(a,b,style: |)$'))

    def test_table_cells_remain_literal_and_formatting_is_idempotent(self):
        source = table_source([["名前", "式"], ['] #"xx"', "$a\\b$\n次の行"]], True)
        formatter = Formatter()
        formatted = formatter.format(source, 60)
        self.assertEqual(formatted, formatter.format(formatted, 60))
        self.assertTrue(typst.compile(formatted.encode()).startswith(b"%PDF"))

    def test_table_selection_uses_typst_syntax_and_the_innermost_table(self):
        from sumi.tables import table_span
        inner = "#table([内側])"
        outer = f"#table(columns: 2, [a], [{inner}])"
        fake = r'前🌿 `#table([raw])` /* #table([comment]) */ #let t = "#table([str])"'
        doc = fake + "\n" + outer + " 後"
        for word in ("raw", "comment", "str"):
            pos = doc.index(word)
            self.assertIsNone(table_span(doc, pos, pos + len(word)))
        pos = doc.index("内側")
        a, b = table_span(doc, pos, pos + 1)
        self.assertEqual(doc[a:b], inner)
        a, b = table_span(doc, doc.index(outer) - 1, doc.index(" 後") + 1)
        self.assertEqual(doc[a:b], outer)
        self.assertIsNone(table_span(doc, 0, len(doc)))

    def test_table_grid_reads_formatted_literals_and_handwritten_cells(self):
        from sumi.tables import table_grid
        cells = [['括弧 ]")', '🌿'], ['', 'a\nb\\c']]
        formatted = Formatter().format(table_source(cells, True), 40)
        grid, header, _ = table_grid(formatted.strip())
        self.assertTrue(header)
        self.assertEqual(grid, [[(s, False) for s in row] for row in cells])
        self.assertEqual(table_grid('#table(columns: 2, fill: luma(90%), [*太字*], [$x$])'),
                         ([[('*太字*', True), ('$x$', True)]], False, ['fill: luma(90%)']))
        for source in ('#table(columns: (auto, 1fr), [x], [y])',
                       '#table(columns: 2, table.cell(colspan: 2)[x])',
                       '#table(// comment\n[x])'):
            self.assertIsNone(table_grid(source))

    def test_math_selection_ignores_raw_comments_and_escapes(self):
        source = '🌿 `$raw$` // $comment$\n\\$5 /* $x$ */  $ frac(a, sqrt(b)) $ end'
        for interior in ("raw", "comment", "x$"):
            pos = source.index(interior)
            self.assertIsNone(math_span(source, pos, pos))
        i = source.index("sqrt")
        a, b = math_span(source, i, i + 2)
        self.assertEqual(source[a:b], "$ frac(a, sqrt(b)) $")

    def test_every_palette_example_compiles_in_math_mode(self):
        from sumi.math_palette import CATEGORIES, matrix
        for category, entries in CATEGORIES.items():
            with self.subTest(category=category):
                source = "\n\n".join("$ " + item.example() + " $" for item in entries)
                self.assertTrue(typst.compile(source.encode()).startswith(b"%PDF"))
        self.assertEqual(matrix(1, 3).insertion(), ("mat(, , )", 4))
