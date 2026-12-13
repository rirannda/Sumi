export type SketchTool = 'pen' | 'line' | 'arrow' | 'rect' | 'ellipse' | 'eraser';

export interface SketchPoint {
  x: number;
  y: number;
  p: number;
}

export interface SketchStroke {
  tool: Exclude<SketchTool, 'eraser'>;
  color: string;
  width: number;
  points: SketchPoint[];
}

const COLORS = [
  { name: '墨', value: '#1c2421' },
  { name: '深緑', value: '#2f5746' },
  { name: '朱', value: '#c44d3b' },
  { name: '藍', value: '#2c5282' },
  { name: '山吹', value: '#b7791f' },
  { name: '灰', value: '#64748b' },
];

function round1(n: number): number {
  return Math.round(n * 10) / 10;
}

function buildFreehandPath(points: SketchPoint[]): string {
  if (points.length === 0) return '';
  if (points.length === 1) {
    const p = points[0];
    return `M ${round1(p.x)} ${round1(p.y)} L ${round1(p.x + 0.1)} ${round1(p.y + 0.1)}`;
  }
  let d = `M ${round1(points[0].x)} ${round1(points[0].y)}`;
  for (let i = 1; i < points.length - 1; i++) {
    const midX = (points[i].x + points[i + 1].x) / 2;
    const midY = (points[i].y + points[i + 1].y) / 2;
    d += ` Q ${round1(points[i].x)} ${round1(points[i].y)} ${round1(midX)} ${round1(midY)}`;
  }
  const last = points[points.length - 1];
  d += ` L ${round1(last.x)} ${round1(last.y)}`;
  return d;
}

export function strokesToSvg(strokes: SketchStroke[], width: number, height: number): string {
  if (strokes.length === 0) {
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${Math.round(width)} ${Math.round(height)}"></svg>`;
  }

  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;

  for (const s of strokes) {
    for (const pt of s.points) {
      minX = Math.min(minX, pt.x - s.width * 2);
      minY = Math.min(minY, pt.y - s.width * 2);
      maxX = Math.max(maxX, pt.x + s.width * 2);
      maxY = Math.max(maxY, pt.y + s.width * 2);
    }
  }

  const pad = 16;
  const vx = Math.max(0, Math.floor(minX - pad));
  const vy = Math.max(0, Math.floor(minY - pad));
  const vw = Math.max(40, Math.ceil(maxX - vx + pad));
  const vh = Math.max(40, Math.ceil(maxY - vy + pad));

  const elements: string[] = [];

  for (const s of strokes) {
    if (s.points.length === 0) continue;
    const sw = round1(s.width);
    const start = s.points[0];
    const end = s.points[s.points.length - 1];

    if (s.tool === 'pen') {
      const avgP =
        s.points.reduce((acc, pt) => acc + (pt.p > 0 ? pt.p : 0.5), 0) / s.points.length;
      const penW = round1(Math.max(0.8, s.width * (0.65 + avgP * 0.7)));
      elements.push(
        `<path d="${buildFreehandPath(s.points)}" fill="none" stroke="${s.color}" stroke-width="${penW}" stroke-linecap="round" stroke-linejoin="round"/>`,
      );
    } else if (s.tool === 'line') {
      elements.push(
        `<line x1="${round1(start.x)}" y1="${round1(start.y)}" x2="${round1(end.x)}" y2="${round1(end.y)}" stroke="${s.color}" stroke-width="${sw}" stroke-linecap="round"/>`,
      );
    } else if (s.tool === 'arrow') {
      const angle = Math.atan2(end.y - start.y, end.x - start.x);
      const head = Math.max(10, s.width * 3.8);
      const x1 = end.x - head * Math.cos(angle - Math.PI / 6);
      const y1 = end.y - head * Math.sin(angle - Math.PI / 6);
      const x2 = end.x - head * Math.cos(angle + Math.PI / 6);
      const y2 = end.y - head * Math.sin(angle + Math.PI / 6);
      elements.push(
        `<line x1="${round1(start.x)}" y1="${round1(start.y)}" x2="${round1(end.x)}" y2="${round1(end.y)}" stroke="${s.color}" stroke-width="${sw}" stroke-linecap="round"/>`,
        `<path d="M ${round1(x1)} ${round1(y1)} L ${round1(end.x)} ${round1(end.y)} L ${round1(x2)} ${round1(y2)}" fill="none" stroke="${s.color}" stroke-width="${sw}" stroke-linecap="round" stroke-linejoin="round"/>`,
      );
    } else if (s.tool === 'rect') {
      const rx = Math.min(start.x, end.x);
      const ry = Math.min(start.y, end.y);
      const rw = Math.abs(end.x - start.x);
      const rh = Math.abs(end.y - start.y);
      elements.push(
        `<rect x="${round1(rx)}" y="${round1(ry)}" width="${round1(rw)}" height="${round1(rh)}" fill="none" stroke="${s.color}" stroke-width="${sw}" stroke-linejoin="round"/>`,
      );
    } else if (s.tool === 'ellipse') {
      const cx = (start.x + end.x) / 2;
      const cy = (start.y + end.y) / 2;
      const rx = Math.abs(end.x - start.x) / 2;
      const ry = Math.abs(end.y - start.y) / 2;
      elements.push(
        `<ellipse cx="${round1(cx)}" cy="${round1(cy)}" rx="${round1(rx)}" ry="${round1(ry)}" fill="none" stroke="${s.color}" stroke-width="${sw}"/>`,
      );
    }
  }

  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${vx} ${vy} ${vw} ${vh}">\n  ${elements.join('\n  ')}\n</svg>\n`;
}

