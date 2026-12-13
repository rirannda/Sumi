export interface ThemePalette {
  name: string;
  dark: boolean;
  window: string;
  surface: string;
  side: string;
  base: string;
  alt: string;
  canvas: string;
  border: string;
  inputBorder: string;
  button: string;
  hover: string;
  pressed: string;
  accent: string;
  accentHover: string;
  accentText: string;
  highlight: string;
  highlightText: string;
  text: string;
  sub: string;
  disabled: string;
  section: string;
  brand: string;
  errorBg: string;
  errorFg: string;
  gutterActive: string;
  gutterText: string;
  syntaxKeyword: string;
  syntaxFunc: string;
  syntaxString: string;
  syntaxMath: string;
  syntaxHeading: string;
  syntaxComment: string;
  syntaxMarkup: string;
}

export const PAPERS: Record<string, string> = {
  '墨': '#131816',
  '生成り': '#fffef9',
  '白': '#ffffff',
  '薄緑': '#f6faf0',
};

export const DEFAULT_THEME = '墨 (Zen)';
export const DEFAULT_PAPER = '白';

export const THEMES: Record<string, ThemePalette> = {
  '墨 (Zen)': {
    name: '墨 (Zen)',
    dark: true,
    window: '#171d1b',
    surface: '#1b221f',
    side: '#141917',
    base: '#131816',
    alt: '#1e2623',
    canvas: '#0e1210',
    border: '#242e2a',
    inputBorder: '#2d3934',
    button: '#1f2824',
    hover: '#26322d',
    pressed: '#2f3e37',
    accent: '#8fbc9f',
    accentHover: '#a1ccb0',
    accentText: '#0f1c15',
    highlight: '#2d4b3f',
    highlightText: '#eef7f1',
    text: '#dde5df',
    sub: '#86968c',
    disabled: '#606e66',
    section: '#cfdcd3',
    brand: '#a8ceb6',
    errorBg: '#2b1f1c',
    errorFg: '#eab9a3',
    gutterActive: '#9ec7ad',
    gutterText: '#65756c',
    syntaxKeyword: '#8fbc9f',
    syntaxFunc: '#a8ceb6',
    syntaxString: '#d9c598',
    syntaxMath: '#96c2d6',
    syntaxHeading: '#e5d4a1',
    syntaxComment: '#687a70',
    syntaxMarkup: '#d6a593',
  },
  '深苔 (Classic)': {
    name: '深苔 (Classic)',
    dark: true,
    window: '#202925',
    surface: '#26312b',
    side: '#1d2521',
    base: '#19211f',
    alt: '#28332d',
    canvas: '#101513',
    border: '#34423a',
    inputBorder: '#425247',
    button: '#2c3831',
    hover: '#37473d',
    pressed: '#44584b',
    accent: '#a2cdb1',
    accentHover: '#b4ddc1',
    accentText: '#12251a',
    highlight: '#395d4e',
    highlightText: '#f6fff6',
    text: '#e4eae4',
    sub: '#9fb0a3',
    disabled: '#7c8a80',
    section: '#dbe8dc',
    brand: '#b7dfc4',
    errorBg: '#332722',
    errorFg: '#f0c4af',
    gutterActive: '#b6dfc4',
    gutterText: '#85968b',
    syntaxKeyword: '#a2cdb1',
    syntaxFunc: '#b7dfc4',
    syntaxString: '#e3ce9d',
    syntaxMath: '#9ccbe0',
    syntaxHeading: '#eddbab',
    syntaxComment: '#7b8f82',
    syntaxMarkup: '#e0b09e',
  },
  '藍墨 (Indigo)': {
    name: '藍墨 (Indigo)',
    dark: true,
    window: '#151921',
    surface: '#1a202a',
    side: '#12161d',
    base: '#11151c',
    alt: '#1e2531',
    canvas: '#0c0f14',
    border: '#232b38',
    inputBorder: '#2d3747',
    button: '#1e2530',
    hover: '#26303f',
    pressed: '#303c4f',
    accent: '#8fb4d4',
    accentHover: '#a3c4e0',
    accentText: '#0f1722',
    highlight: '#2d445c',
    highlightText: '#eef5fc',
    text: '#dce2ec',
    sub: '#8692a5',
    disabled: '#5f6a7c',
    section: '#cfd8e6',
    brand: '#a8c7e2',
    errorBg: '#2c1e22',
    errorFg: '#efb4bc',
    gutterActive: '#9ec0de',
    gutterText: '#637085',
    syntaxKeyword: '#8fb4d4',
    syntaxFunc: '#a8c7e2',
    syntaxString: '#d9c698',
    syntaxMath: '#8fd1c4',
    syntaxHeading: '#e5d4a1',
    syntaxComment: '#637085',
    syntaxMarkup: '#e0a4b0',
  },
  '和紙 (Light)': {
    name: '和紙 (Light)',
    dark: false,
    window: '#f3f0e8',
    surface: '#ece8de',
    side: '#e8e3d8',
    base: '#faf8f2',
    alt: '#ebe6db',
    canvas: '#dfd9cc',
    border: '#d6cfc0',
    inputBorder: '#c9c1b0',
    button: '#e5e0d4',
    hover: '#dbd5c7',
    pressed: '#cfc8b8',
    accent: '#3b6956',
    accentHover: '#487c67',
    accentText: '#f8fbf9',
    highlight: '#cde0d5',
    highlightText: '#1b2b23',
    text: '#2a322d',
    sub: '#6b766e',
    disabled: '#9aa39c',
    section: '#2c3831',
    brand: '#2f5746',
    errorBg: '#f5e3de',
    errorFg: '#8a3827',
    gutterActive: '#3b6956',
    gutterText: '#8d968f',
    syntaxKeyword: '#2f664d',
    syntaxFunc: '#2d5a73',
    syntaxString: '#8c5d23',
    syntaxMath: '#29657a',
    syntaxHeading: '#7a4b1e',
    syntaxComment: '#858f87',
    syntaxMarkup: '#8a3d33',
  },
};

