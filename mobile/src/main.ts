import './styles.css';
import {
  applyPairOrWrap,
  highlightTypst,
  insertAtCursor,
  UndoStack,
} from './editorUtils';
import { exportBinaryFile, exportTextFile } from './exportUtils';
import { pickNativeFolder, supportsNativeFolderPicker } from './folderPicker';
import {
  computeInsertion,
  formatExample,
  makeMatrixFormula,
  MATH_CATEGORIES,
  type Formula,
} from './mathPalette';
import { SketchModal } from './sketchModal';
import {
  arrayBufferToBase64,
  createDefaultFiles,
  FALLBACK_LANDSCAPE_SVG,
  isBinaryFilePath,
  loadActivePath,
  loadFiles,
  loadSettings,
  normalizePath,
  saveActivePath,
  saveFiles,
  saveSettings,
  sortFilePaths,
  stripLeadingFolder,
  type MobileSettings,
  type ProjectFile,
} from './storage';
import { applyThemeToDocument, PAPERS, THEMES } from './themes';
import { typstEngine } from './typstEngine';

type ViewMode = 'editor' | 'preview' | 'split';

class SumiMobileApp {
  private files: Record<string, ProjectFile> = {};
  private activePath = 'main.typ';
  private settings: MobileSettings;
  private mode: ViewMode = 'editor';
  private zoom = 1;
  private undoStack = new UndoStack('');
  private compileTimer: number | null = null;
  private compileSeq = 0;
  private lastGoodSvg = '';
  private activeMathCategory = Object.keys(MATH_CATEGORIES)[0];
  private toastTimer: number | null = null;

  private workspace = document.getElementById('workspace')!;
  private editorContainer = document.getElementById('editor-container')!;
  private lineGutter = document.getElementById('line-gutter')!;
  private editorHighlight = document.getElementById('editor-highlight')!;
  private sourceEditor = document.getElementById('source-editor') as HTMLTextAreaElement;
  private activeFilenameEl = document.getElementById('active-filename')!;
  private compileStatusEl = document.getElementById('compile-status')!;
  private previewStage = document.getElementById('preview-stage')!;
  private errorPanel = document.getElementById('error-panel')!;
  private errorMessage = document.getElementById('error-message')!;
  private fileDrawerBackdrop = document.getElementById('file-drawer-backdrop')!;
  private fileListEl = document.getElementById('file-list')!;
  private mathModal = document.getElementById('math-modal')!;
  private mathTabs = document.getElementById('math-tabs')!;
  private mathGrid = document.getElementById('math-grid')!;
  private mathMatrixBar = document.getElementById('math-matrix-bar')!;
  private mathWrapDollar = document.getElementById('math-wrap-dollar') as HTMLInputElement;
  private settingsModal = document.getElementById('settings-modal')!;
  private toastEl = document.getElementById('toast')!;
  private sketchModal = new SketchModal();

  constructor() {
    this.settings = loadSettings();
  }

  async init(): Promise<void> {
    this.applySettings();

    const loaded = loadFiles();
    if (loaded) {
      this.files = loaded;
    } else {
      const landscape = await this.fetchExampleLandscape();
      this.files = createDefaultFiles(landscape);
      saveFiles(this.files);
    }

    this.activePath = loadActivePath(this.files);
    this.bindEvents();
    this.renderMathTabs();
    this.renderMathGrid();
    this.renderSettingsUI();
    this.openFile(this.activePath);
    this.renderFileList();
    this.scheduleCompile(120);
  }

  private async fetchExampleLandscape(): Promise<string> {
    try {
      const res = await fetch('./example/landscape.svg');
      if (res.ok) return await res.text();
    } catch {
      // fallback
    }
    return FALLBACK_LANDSCAPE_SVG;
  }

  private applySettings(): void {
    applyThemeToDocument(this.settings.theme, this.settings.paper);
    document.documentElement.style.setProperty(
      '--editor-font-size',
      `${this.settings.fontSize}px`,
    );
    this.lineGutter.classList.toggle('hidden', !this.settings.lineNumbers);
    this.editorContainer.classList.toggle('nowrap', !this.settings.wordWrap);
    saveSettings(this.settings);
  }

