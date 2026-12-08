import { $typst, TypstSnippet } from '@myriaddreamin/typst.ts/dist/esm/contrib/snippet.mjs';
import { base64ToUint8Array, type ProjectFile } from './storage';

const encoder = new TextEncoder();

const REMOTE_MATH_FONTS = [
  'https://cdn.jsdelivr.net/gh/typst/typst-assets@v0.13.1/files/fonts/NewCMMath-Regular.otf',
  'https://cdn.jsdelivr.net/gh/typst/typst-assets@v0.13.1/files/fonts/LibertinusSerif-Regular.otf',
];

export interface CompileResult {
  ok: boolean;
  svg?: string;
  error?: string;
  durationMs: number;
}

async function fetchFontBytes(url: string, timeoutMs: number): Promise<Uint8Array | null> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, { signal: controller.signal });
    if (!res.ok) return null;
    const buf = await res.arrayBuffer();
    if (buf.byteLength < 1024) return null;
    return new Uint8Array(buf);
  } catch {
    return null;
  } finally {
    window.clearTimeout(timer);
  }
}

class TypstEngine {
  private initPromise: Promise<void> | null = null;
  private queue: Promise<unknown> = Promise.resolve();

  private async ensureInit(): Promise<void> {
    if (this.initPromise) return this.initPromise;
    this.initPromise = this.doInit();
    return this.initPromise;
  }

  private async doInit(): Promise<void> {
    $typst.setCompilerInitOptions({
      getModule: () => './wasm/typst_ts_web_compiler_bg.wasm',
    });
    $typst.setRendererInitOptions({
      getModule: () => './wasm/typst_ts_renderer_bg.wasm',
    });

    const fontBuffers: Uint8Array[] = [];

    // 1. Load bundled local fonts (always available offline in APK)
    const bundledUrls = await this.loadBundledFontUrls();
    const localResults = await Promise.all(
      bundledUrls.map((url) => fetchFontBytes(url, 8000)),
    );
    for (const bytes of localResults) {
      if (bytes) fontBuffers.push(bytes);
    }

    // 2. Optionally load standard Typst math/serif fonts when online (best-effort)
    const remoteResults = await Promise.all(
      REMOTE_MATH_FONTS.map((url) => fetchFontBytes(url, 3000)),
    );
    for (const bytes of remoteResults) {
      if (bytes) fontBuffers.push(bytes);
    }

    $typst.use(
      TypstSnippet.disableDefaultFontAssets(),
      TypstSnippet.preloadFonts(fontBuffers),
    );
  }

  private async loadBundledFontUrls(): Promise<string[]> {
    try {
      const res = await fetch('./fonts/manifest.json');
      if (!res.ok) return [];
      const data = (await res.json()) as { fonts?: string[] };
      return Array.isArray(data.fonts) ? data.fonts : [];
    } catch {
      return [];
    }
  }

  private enqueue<T>(task: () => Promise<T>): Promise<T> {
    const next = this.queue.then(task, task);
    this.queue = next.catch(() => {});
    return next;
  }

  private async syncFiles(files: Record<string, ProjectFile>): Promise<void> {
    await $typst.resetShadow();
    for (const file of Object.values(files)) {
      const virtualPath = '/' + file.path.replace(/^\/+/, '');
      if (file.encoding === 'base64') {
        await $typst.mapShadow(virtualPath, base64ToUint8Array(file.content));
      } else if (file.path.endsWith('.typ')) {
        await $typst.addSource(virtualPath, file.content);
      } else {
        await $typst.mapShadow(virtualPath, encoder.encode(file.content));
      }
    }
  }

  async compileSvg(mainPath: string, files: Record<string, ProjectFile>): Promise<CompileResult> {
    return this.enqueue(async () => {
      const start = performance.now();
      try {
        await this.ensureInit();
        await this.syncFiles(files);
        const virtualMain = '/' + mainPath.replace(/^\/+/, '');
        const svg = await $typst.svg({ mainFilePath: virtualMain, root: '/' });
        return {
          ok: true,
          svg,
          durationMs: Math.round(performance.now() - start),
        };
      } catch (err) {
        return {
          ok: false,
          error: formatError(err),
          durationMs: Math.round(performance.now() - start),
        };
      }
    });
  }

  async compilePdf(mainPath: string, files: Record<string, ProjectFile>): Promise<Uint8Array> {
    return this.enqueue(async () => {
      await this.ensureInit();
      await this.syncFiles(files);
      const virtualMain = '/' + mainPath.replace(/^\/+/, '');
      const pdf = await $typst.pdf({ mainFilePath: virtualMain, root: '/' });
      if (!pdf) {
        throw new Error('PDF の生成に失敗しました。');
      }
      return new Uint8Array(pdf);
    });
  }
}

function formatError(err: unknown): string {
  let raw: string;
  if (typeof err === 'string') raw = err;
  else if (err instanceof Error) raw = err.message;
  else {
    try {
      raw = JSON.stringify(err, null, 2);
    } catch {
      raw = String(err);
    }
  }

  if (raw.includes('outside of project root')) {
    return `${raw}\n\n[ヒント] ../ などで現在のプロジェクトルートより上のファイルを参照しています。参照先を含む親フォルダーを「📁 フォルダーを開く」から読み込んでください。`;
  }
  return raw;
}

export const typstEngine = new TypstEngine();
