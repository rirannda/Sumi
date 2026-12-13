import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const mobileRoot = path.resolve(__dirname, '..');
const repoRoot = path.resolve(mobileRoot, '..');
const publicDir = path.join(mobileRoot, 'public');

function ensureDir(dir) {
  fs.mkdirSync(dir, { recursive: true });
}

function copyFile(src, dest) {
  ensureDir(path.dirname(dest));
  fs.copyFileSync(src, dest);
}

// 1. Typst WASM binaries
const wasmFiles = [
  [
    path.join(mobileRoot, 'node_modules/@myriaddreamin/typst-ts-web-compiler/pkg/typst_ts_web_compiler_bg.wasm'),
    path.join(publicDir, 'wasm/typst_ts_web_compiler_bg.wasm'),
  ],
  [
    path.join(mobileRoot, 'node_modules/@myriaddreamin/typst-ts-renderer/pkg/typst_ts_renderer_bg.wasm'),
    path.join(publicDir, 'wasm/typst_ts_renderer_bg.wasm'),
  ],
];

for (const [src, dest] of wasmFiles) {
  if (!fs.existsSync(src)) {
    throw new Error(`Missing required WASM asset: ${src}`);
  }
  copyFile(src, dest);
}

// 2. Shared Sumi assets
copyFile(
  path.join(repoRoot, 'sumi/assets/mark.svg'),
  path.join(publicDir, 'mark.svg'),
);
copyFile(
  path.join(repoRoot, 'sumi/assets/example/assets/landscape.svg'),
  path.join(publicDir, 'example/landscape.svg'),
);

// 3. Optional bundled Japanese fonts for offline Typst typesetting
const fontCandidates = [
  '/usr/share/fonts/opentype/ipafont-mincho/ipamp.ttf',
  '/usr/share/fonts/opentype/ipafont-gothic/ipagp.ttf',
  '/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf',
  '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
];

const fontsDir = path.join(publicDir, 'fonts');
ensureDir(fontsDir);
const bundledSet = new Set();

for (const candidate of fontCandidates) {
  if (fs.existsSync(candidate)) {
    const base = path.basename(candidate);
    copyFile(candidate, path.join(fontsDir, base));
    bundledSet.add(`./fonts/${base}`);
  }
}

for (const entry of fs.readdirSync(fontsDir)) {
  if (/\.(ttf|otf)$/i.test(entry)) {
    bundledSet.add(`./fonts/${entry}`);
  }
}

const bundledFonts = [...bundledSet].sort();

fs.writeFileSync(
  path.join(fontsDir, 'manifest.json'),
  JSON.stringify({ fonts: bundledFonts }, null, 2) + '\n',
  'utf8',
);

console.log(`Prepared assets: ${wasmFiles.length} WASM files, ${bundledFonts.length} bundled fonts.`);