  private showToast(msg: string): void {
    this.toastEl.textContent = msg;
    this.toastEl.classList.remove('hidden');
    if (this.toastTimer !== null) window.clearTimeout(this.toastTimer);
    this.toastTimer = window.setTimeout(() => {
      this.toastEl.classList.add('hidden');
    }, 2200);
  }

  private openFile(filePath: string): void {
    const file = this.files[filePath];
    if (!file) return;
    if (file.encoding === 'base64') {
      if (window.confirm(`「${filePath}」は画像/バイナリファイルです。現在の原稿に #image("${filePath}", width: 80%) を挿入しますか？`)) {
        const snippet = `\n#image("${filePath}", width: 80%)\n`;
        const res = insertAtCursor(
          this.sourceEditor.value,
          this.sourceEditor.selectionStart,
          this.sourceEditor.selectionEnd,
          snippet,
        );
        this.commitEditorChange(res.value, res.selectionStart, res.selectionEnd);
        this.showToast(`画像を挿入しました (${filePath})`);
      }
      return;
    }
    this.activePath = filePath;
    saveActivePath(filePath);
    this.activeFilenameEl.textContent = filePath;
    this.sourceEditor.value = file.content;
    this.undoStack.reset(file.content);
    this.updateEditorDecorations();
    this.renderFileList();
    if (filePath.endsWith('.typ')) {
      this.scheduleCompile(80);
    }
  }

  private updateEditorDecorations(): void {
    const text = this.sourceEditor.value;
    this.editorHighlight.innerHTML = highlightTypst(text);
    const count = text.split('\n').length;
    const nums: string[] = [];
    for (let i = 1; i <= count; i++) nums.push(String(i));
    this.lineGutter.textContent = nums.join('\n');
    this.syncScroll();
  }

  private syncScroll(): void {
    this.editorHighlight.scrollTop = this.sourceEditor.scrollTop;
    this.editorHighlight.scrollLeft = this.sourceEditor.scrollLeft;
    this.lineGutter.scrollTop = this.sourceEditor.scrollTop;
  }

  private commitEditorChange(newValue: string, selStart?: number, selEnd?: number): void {
    this.sourceEditor.value = newValue;
    if (selStart !== undefined) {
      this.sourceEditor.selectionStart = selStart;
      this.sourceEditor.selectionEnd = selEnd ?? selStart;
    }
    this.undoStack.push(newValue);
    this.onSourceModified();
  }

  private onSourceModified(): void {
    const file = this.files[this.activePath];
    if (file) {
      file.content = this.sourceEditor.value;
      file.updatedAt = Date.now();
      saveFiles(this.files);
    }
    this.updateEditorDecorations();
    this.scheduleCompile(this.settings.previewDelay);
  }

  private getCompileTarget(): string {
    if (this.activePath.endsWith('.typ') && this.files[this.activePath]) {
      return this.activePath;
    }
    if (this.files['main.typ']) return 'main.typ';
    return Object.keys(this.files).find((k) => k.endsWith('.typ')) ?? this.activePath;
  }

  private scheduleCompile(delayMs: number): void {
    if (this.compileTimer !== null) {
      window.clearTimeout(this.compileTimer);
    }
    this.compileTimer = window.setTimeout(() => {
      void this.compileNow();
    }, delayMs);
  }

  private async compileNow(): Promise<void> {
    const seq = ++this.compileSeq;
    const target = this.getCompileTarget();
    if (!target || !this.files[target]) return;

    this.compileStatusEl.textContent = '組版中…';
    this.compileStatusEl.classList.remove('error');

    const res = await typstEngine.compileSvg(target, this.files);
    if (seq !== this.compileSeq) return;

    if (res.ok && res.svg) {
      this.lastGoodSvg = res.svg;
      this.previewStage.innerHTML = res.svg;
      this.applyZoom();
      this.errorPanel.classList.add('hidden');
      this.compileStatusEl.textContent = `${target} ・ ${res.durationMs}ms`;
      this.compileStatusEl.classList.remove('error');
    } else {
      this.compileStatusEl.textContent = 'エラーあり';
      this.compileStatusEl.classList.add('error');
      this.errorMessage.textContent = res.error || '組版エラーが発生しました。';
      this.errorPanel.classList.remove('hidden');
      if (this.lastGoodSvg) {
        this.previewStage.innerHTML = this.lastGoodSvg;
        this.applyZoom();
      }
    }
  }

