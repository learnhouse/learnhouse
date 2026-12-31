const fs = require('fs')
const path = require('path')
const { withSentryConfig } = require("@sentry/nextjs/config");

// Enterprise Edition modules are imported as `@ee/*`. They resolve to
// apps/web/ee when it is present (a copied-in folder or local symlink) and to the
// tracked no-op stubs in apps/web/ee-stub otherwise, so open-source builds
// compile without EE. LEARNHOUSE_DISABLE_EE=1 or LEARNHOUSE_PUBLIC=true forces
// the stubs even when ee/ exists.
const eeForcedOff =
  process.env.LEARNHOUSE_DISABLE_EE === '1' || process.env.LEARNHOUSE_PUBLIC === 'true'
const eeDir = path.join(__dirname, 'ee')
// A broken ee symlink makes `next build` fail with a bare ENOENT; say why.
try {
  if (fs.lstatSync(eeDir).isSymbolicLink() && !fs.existsSync(eeDir)) {
    throw new Error(
      `apps/web/ee is a symlink to ${fs.readlinkSync(eeDir)}, which does not exist. ` +
        'Fix the link or remove it to build without Enterprise features.'
    )
  }
} catch (err) {
  if (err.code !== 'ENOENT') throw err
}
// Check a known entrypoint rather than the folder: a leftover ee/ holding only
// untracked files (e.g. after pulling the commit that untracked it) must not
// switch the build to EE.
const eeEnabled =
  !eeForcedOff && fs.existsSync(path.join(eeDir, 'services', 'tenancy', 'resolveMulti.server.ts'))
const eeTarget = eeEnabled ? 'ee' : 'ee-stub'

// A symlinked ee/ (local dev against a sibling checkout) lives outside the
// project root, which Turbopack refuses to resolve. Widen the root to the
// nearest directory containing both.
function commonAncestor(a, b) {
  const pa = a.split(path.sep)
  const pb = b.split(path.sep)
  let i = 0
  while (i < pa.length && i < pb.length && pa[i] === pb[i]) i++
  // No shared prefix (e.g. different drives on Windows): leave the root alone.
  if (i === 0) return undefined
  return pa.slice(0, i).join(path.sep) || path.sep
}
// Done even when EE is off: Tailwind's `@source '../ee'` in globals.css still
// follows the link.
const eeRealDir = fs.existsSync(eeDir) ? fs.realpathSync(eeDir) : null
const turbopackRoot =
  eeRealDir && !eeRealDir.startsWith(fs.realpathSync(__dirname) + path.sep)
    ? commonAncestor(fs.realpathSync(__dirname), eeRealDir)
    : undefined

// Split English into the strings every page ships and the admin-only ones
// (scripts/split-en-locale.js). Runs on each dev start and build so the split
// always matches locales/en.json. If the analysis ever fails, ship everything
// in the core file: bigger pages, but never a missing label.
{
  const { splitEnLocale } = require('./scripts/split-en-locale')
  try {
    splitEnLocale({ webDir: __dirname })
  } catch (err) {
    console.warn('[i18n] English split failed; bundling all strings', err)
    const out = path.join(__dirname, 'locales', 'generated')
    fs.mkdirSync(out, { recursive: true })
    for (const file of ['en.core.json', 'en.full.json']) {
      fs.copyFileSync(path.join(__dirname, 'locales', 'en.json'), path.join(out, file))
    }
    fs.writeFileSync(path.join(out, 'en.admin.json'), '{}')
  }
}

// The "Made with LearnHouse" badge: write its browser guard and compare its
// files with the shipped checksums (scripts/attribution.js). A changed badge
// never stops the build; it is reported here and marks the build as modified.
const attribution = require('./scripts/attribution')
attribution.writeGuard(__dirname)
const attributionProblems = attribution.checkAttribution(__dirname)
attribution.writeReport(__dirname, attributionProblems)
if (attributionProblems.length) {
  console.warn(
    `[attribution] The "Made with LearnHouse" badge differs from the one LearnHouse ships:\n` +
      attributionProblems.map((problem) => `  - ${problem}`).join('\n')
  )
}