export class SketchModal {
  private overlay: HTMLDivElement;
  private canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  private strokes: SketchStroke[] = [];
  private redoStack: SketchStroke[] = [];
  private current: SketchStroke | null = null;
  private tool: SketchTool = 'pen';
  private color = COLORS[0].value;
  private width = 2.6;
  private showGrid = true;
  private isPointerDown = false;
  private onConfirm: ((svg: string) => void) | null = null;

  constructor() {
    this.overlay = document.createElement('div');
    this.overlay.className = 'modal-backdrop sketch-backdrop hidden';
    this.overlay.id = 'sketch-modal';
    this.overlay.innerHTML = `
      <div class="sketch-sheet">
        <div class="sketch-header">
          <button type="button" class="icon-btn" id="sketch-cancel" aria-label="キャンセル">✕</button>
          <span class="modal-title">手書き図</span>
          <div class="sketch-header-actions">
            <button type="button" class="icon-btn" id="sketch-undo" aria-label="元に戻す">↶</button>
            <button type="button" class="icon-btn" id="sketch-redo" aria-label="やり直し">↷</button>
            <button type="button" class="primary-btn compact" id="sketch-confirm">確定・挿入</button>
          </div>
        </div>
        <div class="sketch-toolbar">
          <div class="sketch-tools" id="sketch-tools">
            <button type="button" class="tool-chip active" data-tool="pen">ペン</button>
            <button type="button" class="tool-chip" data-tool="line">直線</button>
            <button type="button" class="tool-chip" data-tool="arrow">矢印</button>
            <button type="button" class="tool-chip" data-tool="rect">矩形</button>
            <button type="button" class="tool-chip" data-tool="ellipse">楕円</button>
            <button type="button" class="tool-chip" data-tool="eraser">消去</button>
          </div>
        </div>
        <div class="sketch-canvas-wrap">
          <canvas id="sketch-canvas"></canvas>
        </div>
        <div class="sketch-footer">
          <div class="sketch-colors" id="sketch-colors">
            ${COLORS.map(
              (c, i) =>
                `<button type="button" class="color-dot${i === 0 ? ' active' : ''}" data-color="${c.value}" title="${c.name}" style="background:${c.value}"></button>`,
            ).join('')}
          </div>
          <label class="sketch-width-control">
            <span>線幅</span>
            <input type="range" id="sketch-width" min="1" max="10" step="0.5" value="2.6" />
          </label>
          <button type="button" class="ghost-btn compact" id="sketch-grid">方眼</button>
          <button type="button" class="ghost-btn compact" id="sketch-clear">全消去</button>
        </div>
      </div>
    `;

    document.body.appendChild(this.overlay);
    this.canvas = this.overlay.querySelector('#sketch-canvas') as HTMLCanvasElement;
    this.ctx = this.canvas.getContext('2d')!;
    this.bindEvents();
  }

