<p align="center">
  <a href="https://docs.learnhouse.app">
    <img alt="LearnHouse" src=".github/images/learnhouse-github.png" width="600" />
  </a>
</p>

<p align="center">
  <strong>LearnHouse Documentation</strong>
</p>

<p align="center">
  Official documentation for <a href="https://learnhouse.app">LearnHouse</a>, the open-source learning management system.
</p>

<p align="center">
  <a href="https://docs.learnhouse.app">docs.learnhouse.app</a>
</p>

---

## Local Development

This site lives in the [`learnhouse/learnhouse`](https://github.com/learnhouse/learnhouse)
monorepo under `docs/`. Run all commands from that directory.

**Prerequisites:** [Bun](https://bun.sh) installed.

```bash
# Clone the monorepo and move into the docs app
git clone https://github.com/learnhouse/learnhouse.git
cd learnhouse/docs

# Install dependencies
bun install

# Start the dev server
bun dev
```

The site will be available at `http://localhost:4321`.

## How it is built

The docs are a static [Astro](https://astro.build) site served by Cloudflare Pages
(project `learnhouse-docs`, root directory `docs/`). Pages are MDX files in `content/`
(compiled by fumadocs-mdx, navigation from the `_meta.json` files) and React route
components in `app/`.

- `src/pages/` maps each route to its `app/` page and renders it with React
  (`src/lh/render.tsx`). `'use client'` components hydrate as islands
  (`src/lh/islands/`), so pages only ship the JavaScript of their interactive parts.
- Markdown versions (`<page>.md`), share images (`/og/<page>.png`), the API
  Reference JSON and llms files, the sitemap and the Pagefind search index are
  all built ahead of time.
- The API Reference playground proxy is a Pages Function (`functions/api/reference-proxy.ts`).

```bash
bun run build      # static site in dist/
bun run preview    # serve dist/ with the Pages Function (wrangler)
bun run test:e2e   # browser tests against the preview (or BASE_URL)
```

## Project Structure

```
content/          # MDX documentation pages
  getting-started/
  platform/
  self-hosting/
  developers/
  enterprise/
  cli/
  guides/
app/              # React route components, one folder per route
src/              # Astro pages, layouts and islands that render app/
components/       # React components
lib/              # Content loading, navigation and SEO helpers
functions/        # Cloudflare Pages Functions
public/           # Static assets
scripts/          # Build scripts
tests/            # Browser tests
```

## Built With

- [Astro](https://astro.build)
- [Fumadocs](https://fumadocs.dev) (MDX compilation)
- [React](https://react.dev)
- [Tailwind CSS](https://tailwindcss.com)

## License

MIT - see [LICENSE](LICENSE) for details.
