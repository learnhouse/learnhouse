import satori from 'satori';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import { initWasm, Resvg } from '@resvg/resvg-wasm';
import type { ReactElement } from 'react';

// next/og's ImageResponse, built on the same pieces (@vercel/og is satori +
// resvg). Only runs at build time, where Open Graph images are prerendered.

type Font = { name: string; data: ArrayBuffer | Buffer; weight?: number; style?: 'normal' | 'italic' };
type Options = { width?: number; height?: number; fonts?: Font[]; headers?: Record<string, string>; status?: number };

let ready: Promise<void> | null = null;
function init() {
  // The WebAssembly build, as @vercel/og uses (the native build panics on some of these images).
  ready ??= initWasm(fs.readFileSync(createRequire(import.meta.url).resolve('@resvg/resvg-wasm/index_bg.wasm')));
  return ready;
}

// next/og draws with Noto Sans when a route passes no fonts.
let defaultFont: Font[] | null = null;
function fallbackFonts(): Font[] {
  defaultFont ??= [
    {
      name: 'Noto Sans',
      data: fs.readFileSync(createRequire(import.meta.url).resolve('@fontsource/noto-sans/files/noto-sans-latin-400-normal.woff')),
      weight: 400,
      style: 'normal',
    },
  ];
  return defaultFont;
}

async function render(element: ReactElement, opts: Options): Promise<Uint8Array> {
  const width = opts.width ?? 1200;
  const height = opts.height ?? 630;
  const fonts = opts.fonts?.length ? opts.fonts : fallbackFonts();
  const svg = await satori(element, { width, height, fonts: fonts as any });
  await init();
  const png = new Resvg(svg, { fitTo: { mode: 'width', value: width } }).render().asPng();
  return new Uint8Array(png);
}

export class ImageResponse extends Response {
  constructor(element: ReactElement, opts: Options = {}) {
    const body = new ReadableStream<Uint8Array>({
      async start(controller) {
        try {
          controller.enqueue(await render(element, opts));
          controller.close();
        } catch (err) {
          controller.error(err);
        }
      },
    });
    super(body, {
      status: opts.status ?? 200,
      headers: { 'Content-Type': 'image/png', ...(opts.headers ?? {}) },
    });
  }
}