  private applyZoom(): void {
    const svgs = this.previewStage.querySelectorAll<SVGElement>('svg');
    svgs.forEach((svg) => {
      svg.style.width = `${Math.round(this.zoom * 100)}%`;
      svg.style.maxWidth = this.zoom <= 1 ? '720px' : 'none';
    });
  }

  private setMode(mode: ViewMode): void {
    this.mode = mode;
    this.workspace.dataset.mode = mode;
    document.querySelectorAll<HTMLButtonElement>('.bottom-nav .nav-tab').forEach((tab) => {
      tab.classList.toggle('active', tab.dataset.mode === mode);
    });
    if (mode !== 'editor') {
      void this.compileNow();
    }
  }

  private renderFileList(): void {
    const paths = sortFilePaths(Object.keys(this.files));
    this.fileListEl.innerHTML = '';

    for (const filePath of paths) {
      const li = document.createElement('li');
      li.className = `file-item${filePath === this.activePath ? ' active' : ''}`;

      const nameBtn = document.createElement('button');
      nameBtn.type = 'button';
      nameBtn.className = 'file-item-name';
      nameBtn.textContent = filePath;
      nameBtn.addEventListener('click', () => {
        this.openFile(filePath);
        this.fileDrawerBackdrop.classList.add('hidden');
      });

      const actions = document.createElement('div');
      actions.className = 'file-item-actions';

      const renameBtn = document.createElement('button');
      renameBtn.type = 'button';
      renameBtn.className = 'file-mini-btn';
      renameBtn.title = '名前変更';
      renameBtn.textContent = '✎';
      renameBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        this.renameFile(filePath);
      });

      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'file-mini-btn';
      delBtn.title = '削除';
      delBtn.textContent = '🗑';
      delBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        this.deleteFile(filePath);
      });

      actions.append(renameBtn, delBtn);
      li.append(nameBtn, actions);
      this.fileListEl.appendChild(li);
    }
  }

  private createNewFile(): void {
    const raw = window.prompt('新規ファイル名（例: note.typ）', 'note.typ');
    if (!raw) return;
    let normalized = normalizePath(raw);
    if (!normalized) return;
    if (!normalized.includes('.')) normalized += '.typ';
    if (this.files[normalized]) {
      this.showToast('同名のファイルが既にあります');
      return;
    }
    this.files[normalized] = {
      path: normalized,
      content: normalized.endsWith('.typ')
        ? `= ${normalized.replace(/\.typ$/, '')}\n\n`
        : '',
      updatedAt: Date.now(),
    };
    saveFiles(this.files);
    this.openFile(normalized);
    this.fileDrawerBackdrop.classList.add('hidden');
    this.showToast(`${normalized} を作成しました`);
  }

  private renameFile(oldPath: string): void {
    const raw = window.prompt('新しいファイル名', oldPath);
    if (!raw) return;
    const next = normalizePath(raw);
    if (!next || next === oldPath) return;
    if (this.files[next]) {
      this.showToast('同名のファイルが既にあります');
      return;
    }
    const entry = this.files[oldPath];
    delete this.files[oldPath];
    this.files[next] = { ...entry, path: next, updatedAt: Date.now() };
    saveFiles(this.files);
    if (this.activePath === oldPath) {
      this.openFile(next);
    } else {
      this.renderFileList();
    }
    this.showToast(`${next} に変更しました`);
  }

  private deleteFile(filePath: string): void {
    if (Object.keys(this.files).length <= 1) {
      this.showToast('最後のファイルは削除できません');
      return;
    }
    if (!window.confirm(`「${filePath}」を削除しますか？`)) return;
    delete this.files[filePath];
    saveFiles(this.files);
    if (this.activePath === filePath) {
      const next = sortFilePaths(Object.keys(this.files))[0];
      this.openFile(next);
    } else {
      this.renderFileList();
    }
    this.showToast('削除しました');
  }

  private insertMathFormula(formula: Formula): void {
    const el = this.sourceEditor;
    const start = el.selectionStart;
    const end = el.selectionEnd;
    const selected = el.value.slice(start, end);
    const before = el.value.slice(0, start);
    const afterBase = /[a-zA-Z0-9)\]}]$/.test(before);
    const { text, caretOffset } = computeInsertion(formula, selected, afterBase);

    const wrap = this.mathWrapDollar.checked;
    const snippet = wrap ? `$${text}$` : text;
    const offset = wrap ? caretOffset + 1 : caretOffset;
    const res = insertAtCursor(el.value, start, end, snippet, offset);
    this.commitEditorChange(res.value, res.selectionStart, res.selectionEnd);
    this.mathModal.classList.add('hidden');
    el.focus();
  }

  private renderMathTabs(): void {
    this.mathTabs.innerHTML = '';
    for (const cat of Object.keys(MATH_CATEGORIES)) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `math-tab${cat === this.activeMathCategory ? ' active' : ''}`;
      btn.textContent = cat;
      btn.addEventListener('click', () => {
        this.activeMathCategory = cat;
        this.renderMathTabs();
        this.renderMathGrid();
      });
      this.mathTabs.appendChild(btn);
    }
  }

  private renderMathGrid(): void {
    const list = MATH_CATEGORIES[this.activeMathCategory] ?? [];
    this.mathGrid.innerHTML = '';
    for (const formula of list) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'math-btn';
      btn.title = `${formula.name}\n${formatExample(formula.pattern)}`;
      btn.innerHTML = `
        <span class="math-btn-label">${formula.label}</span>
        <span class="math-btn-name">${formula.name}</span>
      `;
      btn.addEventListener('click', () => this.insertMathFormula(formula));
      this.mathGrid.appendChild(btn);
    }
    this.mathMatrixBar.classList.toggle('hidden', this.activeMathCategory !== 'ベクトル・行列');
  }

  private renderSettingsUI(): void {
    const themeGrid = document.getElementById('theme-grid')!;
    themeGrid.innerHTML = '';
    for (const theme of Object.values(THEMES)) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `theme-card${theme.name === this.settings.theme ? ' active' : ''}`;
      btn.innerHTML = `
        <span class="theme-swatch" style="background:${theme.window};box-shadow:inset 0 0 0 4px ${theme.accent}"></span>
        <span>${theme.name}</span>
      `;
      btn.addEventListener('click', () => {
        this.settings.theme = theme.name;
        this.applySettings();
        this.renderSettingsUI();
      });
      themeGrid.appendChild(btn);
    }

    const paperRow = document.getElementById('paper-row')!;
    paperRow.innerHTML = '';
    for (const [label, color] of Object.entries(PAPERS)) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `paper-chip${label === this.settings.paper ? ' active' : ''}`;
      btn.innerHTML = `
        <span class="paper-dot" style="background:${color}"></span>
        <span>${label}</span>
      `;
      btn.addEventListener('click', () => {
        this.settings.paper = label;
        this.applySettings();
        this.renderSettingsUI();
      });
      paperRow.appendChild(btn);
    }

    const fontSlider = document.getElementById('setting-font-size') as HTMLInputElement;
    const fontValue = document.getElementById('font-size-value')!;
    fontSlider.value = String(this.settings.fontSize);
    fontValue.textContent = String(this.settings.fontSize);

    const delaySlider = document.getElementById('setting-delay') as HTMLInputElement;
    const delayValue = document.getElementById('delay-value')!;
    delaySlider.value = String(this.settings.previewDelay);
    delayValue.textContent = String(this.settings.previewDelay);

    (document.getElementById('setting-line-numbers') as HTMLInputElement).checked =
      this.settings.lineNumbers;
    (document.getElementById('setting-word-wrap') as HTMLInputElement).checked =
      this.settings.wordWrap;
    (document.getElementById('setting-auto-close') as HTMLInputElement).checked =
      this.settings.autoClose;
  }

  private async handleExportPdf(): Promise<void> {
    const target = this.getCompileTarget();
    try {
      this.showToast('PDF を生成中…');
      const pdfBytes = await typstEngine.compilePdf(target, this.files);
      const outName = target.replace(/\.typ$/i, '') + '.pdf';
      await exportBinaryFile(outName, pdfBytes, 'application/pdf');
      this.showToast(`${outName} を書き出しました`);
    } catch (err) {
      this.showToast(`PDF 書き出し失敗: ${err instanceof Error ? err.message : String(err)}`);
    }
  }

  private async handleExportSource(): Promise<void> {
    const file = this.files[this.activePath];
    if (!file) return;
    try {
      const base = file.path.split('/').pop() || 'document.typ';
      await exportTextFile(base, file.content);
      this.showToast(`${base} を書き出しました`);
    } catch (err) {
      this.showToast(`書き出し失敗: ${err instanceof Error ? err.message : String(err)}`);
    }
  }

  private openSketch(): void {
    this.sketchModal.open((svg) => {
      const stamp = new Date()
        .toISOString()
        .replace(/[-:T]/g, '')
        .slice(0, 14);
      const sketchPath = `assets/sketch-${stamp}.svg`;
      this.files[sketchPath] = {
        path: sketchPath,
        content: svg,
        updatedAt: Date.now(),
      };
      saveFiles(this.files);
      this.renderFileList();

      const snippet = `\n#image("${sketchPath}", width: 80%)\n`;
      const res = insertAtCursor(
        this.sourceEditor.value,
        this.sourceEditor.selectionStart,
        this.sourceEditor.selectionEnd,
        snippet,
      );
      this.commitEditorChange(res.value, res.selectionStart, res.selectionEnd);
      this.showToast(`手書き図を挿入しました (${sketchPath})`);
    });
  }

  private async importLocalFiles(fileList: FileList | null, fromFolder: boolean): Promise<void> {
    if (!fileList || fileList.length === 0) return;

    const nextFiles: Record<string, ProjectFile> = fromFolder ? {} : { ...this.files };
    const importedPaths: string[] = [];
    const now = Date.now();

    for (const file of Array.from(fileList)) {
      const rel =
        fromFolder && file.webkitRelativePath
          ? stripLeadingFolder(file.webkitRelativePath)
          : normalizePath(file.name);
      if (!rel || rel.startsWith('.git/') || rel.includes('/.git/')) continue;

      const isBin = isBinaryFilePath(rel);
      const targetPath =
        !fromFolder && isBin && !rel.includes('/') ? `assets/${rel}` : rel;

      if (isBin) {
        const buf = await file.arrayBuffer();
        nextFiles[targetPath] = {
          path: targetPath,
          content: arrayBufferToBase64(buf),
          updatedAt: now,
          encoding: 'base64',
        };
      } else {
        const text = await file.text();
        nextFiles[targetPath] = {
          path: targetPath,
          content: text,
          updatedAt: now,
          encoding: 'utf8',
        };
      }
      importedPaths.push(targetPath);
    }

    if (importedPaths.length === 0) {
      this.showToast('読み込めるファイルがありませんでした');
      return;
    }

    this.files = nextFiles;
    saveFiles(this.files);
    this.renderFileList();

    const firstTyp =
      importedPaths.find((p) => p === 'main.typ') ??
      importedPaths.find((p) => p.endsWith('.typ')) ??
      importedPaths.find((p) => !isBinaryFilePath(p));

    if (firstTyp) {
      this.openFile(firstTyp);
    } else {
      this.scheduleCompile(120);
    }

    this.fileDrawerBackdrop.classList.add('hidden');
    this.showToast(
      importedPaths.length === 1
        ? `${importedPaths[0]} を開きました`
        : `${importedPaths.length} 件のファイルを読み込みました`,
    );
  }

  private async openNativeFolder(): Promise<void> {
    try {
      const res = await pickNativeFolder();
      if (res.canceled) return;
      const picked = res.files ?? [];
      if (picked.length === 0) {
        this.showToast('フォルダー内に読み込めるファイルがありませんでした');
        return;
      }

      const nextFiles: Record<string, ProjectFile> = {};
      const now = Date.now();
      const importedPaths: string[] = [];

      for (const item of picked) {
        const normalized = normalizePath(item.path);
        if (!normalized) continue;
        nextFiles[normalized] = {
          path: normalized,
          content: item.content,
          updatedAt: now,
          encoding: item.encoding,
        };
        importedPaths.push(normalized);
      }

      this.files = nextFiles;
      saveFiles(this.files);
      this.renderFileList();

      const firstTyp =
        importedPaths.find((p) => p === 'main.typ') ??
        importedPaths.find((p) => p.endsWith('.typ')) ??
        importedPaths.find((p) => !isBinaryFilePath(p));

      if (firstTyp) {
        this.openFile(firstTyp);
      } else {
        this.scheduleCompile(120);
      }

      this.fileDrawerBackdrop.classList.add('hidden');
      this.showToast(
        `${res.folderName || 'フォルダー'}（${importedPaths.length} 件）を開きました`,
      );
    } catch (err) {
      this.showToast(
        `フォルダーを開けませんでした: ${err instanceof Error ? err.message : String(err)}`,
      );
    }
  }

  private bindEvents(): void {
    const inputOpenFiles = document.getElementById('input-open-files') as HTMLInputElement;
    const inputOpenFolder = document.getElementById('input-open-folder') as HTMLInputElement;

    document.getElementById('btn-open-local')!.addEventListener('click', () => {
      inputOpenFiles.value = '';
      inputOpenFiles.click();
    });

    document.getElementById('btn-open-folder')!.addEventListener('click', () => {
      if (supportsNativeFolderPicker()) {
        void this.openNativeFolder();
      } else {
        inputOpenFolder.value = '';
        inputOpenFolder.click();
      }
    });

    inputOpenFiles.addEventListener('change', () => {
      void this.importLocalFiles(inputOpenFiles.files, false);
    });

    inputOpenFolder.addEventListener('change', () => {
      void this.importLocalFiles(inputOpenFolder.files, true);
    });
    // Editor input & scroll
    this.sourceEditor.addEventListener('input', () => {
      this.undoStack.push(this.sourceEditor.value);
      this.onSourceModified();
    });

    this.sourceEditor.addEventListener('scroll', () => this.syncScroll());

    this.sourceEditor.addEventListener('keydown', (e) => {
      if (e.key === 'Tab') {
        e.preventDefault();
        const res = insertAtCursor(
          this.sourceEditor.value,
          this.sourceEditor.selectionStart,
          this.sourceEditor.selectionEnd,
          '  ',
        );
        this.commitEditorChange(res.value, res.selectionStart, res.selectionEnd);
        return;
      }

      if (this.settings.autoClose && !e.ctrlKey && !e.metaKey && !e.altKey) {
        const res = applyPairOrWrap(
          this.sourceEditor.value,
          this.sourceEditor.selectionStart,
          this.sourceEditor.selectionEnd,
          e.key,
        );
        if (res) {
          e.preventDefault();
          this.commitEditorChange(res.value, res.selectionStart, res.selectionEnd);
        }
      }
    });

    // Quick bar
    document.getElementById('quick-bar')!.addEventListener('click', (e) => {
      const btn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-insert]');
      if (!btn) return;
      const snippet = btn.dataset.insert!;
      const caret = btn.dataset.caret ? Number(btn.dataset.caret) : snippet.length;
      const res = insertAtCursor(
        this.sourceEditor.value,
        this.sourceEditor.selectionStart,
        this.sourceEditor.selectionEnd,
        snippet,
        caret,
      );
      this.commitEditorChange(res.value, res.selectionStart, res.selectionEnd);
      this.sourceEditor.focus();
    });

    document.getElementById('btn-undo')!.addEventListener('click', () => {
      const prev = this.undoStack.undo();
      if (prev !== null) {
        this.sourceEditor.value = prev;
        this.onSourceModified();
      }
    });

    document.getElementById('btn-redo')!.addEventListener('click', () => {
      const next = this.undoStack.redo();
      if (next !== null) {
        this.sourceEditor.value = next;
        this.onSourceModified();
      }
    });

    document.getElementById('btn-open-math')!.addEventListener('click', () => {
      this.mathModal.classList.remove('hidden');
    });

    document.getElementById('btn-open-sketch')!.addEventListener('click', () => {
      this.openSketch();
    });

    // Bottom tabs
    document.querySelectorAll<HTMLButtonElement>('.bottom-nav .nav-tab').forEach((tab) => {
      tab.addEventListener('click', () => {
        this.setMode(tab.dataset.mode as ViewMode);
      });
    });

    // Top bar
    document.getElementById('btn-files')!.addEventListener('click', () => {
      this.fileDrawerBackdrop.classList.remove('hidden');
    });
    document.getElementById('btn-close-drawer')!.addEventListener('click', () => {
      this.fileDrawerBackdrop.classList.add('hidden');
    });
    this.fileDrawerBackdrop.addEventListener('click', (e) => {
      if (e.target === this.fileDrawerBackdrop) {
        this.fileDrawerBackdrop.classList.add('hidden');
      }
    });

    document.getElementById('btn-compile')!.addEventListener('click', () => {
      void this.compileNow();
      this.showToast('再コンパイルしました');
    });

    document.getElementById('btn-export-pdf')!.addEventListener('click', () => {
      void this.handleExportPdf();
    });

    document.getElementById('btn-export-source')!.addEventListener('click', () => {
      void this.handleExportSource();
    });

    document.getElementById('btn-new-file')!.addEventListener('click', () => {
      this.createNewFile();
    });

    document.getElementById('btn-reset-sample')!.addEventListener('click', async () => {
      if (!window.confirm('Field Notes サンプルを復元しますか？現在のファイルは上書きされます。')) {
        return;
      }
      const landscape = await this.fetchExampleLandscape();
      this.files = createDefaultFiles(landscape);
      saveFiles(this.files);
      this.openFile('main.typ');
      this.fileDrawerBackdrop.classList.add('hidden');
      this.showToast('サンプルを復元しました');
    });

    // Preview zoom & errors
    document.getElementById('btn-zoom-in')!.addEventListener('click', () => {
      this.zoom = Math.min(2.2, Math.round((this.zoom + 0.15) * 100) / 100);
      this.applyZoom();
    });
    document.getElementById('btn-zoom-out')!.addEventListener('click', () => {
      this.zoom = Math.max(0.6, Math.round((this.zoom - 0.15) * 100) / 100);
      this.applyZoom();
    });
    document.getElementById('btn-zoom-fit')!.addEventListener('click', () => {
      this.zoom = 1;
      this.applyZoom();
    });
    document.getElementById('btn-close-error')!.addEventListener('click', () => {
      this.errorPanel.classList.add('hidden');
    });

    // Math modal
    document.getElementById('btn-close-math')!.addEventListener('click', () => {
      this.mathModal.classList.add('hidden');
    });
    this.mathModal.addEventListener('click', (e) => {
      if (e.target === this.mathModal) this.mathModal.classList.add('hidden');
    });
    document.getElementById('btn-insert-matrix')!.addEventListener('click', () => {
      const rows = Number((document.getElementById('matrix-rows') as HTMLInputElement).value);
      const cols = Number((document.getElementById('matrix-cols') as HTMLInputElement).value);
      this.insertMathFormula(makeMatrixFormula(rows, cols));
    });

    // Settings modal
    document.getElementById('btn-settings')!.addEventListener('click', () => {
      this.renderSettingsUI();
      this.settingsModal.classList.remove('hidden');
    });
    document.getElementById('btn-close-settings')!.addEventListener('click', () => {
      this.settingsModal.classList.add('hidden');
    });
    this.settingsModal.addEventListener('click', (e) => {
      if (e.target === this.settingsModal) this.settingsModal.classList.add('hidden');
    });

    document.getElementById('setting-font-size')!.addEventListener('input', (e) => {
      this.settings.fontSize = Number((e.target as HTMLInputElement).value);
      document.getElementById('font-size-value')!.textContent = String(this.settings.fontSize);
      this.applySettings();
    });

    document.getElementById('setting-delay')!.addEventListener('input', (e) => {
      this.settings.previewDelay = Number((e.target as HTMLInputElement).value);
      document.getElementById('delay-value')!.textContent = String(this.settings.previewDelay);
      this.applySettings();
    });

    document.getElementById('setting-line-numbers')!.addEventListener('change', (e) => {
      this.settings.lineNumbers = (e.target as HTMLInputElement).checked;
      this.applySettings();
    });

    document.getElementById('setting-word-wrap')!.addEventListener('change', (e) => {
      this.settings.wordWrap = (e.target as HTMLInputElement).checked;
      this.applySettings();
    });

    document.getElementById('setting-auto-close')!.addEventListener('change', (e) => {
      this.settings.autoClose = (e.target as HTMLInputElement).checked;
      this.applySettings();
    });
  }
}

const app = new SumiMobileApp();
void app.init();
