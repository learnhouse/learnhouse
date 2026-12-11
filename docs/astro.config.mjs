// @ts-check
import { defineConfig } from 'astro/config';
import react from '@astrojs/react';
import mdx from 'fumadocs-mdx/vite';
import { fileURLToPath } from 'node:url';
import * as MdxConfig from './source.config.ts';
import { islandsPlugin } from './src/lh/islands/vite-plugin.ts';
import { docs } from './src/lh/integration.ts';

const root = fileURLToPath(new URL('.', import.meta.url)).replace(/\/$/, '');
const r = (p) => fileURLToPath(new URL(p, import.meta.url));

// Client code reads process.env.NEXT_PUBLIC_* (was inlined by Next.js).
const publicEnv = Object.fromEntries(
  ['NEXT_PUBLIC_POSTHOG_KEY', 'NEXT_PUBLIC_POSTHOG_HOST', 'NEXT_PUBLIC_DEMOS_URL'].map((k) => [
    `process.env.${k}`,
    JSON.stringify(process.env[k] ?? ''),
  ]),
);

export default defineConfig({
  site: 'https://docs.learnhouse.app',
  output: 'static',
  trailingSlash: 'never',
  // page.html rather than page/index.html: Cloudflare Pages serves /page and
  // redirects /page/ to it, as the old site did.
  build: { format: 'file', concurrency: 1 },
  compressHTML: false,
  devToolbar: { enabled: false },
  integrations: [react(), docs()],
  vite: {
    plugins: [mdx(MdxConfig), islandsPlugin(root)],
    define: publicEnv,
    resolve: {
      alias: [
        { find: /^next\/link$/, replacement: r('./src/shims/next-link.tsx') },
        { find: /^next\/navigation$/, replacement: r('./src/shims/next-navigation.ts') },
        { find: /^next\/dynamic$/, replacement: r('./src/shims/next-dynamic.tsx') },
        { find: /^next\/cache$/, replacement: r('./src/shims/next-cache.ts') },
        { find: /^next\/og$/, replacement: r('./src/shims/og-image.ts') },
        { find: /^next$/, replacement: r('./src/shims/next-types.ts') },
        { find: /^@\//, replacement: `${root}/` },
      ],
    },
    ssr: {
      external: ['@resvg/resvg-wasm', 'satori', 'shiki'],
    },
  },
});