  open(onConfirm: (svg: string) => void): void {
    this.onConfirm = onConfirm;
    this.strokes = [];
    this.redoStack = [];
    this.current = null;
    this.overlay.classList.remove('hidden');
    requestAnimationFrame(() => {
      this.resizeCanvas();
      this.redraw();
    });
  }

  close(): void {
    this.overlay.classList.add('hidden');
    this.onConfirm = null;
  }

  private resizeCanvas(): void {
    const wrap = this.canvas.parentElement!;
    const rect = wrap.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.canvas.width = Math.max(300, Math.floor(rect.width * dpr));
    this.canvas.height = Math.max(240, Math.floor(rect.height * dpr));
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  private getPoint(e: PointerEvent): SketchPoint {
    const rect = this.canvas.getBoundingClientRect();
    return {
      x: e.clientX - rect.left,
      y: e.clientY - rect.top,
      p: e.pressure && e.pressure > 0 ? e.pressure : 0.5,
    };
  }

  private eraseNear(pt: SketchPoint): void {
    const threshold = Math.max(16, this.width * 4);
    const before = this.strokes.length;
    this.strokes = this.strokes.filter(
      (s) => !s.points.some((p) => Math.hypot(p.x - pt.x, p.y - pt.y) < threshold),
    );
    if (this.strokes.length !== before) {
      this.redraw();
    }
  }

  private bindEvents(): void {
    this.overlay.querySelector('#sketch-cancel')!.addEventListener('click', () => this.close());
    this.overlay.querySelector('#sketch-confirm')!.addEventListener('click', () => {
      if (this.strokes.length === 0) {
        this.close();
        return;
      }
      const rect = this.canvas.getBoundingClientRect();
      const svg = strokesToSvg(this.strokes, rect.width, rect.height);
      const cb = this.onConfirm;
      this.close();
      cb?.(svg);
    });

    this.overlay.querySelector('#sketch-undo')!.addEventListener('click', () => {
      const popped = this.strokes.pop();
      if (popped) {
        this.redoStack.push(popped);
        this.redraw();
      }
    });

    this.overlay.querySelector('#sketch-redo')!.addEventListener('click', () => {
      const restored = this.redoStack.pop();
      if (restored) {
        this.strokes.push(restored);
        this.redraw();
      }
    });

    this.overlay.querySelector('#sketch-clear')!.addEventListener('click', () => {
      this.strokes = [];
      this.redoStack = [];
      this.redraw();
    });

    this.overlay.querySelector('#sketch-grid')!.addEventListener('click', () => {
      this.showGrid = !this.showGrid;
      this.redraw();
    });

    this.overlay.querySelector('#sketch-tools')!.addEventListener('click', (e) => {
      const btn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-tool]');
      if (!btn) return;
      this.tool = btn.dataset.tool as SketchTool;
      this.overlay.querySelectorAll('#sketch-tools .tool-chip').forEach((el) => {
        el.classList.toggle('active', el === btn);
      });
    });

    this.overlay.querySelector('#sketch-colors')!.addEventListener('click', (e) => {
      const btn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-color]');
      if (!btn) return;
      this.color = btn.dataset.color!;
      this.overlay.querySelectorAll('#sketch-colors .color-dot').forEach((el) => {
        el.classList.toggle('active', el === btn);
      });
    });

    (this.overlay.querySelector('#sketch-width') as HTMLInputElement).addEventListener(
      'input',
      (e) => {
        this.width = Number((e.target as HTMLInputElement).value);
      },
    );

