import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

// Open Graph images are slow to draw (satori + resvg, seconds each on the
// Cloudflare build machines). They are cached in node_modules/.astro/og-cache,
// which Cloudflare Pages keeps between builds, keyed on everything that can
// change them: the image route, the pages' content and the libraries that
// read it.

const ROOT = process.cwd();
const DIR = path.join(ROOT, 'node_modules/.astro/og-cache');
const VERSION = '1';

const INPUT_GLOBS: { dir: string; test: RegExp }[] = [
  { dir: 'app/og', test: /\.(jsx?|tsx?)$/ },
  { dir: 'src/shims', test: /og-image\.ts$/ },
  { dir: 'content', test: /\.(mdx|json)$/ },
  { dir: 'lib', test: /\.(m?js|json)$/ },
  { dir: '.', test: /^source\.config\.ts$/ },
];

function walk(dir: string, out: string[] = []): string[] {
  if (!fs.existsSync(dir)) return out;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, e.name);
    if (e.isDirectory()) walk(full, out);
    else out.push(full);
  }
  return out;
}

let inputs: string | null = null;
function inputsHash(): string {
  if (inputs) return inputs;
  const h = crypto.createHash('sha256').update(VERSION);
  for (const { dir, test } of INPUT_GLOBS) {
    const base = path.join(ROOT, dir);
    const files = dir === '.' ? fs.readdirSync(base).map((f) => path.join(base, f)) : walk(base);
    for (const f of files.sort()) {
      if (!fs.statSync(f).isFile()) continue;
      const rel = path.relative(base, f).split(path.sep).join('/');
      if (!test.test(rel)) continue;
      h.update(rel).update(fs.readFileSync(f));
    }
  }
  inputs = h.digest('hex');
  return inputs;
}

export async function cachedOg(id: string, extra: unknown, draw: () => Promise<ArrayBuffer>): Promise<ArrayBuffer> {
  const key = crypto.createHash('sha256').update(inputsHash()).update(id).update(JSON.stringify(extra ?? null)).digest('hex').slice(0, 32);
  const file = path.join(DIR, `${key}.png`);
  if (fs.existsSync(file)) {
    const b = fs.readFileSync(file);
    return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) as ArrayBuffer;
  }
  const png = await draw();
  fs.mkdirSync(DIR, { recursive: true });
  fs.writeFileSync(file, Buffer.from(png));
  return png;
}