export function getTheme(name?: string): ThemePalette {
  return THEMES[name || DEFAULT_THEME] ?? THEMES[DEFAULT_THEME];
}

export function applyThemeToDocument(themeName: string, paperName: string): ThemePalette {
  const t = getTheme(themeName);
  const root = document.documentElement;
  root.dataset.theme = t.dark ? 'dark' : 'light';

  const vars: Record<string, string> = {
    '--bg-window': t.window,
    '--bg-surface': t.surface,
    '--bg-side': t.side,
    '--bg-base': t.base,
    '--bg-alt': t.alt,
    '--bg-canvas': t.canvas,
    '--border': t.border,
    '--input-border': t.inputBorder,
    '--bg-button': t.button,
    '--bg-hover': t.hover,
    '--bg-pressed': t.pressed,
    '--accent': t.accent,
    '--accent-hover': t.accentHover,
    '--accent-text': t.accentText,
    '--highlight': t.highlight,
    '--highlight-text': t.highlightText,
    '--text': t.text,
    '--text-sub': t.sub,
    '--text-disabled': t.disabled,
    '--text-section': t.section,
    '--brand': t.brand,
    '--error-bg': t.errorBg,
    '--error-fg': t.errorFg,
    '--gutter-active': t.gutterActive,
    '--gutter-text': t.gutterText,
    '--syntax-keyword': t.syntaxKeyword,
    '--syntax-func': t.syntaxFunc,
    '--syntax-string': t.syntaxString,
    '--syntax-math': t.syntaxMath,
    '--syntax-heading': t.syntaxHeading,
    '--syntax-comment': t.syntaxComment,
    '--syntax-markup': t.syntaxMarkup,
    '--paper-bg': PAPERS[paperName] ?? PAPERS[DEFAULT_PAPER],
  };

  for (const [k, v] of Object.entries(vars)) {
    root.style.setProperty(k, v);
  }

  const metaTheme = document.querySelector('meta[name="theme-color"]');
  if (metaTheme) {
    metaTheme.setAttribute('content', t.surface);
  }

  // Sync Android status bar if running inside Capacitor
  import('@capacitor/core')
    .then(async ({ Capacitor }) => {
      if (!Capacitor.isNativePlatform()) return;
      const { StatusBar, Style } = await import('@capacitor/status-bar');
      await StatusBar.setBackgroundColor({ color: t.surface });
      await StatusBar.setStyle({ style: t.dark ? Style.Dark : Style.Light });
    })
    .catch(() => {
      // Ignore in web preview
    });

  return t;
}