    this.canvas.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      this.canvas.setPointerCapture(e.pointerId);
      this.isPointerDown = true;
      const pt = this.getPoint(e);
      if (this.tool === 'eraser') {
        this.eraseNear(pt);
        return;
      }
      this.current = {
        tool: this.tool,
        color: this.color,
        width: this.width,
        points: [pt],
      };
      this.redoStack = [];
      this.redraw();
    });

    this.canvas.addEventListener('pointermove', (e) => {
      if (!this.isPointerDown) return;
      e.preventDefault();
      const pt = this.getPoint(e);
      if (this.tool === 'eraser') {
        this.eraseNear(pt);
        return;
      }
      if (!this.current) return;
      if (this.current.tool === 'pen') {
        this.current.points.push(pt);
      } else {
        this.current.points = [this.current.points[0], pt];
      }
      this.redraw();
    });

    const finishStroke = () => {
      if (!this.isPointerDown) return;
      this.isPointerDown = false;
      if (this.current && this.current.points.length > 0) {
        this.strokes.push(this.current);
      }
      this.current = null;
      this.redraw();
    };

    this.canvas.addEventListener('pointerup', finishStroke);
    this.canvas.addEventListener('pointercancel', finishStroke);
    window.addEventListener('resize', () => {
      if (!this.overlay.classList.contains('hidden')) {
        this.resizeCanvas();
        this.redraw();
      }
    });
  }

  private redraw(): void {
    const rect = this.canvas.getBoundingClientRect();
    const ctx = this.ctx;
    ctx.clearRect(0, 0, rect.width, rect.height);

    // Paper canvas background
    ctx.fillStyle = '#fffef9';
    ctx.fillRect(0, 0, rect.width, rect.height);

    if (this.showGrid) {
      ctx.strokeStyle = 'rgba(47, 87, 70, 0.1)';
      ctx.lineWidth = 1;
      const step = 24;
      ctx.beginPath();
      for (let x = step; x < rect.width; x += step) {
        ctx.moveTo(x, 0);
        ctx.lineTo(x, rect.height);
      }
      for (let y = step; y < rect.height; y += step) {
        ctx.moveTo(0, y);
        ctx.lineTo(rect.width, y);
      }
      ctx.stroke();
    }

    for (const s of this.strokes) {
      this.drawStroke(ctx, s);
    }
    if (this.current) {
      this.drawStroke(ctx, this.current);
    }
  }

  private drawStroke(ctx: CanvasRenderingContext2D, s: SketchStroke): void {
    if (s.points.length === 0) return;
    ctx.save();
    ctx.strokeStyle = s.color;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';

    const start = s.points[0];
    const end = s.points[s.points.length - 1];

    if (s.tool === 'pen') {
      if (s.points.length === 1) {
        ctx.fillStyle = s.color;
        ctx.beginPath();
        ctx.arc(start.x, start.y, s.width / 2, 0, Math.PI * 2);
        ctx.fill();
      } else {
        for (let i = 1; i < s.points.length; i++) {
          const prev = s.points[i - 1];
          const curr = s.points[i];
          ctx.lineWidth = Math.max(0.8, s.width * (0.65 + curr.p * 0.7));
          ctx.beginPath();
          ctx.moveTo(prev.x, prev.y);
          ctx.lineTo(curr.x, curr.y);
          ctx.stroke();
        }
      }
    } else if (s.tool === 'line' || s.tool === 'arrow') {
      ctx.lineWidth = s.width;
      ctx.beginPath();
      ctx.moveTo(start.x, start.y);
      ctx.lineTo(end.x, end.y);
      ctx.stroke();
      if (s.tool === 'arrow') {
        const angle = Math.atan2(end.y - start.y, end.x - start.x);
        const head = Math.max(10, s.width * 3.8);
        ctx.beginPath();
        ctx.moveTo(end.x - head * Math.cos(angle - Math.PI / 6), end.y - head * Math.sin(angle - Math.PI / 6));
        ctx.lineTo(end.x, end.y);
        ctx.lineTo(end.x - head * Math.cos(angle + Math.PI / 6), end.y - head * Math.sin(angle + Math.PI / 6));
        ctx.stroke();
      }
    } else if (s.tool === 'rect') {
      ctx.lineWidth = s.width;
      ctx.strokeRect(
        Math.min(start.x, end.x),
        Math.min(start.y, end.y),
        Math.abs(end.x - start.x),
        Math.abs(end.y - start.y),
      );
    } else if (s.tool === 'ellipse') {
      ctx.lineWidth = s.width;
      ctx.beginPath();
      ctx.ellipse(
        (start.x + end.x) / 2,
        (start.y + end.y) / 2,
        Math.abs(end.x - start.x) / 2,
        Math.abs(end.y - start.y) / 2,
        0,
        0,
        Math.PI * 2,
      );
      ctx.stroke();
    }

    ctx.restore();
  }
}
