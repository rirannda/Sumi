const PAIR_MAP: Record<string, string> = {
  '(': ')',
  '[': ']',
  '{': '}',
  '"': '"',
  '$': '$',
  '*': '*',
  '_': '_',
  '`': '`',
};

const AUTO_CLOSE_EMPTY = new Set(['(', '[', '{', '"']);

export interface EditResult {
  value: string;
  selectionStart: number;
  selectionEnd: number;
}

export function applyPairOrWrap(
  value: string,
  selectionStart: number,
  selectionEnd: number,
  key: string,
): EditResult | null {
  const close = PAIR_MAP[key];
  if (!close) return null;

  if (selectionEnd > selectionStart) {
    const selected = value.slice(selectionStart, selectionEnd);
    const next =
      value.slice(0, selectionStart) + key + selected + close + value.slice(selectionEnd);
    return {
      value: next,
      selectionStart: selectionStart + key.length,
      selectionEnd: selectionEnd + key.length,
    };
  }

  if (AUTO_CLOSE_EMPTY.has(key)) {
    const next = value.slice(0, selectionStart) + key + close + value.slice(selectionEnd);
    return {
      value: next,
      selectionStart: selectionStart + key.length,
      selectionEnd: selectionStart + key.length,
    };
  }

  return null;
}

export function insertAtCursor(
  value: string,
  selectionStart: number,
  selectionEnd: number,
  snippet: string,
  caretOffset = snippet.length,
): EditResult {
  const next = value.slice(0, selectionStart) + snippet + value.slice(selectionEnd);
  const pos = selectionStart + caretOffset;
  return {
    value: next,
    selectionStart: pos,
    selectionEnd: pos,
  };
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

export function highlightTypst(source: string): string {
  const lines = source.split('\n');
  return lines
    .map((line) => highlightLine(line))
    .join('\n') + (source.endsWith('\n') ? '\n' : '');
}

function highlightLine(line: string): string {
  const trimmed = line.trimStart();
  if (trimmed.startsWith('//')) {
    return `<span class="tok-comment">${escapeHtml(line)}</span>`;
  }
  if (/^={1,6}\s/.test(trimmed)) {
    return `<span class="tok-heading">${escapeHtml(line)}</span>`;
  }

  const tokenRe =
    /(\/\/.*$)|("(?:\\.|[^"\\])*")|(\$[^$]*\$)|(`[^`]*`)|(#(?:let|set|show|import|include|if|else|for|while|return|context|as|in)\b)|(#[a-zA-Z_][\w-]*)|(\*[^*\n]+\*)|(_[^_\n]+_)/g;

  let out = '';
  let last = 0;
  for (const m of line.matchAll(tokenRe)) {
    const idx = m.index ?? 0;
    if (idx > last) {
      out += escapeHtml(line.slice(last, idx));
    }
    const raw = escapeHtml(m[0]);
    if (m[1]) out += `<span class="tok-comment">${raw}</span>`;
    else if (m[2]) out += `<span class="tok-string">${raw}</span>`;
    else if (m[3]) out += `<span class="tok-math">${raw}</span>`;
    else if (m[4]) out += `<span class="tok-markup">${raw}</span>`;
    else if (m[5]) out += `<span class="tok-keyword">${raw}</span>`;
    else if (m[6]) out += `<span class="tok-func">${raw}</span>`;
    else if (m[7] || m[8]) out += `<span class="tok-markup">${raw}</span>`;
    else out += raw;
    last = idx + m[0].length;
  }

  if (last < line.length) {
    out += escapeHtml(line.slice(last));
  }
  return out || '&nbsp;';
}

export class UndoStack {
  private past: string[] = [];
  private future: string[] = [];
  private current: string;
  private maxDepth: number;

  constructor(initial: string, maxDepth = 100) {
    this.current = initial;
    this.maxDepth = maxDepth;
  }

  reset(value: string): void {
    this.current = value;
    this.past = [];
    this.future = [];
  }

  push(value: string): void {
    if (value === this.current) return;
    this.past.push(this.current);
    if (this.past.length > this.maxDepth) {
      this.past.shift();
    }
    this.current = value;
    this.future = [];
  }

  undo(): string | null {
    if (this.past.length === 0) return null;
    this.future.push(this.current);
    this.current = this.past.pop()!;
    return this.current;
  }

  redo(): string | null {
    if (this.future.length === 0) return null;
    this.past.push(this.current);
    this.current = this.future.pop()!;
    return this.current;
  }

  get canUndo(): boolean {
    return this.past.length > 0;
  }

  get canRedo(): boolean {
    return this.future.length > 0;
  }
}
