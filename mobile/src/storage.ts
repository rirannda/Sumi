import { DEFAULT_PAPER, DEFAULT_THEME } from './themes';

export interface ProjectFile {
  path: string;
  content: string;
  updatedAt: number;
  encoding?: 'utf8' | 'base64';
}

export interface MobileSettings {
  theme: string;
  paper: string;
  fontSize: number;
  wordWrap: boolean;
  lineNumbers: boolean;
  previewDelay: number;
  autoClose: boolean;
}

const FILES_KEY = 'sumi_mobile_files_v1';
const ACTIVE_KEY = 'sumi_mobile_active_v1';
const SETTINGS_KEY = 'sumi_mobile_settings_v1';

export const DEFAULT_SETTINGS: MobileSettings = {
  theme: DEFAULT_THEME,
  paper: DEFAULT_PAPER,
  fontSize: 15,
  wordWrap: true,
  lineNumbers: true,
  previewDelay: 450,
  autoClose: true,
};

export const EXAMPLE_MAIN_TYP = `// 余白と静けさについてのフィールドノート
#import "styles.typ": notebook, folio
#show: notebook

#folio[FIELD NOTES  /  01]
= 余白の設計
静けさをかたちにする、小さな観察記録。

#image("assets/landscape.svg", width: 100%)

== 庭を読む
石と石のあいだに、風の通り道がある。
庭を歩くように、ことばの間隔を整えていく。

== かたちと比率
二つの長さの関係を、次の式で表す。

$ phi = (1 + sqrt(5)) / 2 $

== 観察の記録
#table(
  columns: 2,
  [要素], [役割],
  [石], [視線の支点],
  [砂紋], [流れを示す線],
)
`;

export const EXAMPLE_STYLES_TYP = `#let folio(body) = text(size: 8pt, tracking: 1.6pt, fill: rgb("#597064"), body)
#let notebook(body) = {
  set page(
    paper: "a5",
    margin: (x: 16mm, y: 15mm),
    footer: context align(right, text(size: 8pt, fill: gray)[SUMI  /  #counter(page).display()]),
  )
  set text(lang: "ja", font: ("IPAPMincho", "IPAPGothic", "DejaVu Serif", "Libertinus Serif"), size: 10pt, fill: rgb("#293d35"))
  show math.equation: set text(font: ("New Computer Modern Math", "DejaVu Serif", "IPAPGothic"))
  set par(leading: 0.85em)
  show heading.where(level: 1): set text(size: 24pt)
  show heading.where(level: 2): set text(size: 13pt)
  set table(stroke: 0.4pt + rgb("#b2beb5"), inset: 5pt)
  body
}
`;

export const FALLBACK_LANDSCAPE_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 180">
  <rect width="600" height="180" rx="8" fill="#f3f0e8"/>
  <path d="M0 132 Q120 92 260 124 T600 110 L600 180 L0 180 Z" fill="#cfdcd3"/>
  <path d="M0 148 Q180 120 360 146 T600 135 L600 180 L0 180 Z" fill="#8fbc9f" opacity="0.65"/>
  <circle cx="485" cy="52" r="20" fill="#ddc297"/>
</svg>`;

export function normalizePath(raw: string): string {
  const cleaned = raw
    .trim()
    .replace(/\\/g, '/')
    .replace(/^\/+/, '')
    .replace(/\/+/g, '/');
  return cleaned;
}

export function createDefaultFiles(landscapeSvg = FALLBACK_LANDSCAPE_SVG): Record<string, ProjectFile> {
  const now = Date.now();
  return {
    'main.typ': { path: 'main.typ', content: EXAMPLE_MAIN_TYP, updatedAt: now },
    'styles.typ': { path: 'styles.typ', content: EXAMPLE_STYLES_TYP, updatedAt: now },
    'assets/landscape.svg': { path: 'assets/landscape.svg', content: landscapeSvg, updatedAt: now },
  };
}

export function loadFiles(): Record<string, ProjectFile> | null {
  try {
    const raw = localStorage.getItem(FILES_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Record<string, ProjectFile>;
    if (!parsed || typeof parsed !== 'object' || Object.keys(parsed).length === 0) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function saveFiles(files: Record<string, ProjectFile>): void {
  try {
    localStorage.setItem(FILES_KEY, JSON.stringify(files));
  } catch {
    // Ignore storage quota issues
  }
}

export function loadActivePath(files: Record<string, ProjectFile>): string {
  try {
    const saved = localStorage.getItem(ACTIVE_KEY);
    if (saved && files[saved]) return saved;
  } catch {
    // ignore
  }
  const typ = Object.keys(files).find((k) => k.endsWith('.typ'));
  return typ ?? Object.keys(files)[0] ?? 'main.typ';
}

export function saveActivePath(filePath: string): void {
  try {
    localStorage.setItem(ACTIVE_KEY, filePath);
  } catch {
    // ignore
  }
}

export function loadSettings(): MobileSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (!raw) return { ...DEFAULT_SETTINGS };
    const parsed = JSON.parse(raw) as Partial<MobileSettings>;
    return { ...DEFAULT_SETTINGS, ...parsed };
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

export function saveSettings(settings: MobileSettings): void {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
  } catch {
    // ignore
  }
}

export function sortFilePaths(paths: string[]): string[] {
  return [...paths].sort((a, b) => {
    const aTyp = a.endsWith('.typ') ? 0 : 1;
    const bTyp = b.endsWith('.typ') ? 0 : 1;
    if (aTyp !== bTyp) return aTyp - bTyp;
    return a.localeCompare(b, 'ja');
  });
}

const BINARY_EXT_RE = /\.(png|jpe?g|gif|webp|bmp|pdf|ttf|otf|woff2?)$/i;

export function isBinaryFilePath(filePath: string): boolean {
  return BINARY_EXT_RE.test(filePath);
}

export function stripLeadingFolder(relativePath: string): string {
  const normalized = normalizePath(relativePath);
  const slash = normalized.indexOf('/');
  if (slash === -1) return normalized;
  return normalized.slice(slash + 1) || normalized;
}

export function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

export function base64ToUint8Array(base64: string): Uint8Array {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