/** @type {import('common.next').NextConfig} */
const nextConfig = {
  // Replaced by our own X-Powered-By in headers().
  poweredByHeader: false,
  // Shown at the bottom of the dashboard sidebar (lib/version.ts). Inlined at
  // build time: the release version from package.json and the commit CI builds
  // from (BUILD_ID, also used for generateBuildId below).
  env: {
    NEXT_PUBLIC_LEARNHOUSE_VERSION: require('./package.json').version,
    NEXT_PUBLIC_LEARNHOUSE_BUILD: process.env.BUILD_ID || '',
    NEXT_PUBLIC_LEARNHOUSE_MODIFIED: attributionProblems.length ? '1' : '',
  },
  // Keeps trailing-slash handling from 308-redirecting PostHog ingestion
  // requests (/lhrel/e/, /lhrel/s/) before they reach the relay.
  skipTrailingSlashRedirect: true,
  // SEO: crawlers, link unfurlers, AI agents and Lighthouse get the page
  // metadata (title, description, canonical, robots, Open Graph) blocking in
  // <head>. People keep streaming metadata, so first paint is unaffected.
  // Next's default list leaves out Googlebot itself (it reads streamed tags
  // after rendering, but only from <head> on its first pass) and AI agents.
  htmlLimitedBots:
    /Googlebot|Google-InspectionTool|GoogleOther|Storebot-Google|[\w-]+-Google|Google-[\w-]+|bingbot|BingPreview|msnbot|Chrome-Lighthouse|Lighthouse|Slurp|DuckDuckBot|DuckAssistBot|baiduspider|yandex|sogou|Applebot|facebookexternalhit|facebookcatalog|meta-externalagent|Twitterbot|LinkedInBot|Slackbot|Discordbot|WhatsApp|TelegramBot|SkypeUriPreview|redditbot|Pinterest|Embedly|vkShare|quora link preview|bitlybot|tumblr|ia_archiver|Yeti|SeznamBot|Naver|PetalBot|GPTBot|OAI-SearchBot|ChatGPT-User|ClaudeBot|Claude-User|Claude-SearchBot|anthropic-ai|PerplexityBot|Perplexity-User|CCBot|Amazonbot|MistralAI|cohere|YouBot|ImagesiftBot|Bytespider|googleweblight/i,
  // Friendly route aliases. As a page-level redirect() they rendered inside the
  // org layout, so the browser got a 200 that streamed a client redirect and a
  // hydration error instead of a plain 307.
  async redirects() {
    return [
      { source: '/plays', destination: '/playgrounds', permanent: false },
      { source: '/copilot', destination: '/messages', permanent: false },
    ]
  },
  async rewrites() {
    return {
      // PostHog relay (see lib/analytics/posthogRelay.ts): ingestion is the
      // route handler at app/lhrel/[[...path]]/route.ts, the SDK's static
      // scripts are this rewrite. beforeFiles so it wins over the handler's
      // catch-all; proxy.ts strips credentials from it first.
      beforeFiles: [
        {
          source: '/lhrel/static/:path*',
          destination: 'https://eu-assets.i.posthog.com/static/:path*',
        },
      ],
    }
  },
  async headers() {
    return [
      // Global security headers on every route: clickjacking (X-Frame-Options /
      // frame-ancestors), MIME sniffing, referrer leakage and HSTS. The embed
      // override below comes AFTER this block, so it wins for the same header
      // keys on embed paths only (later source overrides earlier in Next).
      {
        source: '/:path*',
        headers: [
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
          { key: 'X-Frame-Options', value: 'DENY' },
          { key: 'Content-Security-Policy', value: "frame-ancestors 'none'" },
          { key: 'Strict-Transport-Security', value: 'max-age=31536000; includeSubDomains' },
          { key: 'X-Download-Options', value: 'noopen' },
          // A course can open after client navigation from any page. Both the
          // original document and same-origin course frames need this policy.
          { key: 'Permissions-Policy', value: 'unload=self' },
          { key: 'X-Powered-By', value: 'LearnHouse (c) 2022-present LearnHouse, Inc.' },
        ],
      },
      // App chrome is never search content: dashboards, editors, auth, the
      // backoffice console and embeds (shown inside other sites) are noindex
      // even when a crawler ignores robots.txt or reaches them by a link.
      {
        source: '/:area(dash|editor|auth|admin|backoffice|embed|home|billing|account|messages|notifications|trail)/:path*',
        headers: [{ key: 'X-Robots-Tag', value: 'noindex, nofollow' }],
      },
      {
        source: '/:area(dash|editor|auth|admin|backoffice|embed|home|billing|account|messages|notifications|trail)',
        headers: [{ key: 'X-Robots-Tag', value: 'noindex, nofollow' }],
      },
      // Un-hashed files from public/. Next serves them with max-age=0, so every
      // page view revalidated each logo and icon. They can change on deploy, so
      // a day plus background revalidation, never immutable. api/, _next/ and
      // the relays are excluded: media proxied through /api is not ours to cache.
      {
        source: '/:path((?!api/|_next/|lhrel/|monitoring).*\\.(?:png|svg|ico|jpg|jpeg|webp))',
        headers: [
          { key: 'Cache-Control', value: 'public, max-age=86400, stale-while-revalidate=604800' },
        ],
      },
      {
        source: '/:file(dir-init\\.js|embed-bg\\.js|attribution\\.js)',
        headers: [
          { key: 'Cache-Control', value: 'public, max-age=3600, stale-while-revalidate=86400' },
        ],
      },
      // Rewritten from the environment at container start (server-wrapper.js),
      // so keep it short-lived.
      {
        source: '/runtime-config.js',
        headers: [
          { key: 'Cache-Control', value: 'public, max-age=60, stale-while-revalidate=600' },
        ],
      },
      {
        source: '/embed/:orgslug/course/:courseuuid/activity/:path*',
        headers: [
          {
            key: 'X-Frame-Options',
            value: 'ALLOWALL',
          },
          {
            key: 'Content-Security-Policy',
            value: 'frame-ancestors *',
          },
        ],
      },
      {
        // Play and podcast embeds: what a lesson shows inline, and what the
        // React package frames on other sites. Only things a learner takes in
        // (see EMBED_KINDS in lib/library/resourceEmbed.ts).
        source: '/embed/:orgslug/:kind(play|podcast)/:path*',
        headers: [
          { key: 'X-Frame-Options', value: 'ALLOWALL' },
          { key: 'Content-Security-Policy', value: 'frame-ancestors *' },
        ],
      },
      {
        // LTI: an LMS shows the course picker (deep linking) and the launch
        // landing page inside its own iframe, from whatever LMS host the org
        // registered. /lti/link stays unframeable — it asks a signed-in user to
        // confirm an account link, the one LTI page worth clickjacking.
        source: '/lti/:page(select|launch)',
        headers: [
          { key: 'X-Frame-Options', value: 'ALLOWALL' },
          { key: 'Content-Security-Policy', value: 'frame-ancestors *' },
        ],
      },
      {
        // SCORM packages are served same-origin through /api/scorm and rendered
        // inside an iframe by the player. The global frame-ancestors 'none' /
        // X-Frame-Options: DENY above blocks even same-origin framing, so the
        // player shows "refused to connect". Allow the content to be framed by
        // its own origin (the player also needs same-origin contentDocument
        // access to inject the SCORM API and styles).
        source: '/api/scorm/:path*',
        headers: [
          { key: 'X-Frame-Options', value: 'SAMEORIGIN' },
          { key: 'Content-Security-Policy', value: "frame-ancestors 'self'" },
        ],
      },
      {
        // Package content origin (lib/packageContent). The player shell and
        // package files are framed by the org's site, which can be any custom
        // domain, so any ancestor may frame them. Both only answer on the
        // content origin, which holds no session, and need a launch token.
        source: '/:path(package-player|api/pkg/.*)',
        headers: [
          { key: 'X-Frame-Options', value: 'ALLOWALL' },
          { key: 'Content-Security-Policy', value: 'frame-ancestors *' },
          { key: 'Referrer-Policy', value: 'same-origin' },
        ],
      },
      {
        // The xAPI LRS proxy returns documents with client-chosen content
        // types (the xAPI spec requires it): never let one render as a page.
        source: '/api/xapi/:path*',
        headers: [
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'Content-Security-Policy', value: "sandbox; default-src 'none'; frame-ancestors 'none'" },
        ],
      },
      {
        // Resource activities embed an existing Library resource (board, course,
        // podcast, community, playground) inside a same-origin iframe in the
        // activity player. The global frame-ancestors 'none' / X-Frame-Options:
        // DENY above blocks even same-origin framing, so allow these resource
        // routes to be framed by their own origin. Both the public path form
        // (subdomain tenancy: /course/...) and the internal /orgs/:slug/... form
        // are covered so the override applies regardless of how the tenancy
        // proxy rewrites the path before it reaches Next.
        source: '/:kind(board|course|podcast|community|playground)/:path*',
        headers: [
          { key: 'X-Frame-Options', value: 'SAMEORIGIN' },
          { key: 'Content-Security-Policy', value: "frame-ancestors 'self'" },
        ],
      },
      {
        source: '/orgs/:orgslug/:kind(board|course|podcast|community|playground)/:path*',
        headers: [
          { key: 'X-Frame-Options', value: 'SAMEORIGIN' },
          { key: 'Content-Security-Policy', value: "frame-ancestors 'self'" },
        ],
      },
    ]
  },
  // `bun run build` type-checks first with TypeScript 7 (the `typecheck`
  // script), about 5× faster than the TypeScript 6 check next build runs, with
  // the same results. Skip the second, slower pass.
  typescript: { ignoreBuildErrors: true },
  // Next's file-system cache plus cross-pod tag revalidation through Redis
  // (cache-handler.js). Without LEARNHOUSE_REDIS_CONNECTION_STRING it is the
  // default handler.
  cacheHandler: require.resolve('./cache-handler.js'),
  reactStrictMode: false,
  turbopack: {
    ...(turbopackRoot ? { root: turbopackRoot } : {}),
    resolveAlias: {
      '@ee/*': `./${eeTarget}/*`,
    },
  },
  webpack: (config) => {
    config.resolve.alias = {
      ...config.resolve.alias,
      '@ee': path.join(__dirname, eeTarget),
    }
    return config
  },
  // `next dev` refuses cross-origin requests for its own chunks. A local
  // multi-tenant run serves orgs from <slug>.lvh.me, so allow
  // that family of hosts. Dev-only; ignored by `next build`/`next start`.
  allowedDevOrigins: ['lvh.me', '*.lvh.me'],
  output: 'standalone',
  // No remote patterns: every next/image source is a bundled asset. Allowing
  // any host turned /_next/image into an open fetch proxy from the server.
  images: {
    remotePatterns: [],
  },
  experimental: {
    optimizePackageImports: [
      '@phosphor-icons/react',
      '@icons-pack/react-simple-icons',
      'framer-motion',
      'lucide-react',
      'dayjs',
      'highlight.js',
      'recharts',
      '@radix-ui/react-icons',
      '@hello-pangea/dnd',
      'react-i18next',
      '@tiptap/core',
      '@tiptap/react',
      '@tiptap/starter-kit',
      '@tiptap/extension-table',
      '@tiptap/extension-table-cell',
      '@tiptap/extension-table-header',
      '@tiptap/extension-table-row',
      '@tiptap/extension-youtube',
      '@tiptap/extension-link',
      '@tiptap/extension-placeholder',
      '@tiptap/extension-code-block-lowlight',
      '@tiptap/extension-heading',
      '@tiptap/extension-bullet-list',
      '@tiptap/extension-ordered-list',
      '@tiptap/extension-list-item',
      '@tiptap/extension-collaboration',
      '@tiptap/extension-collaboration-caret',
      '@uiw/react-codemirror',
      'lowlight',
      'katex',
      'react-katex',
    ],
  },
  // The build id is how Next spots a tab still running an older deploy: on a
  // mismatch it does a full page load instead of splicing new chunks into the
  // old runtime. A fixed id hid every deploy, so open tabs crashed with
  // "x is not a function" after each release. Pods share one image, so Next's
  // per-build default is already consistent; CI pins it to the commit so
  // per-arch builds agree too.
  generateBuildId: async () => {
    return process.env.BUILD_ID || null
  },
}

// Generate runtime config for development
if (process.env.NODE_ENV === 'development') {
  const runtimeConfig = {}

  Object.keys(process.env).forEach((key) => {
    if (key.startsWith('NEXT_PUBLIC_')) {
      runtimeConfig[key] = process.env[key]
    }
  })

  const publicDir = path.join(__dirname, 'public')
  if (!fs.existsSync(publicDir)) fs.mkdirSync(publicDir, { recursive: true })

  fs.writeFileSync(
    path.join(publicDir, 'runtime-config.js'),
    `window.__RUNTIME_CONFIG__ = ${JSON.stringify(runtimeConfig)};`,
    'utf8'
  )
}

// Always wrap with Sentry; DSN is resolved at runtime, not build time
module.exports = withSentryConfig(nextConfig, {
  org: process.env.SENTRY_ORG,
  project: process.env.SENTRY_PROJECT,
  silent: true,
  tunnelRoute: "/monitoring",
  sourcemaps: {
    disable: !process.env.SENTRY_ORG || !process.env.SENTRY_PROJECT,
  },
  bundleSizeOptimizations: {
    excludeDebugStatements: true,
    excludeReplayIframe: true,
    excludeReplayShadowDom: true,
  },
});
