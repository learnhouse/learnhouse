// TanStack Start build of the web app (routes in start/routes). It shares every
// component, service and dependency with the Next build next to it; pages move
// over a few routes at a time and the ingress sends their paths here.
//
//   bun run start:dev     dev server on :3100
//   bun run start:build   production build into .output (Nitro, Bun preset)
//
// .mts because the package is CommonJS (Next) and the Start plugins are ESM-only.

import path from 'node:path'
import fs from 'node:fs'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { defineConfig, loadEnv } from 'vite'
import { tanstackStart } from '@tanstack/react-start/plugin/vite'
import { nitro } from 'nitro/vite'
import viteReact from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const require = createRequire(import.meta.url)
const { splitEnLocale } = require('./scripts/split-en-locale.js')

const shim = (file: string) => path.resolve(__dirname, 'start/shims', file)
const eeDir = path.resolve(__dirname, 'ee')
const hasEE = !process.env.LEARNHOUSE_DISABLE_EE && fs.existsSync(eeDir)

export default defineConfig(({ mode }) => {
  // Same locale split as next.config.js: public pages ship only learner strings.
  try {
    splitEnLocale({ webDir: __dirname })
  } catch (err) {
    console.warn('[start] en locale split failed, shipping the full dictionary', err)
  }
  const env = loadEnv(mode, __dirname, '')

  return {
    server: { port: 3100, allowedHosts: true },
    // Hashed assets live under /_start/ so the ingress can route them by prefix
    // without touching Next's /_next/ or anything in public/.
    build: { assetsDir: '_start' },
    // public/ stays on Next.js (the ingress only sends Start its own paths);
    // head scripts are inlined from it at build time with ?raw.
    publicDir: false,
    resolve: {
      // Order matters: specific next/* paths before bare `next`.
      alias: [
        { find: /^next\/link$/, replacement: shim('next-link.tsx') },
        { find: /^next\/navigation$/, replacement: shim('next-navigation.ts') },
        { find: /^next\/dynamic$/, replacement: shim('next-dynamic.tsx') },
        { find: /^next\/image$/, replacement: shim('next-image.tsx') },
        { find: /^next\/headers$/, replacement: shim('next-headers.ts') },
        { find: /^next\/server$/, replacement: shim('next-server.ts') },
        { find: /^next$/, replacement: shim('next.ts') },
        { find: /^nextjs-toploader$/, replacement: shim('nextjs-toploader.tsx') },
        // Next's build-time guards; Start has its own import protection.
        { find: /^server-only$/, replacement: shim('empty.ts') },
        { find: /^client-only$/, replacement: shim('empty.ts') },
        // tsconfig paths, spelled out: EE sources are symlinked in from another
        // checkout and resolve from their real path, where no tsconfig applies.
        // OSS builds (no EE folder) send @ee/* to the stubs, like tsconfig does.
        { find: /^@ee\/(.*)$/, replacement: path.resolve(__dirname, hasEE ? 'ee/$1' : 'ee-stub/$1') },
        { find: /^@components\/(.*)$/, replacement: path.resolve(__dirname, 'components/$1') },
        { find: /^@services\/(.*)$/, replacement: path.resolve(__dirname, 'services/$1') },
        { find: /^@editor\/(.*)$/, replacement: path.resolve(__dirname, 'components/Objects/Editor/$1') },
        { find: /^@hooks\/(.*)$/, replacement: path.resolve(__dirname, 'components/Hooks/$1') },
        { find: /^@lib\/(.*)$/, replacement: path.resolve(__dirname, 'lib/$1') },
        { find: /^@start\/(.*)$/, replacement: path.resolve(__dirname, 'start/$1') },
        { find: /^@styles\/(.*)$/, replacement: path.resolve(__dirname, 'styles/$1') },
        { find: /^@images\/(.*)$/, replacement: path.resolve(__dirname, 'public/img/$1') },
        { find: /^@public\/(.*)$/, replacement: path.resolve(__dirname, 'public/$1') },
        { find: /^@\/(.*)$/, replacement: path.resolve(__dirname, '$1') },
      ],
    },
    // Shared code still reads a few NEXT_PUBLIC_* values from process.env at
    // build time; runtime ones come from window.__RUNTIME_CONFIG__.
    define: {
      'process.env.NODE_ENV': JSON.stringify(mode === 'production' ? 'production' : 'development'),
      ...Object.fromEntries(
        Object.entries(env)
          .filter(([k]) => k.startsWith('NEXT_PUBLIC_'))
          .map(([k, v]) => [`process.env.${k}`, JSON.stringify(v)]),
      ),
    },
    // Browser code that reads process.env.* gets undefined instead of a
    // ReferenceError (Next inlines these; Vite has no process in the browser).
    // `typeof window` is a build-time constant per side, as in Next, so
    // server-only branches (the full English dictionary in lib/i18n.ts, Node
    // helpers) never reach the browser bundle.
    environments: {
      client: { define: { 'process.env': '{}', 'typeof window': JSON.stringify('object') } },
      ssr: { define: { 'typeof window': JSON.stringify('undefined') } },
    },
    plugins: [
      tailwindcss(),
      tanstackStart({
        srcDirectory: 'start',
        router: { routesDirectory: 'routes', generatedRouteTree: 'routeTree.gen.ts' },
      }),
      // Pre-compressed .gz/.br next to every asset; served by Accept-Encoding.
      nitro({ preset: process.env.NITRO_PRESET ?? 'bun', compressPublicAssets: { gzip: true, brotli: true } }),
      viteReact(),
    ],
  }
})
