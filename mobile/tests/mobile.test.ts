import { describe, expect, it } from 'vitest';
import { applyPairOrWrap, highlightTypst, insertAtCursor, UndoStack } from '../src/editorUtils';
import { computeInsertion, makeMatrixFormula, MATH_CATEGORIES } from '../src/mathPalette';
import { strokesToSvg } from '../src/sketchModal';
import { createDefaultFiles, normalizePath, sortFilePaths } from '../src/storage';
import { PAPERS, THEMES } from '../src/themes';

describe('Sumi Mobile core modules', () => {
  it('provides all 4 desktop themes and 4 paper colors', () => {
    expect(Object.keys(THEMES)).toEqual([
      '墨 (Zen)',
      '深苔 (Classic)',
      '藍墨 (Indigo)',
      '和紙 (Light)',
    ]);
    expect(Object.keys(PAPERS)).toEqual(['墨', '生成り', '白', '薄緑']);
  });

  it('computes cursor-aware math palette insertions', () => {
    expect(Object.keys(MATH_CATEGORIES)).toHaveLength(8);
    const frac = MATH_CATEGORIES['数式構造'].find((f) => f.name === '分数')!;
    const empty = computeInsertion(frac, '');
    expect(empty.text).toBe('frac(, )');
    expect(empty.caretOffset).toBe(5);

    const wrapped = computeInsertion(frac, 'x + 1');
    expect(wrapped.text).toBe('frac(x + 1, )');
    expect(wrapped.caretOffset).toBe(12);

    const mat = makeMatrixFormula(2, 3);
    expect(mat.pattern).toBe('mat(«x», ‹x›, ‹x›; ‹x›, ‹x›, ‹x›)');
  });

  it('handles pair closing, wrapping, syntax highlight, and undo stack', () => {
    const autoClosed = applyPairOrWrap('hello ', 6, 6, '(');
    expect(autoClosed).toEqual({ value: 'hello ()', selectionStart: 7, selectionEnd: 7 });

    const wrapped = applyPairOrWrap('x + y', 0, 5, '$');
    expect(wrapped).toEqual({ value: '$x + y$', selectionStart: 1, selectionEnd: 6 });

    const inserted = insertAtCursor('ab', 1, 1, '[]', 1);
    expect(inserted).toEqual({ value: 'a[]b', selectionStart: 2, selectionEnd: 2 });

    const hl = highlightTypst('= 見出し\n#let x = 1\n// comment');
    expect(hl).toContain('tok-heading');
    expect(hl).toContain('tok-keyword');
    expect(hl).toContain('tok-comment');

    const stack = new UndoStack('a');
    stack.push('ab');
    stack.push('abc');
    expect(stack.undo()).toBe('ab');
    expect(stack.undo()).toBe('a');
    expect(stack.redo()).toBe('ab');
  });

  it('exports touch sketch strokes to clean vector SVG', () => {
    const svg = strokesToSvg(
      [
        {
          tool: 'pen',
          color: '#1c2421',
          width: 2.5,
          points: [
            { x: 10, y: 10, p: 0.4 },
            { x: 40, y: 30, p: 0.7 },
          ],
        },
        {
          tool: 'arrow',
          color: '#2f5746',
          width: 2,
          points: [
            { x: 20, y: 50, p: 0.5 },
            { x: 100, y: 50, p: 0.5 },
          ],
        },
        {
          tool: 'rect',
          color: '#c44d3b',
          width: 2,
          points: [
            { x: 10, y: 60, p: 0.5 },
            { x: 80, y: 120, p: 0.5 },
          ],
        },
      ],
      300,
      200,
    );
    expect(svg).toContain('<svg xmlns="http://www.w3.org/2000/svg"');
    expect(svg).toContain('<path ');
    expect(svg).toContain('<line ');
    expect(svg).toContain('<rect ');
  });

  it('normalizes and sorts project files with Field Notes defaults', () => {
    expect(normalizePath('  /notes\\math.typ ')).toBe('notes/math.typ');
    const defaults = createDefaultFiles();
    expect(Object.keys(defaults)).toEqual(['main.typ', 'styles.typ', 'assets/landscape.svg']);
    expect(sortFilePaths(['assets/a.svg', 'styles.typ', 'main.typ'])).toEqual([
      'main.typ',
      'styles.typ',
      'assets/a.svg',
    ]);
  });
});
