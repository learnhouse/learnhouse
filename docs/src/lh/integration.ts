import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import type { AstroIntegration } from 'astro';

// Build steps for Cloudflare Pages that Astro does not do itself:
// _redirects, _headers and _routes.json, the sitemap and robots.txt (were
// next-sitemap), and the Pagefind search index.

const SITE = 'https://docs.learnhouse.app';
const CF_MAX_FILES = 20_000;

// Pages that moved or were merged into another one (were next.config redirects).
const REDIRECTS: [string, string, number][] = [
  ['/platform/courses/collections', '/platform/courses/library', 308],
  ['/developers/demos', '/demos', 308],
  ['/self-hosting/installation/cli-reference', '/cli/commands', 308],
  ['/guides/custom-features/webhooks', '/platform/automations/webhooks', 308],
  ['/developers/api/endpoints', '/reference', 308],
  ['/platform/organizations/admin-dashboard', '/platform/organizations/backoffice', 308],
  // The old Next.js route for the Markdown versions.
  ['/md', '/index.md', 301],
  ['/md/*', '/:splat.md', 301],
];

const HEADERS = `/*
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY

/_astro/*
  Cache-Control: public, max-age=31536000, immutable

# Images and icons rarely change; cache them for 30 days.
/img/*
  Cache-Control: public, max-age=2592000, stale-while-revalidate=86400
/favicons/*
  Cache-Control: public, max-age=2592000, stale-while-revalidate=86400

`;

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, e.name);
    if (e.isDirectory()) walk(full, out);
    else out.push(full);
  }
  return out;
}

const routeOf = (dist: string, file: string) => {
  const rel = '/' + path.relative(dist, file).split(path.sep).join('/').replace(/\.html$/, '');
  return rel === '/index' ? '/' : rel;
};

// lastmod from the page's last commit (pages that aren't MDX files fall back
// to the build time), as next-sitemap.config.js did.
function lastCommitDate(route: string): string | null {
  const base = path.join(process.cwd(), 'content', route === '/' ? 'index' : route);
  const file = [`${base}.mdx`, path.join(base, 'index.mdx')].find((f) => fs.existsSync(f));
  if (!file) return null;
  try {
    return execFileSync('git', ['log', '-1', '--format=%cI', '--', file], { encoding: 'utf8' }).trim() || null;
  } catch {
    return null;
  }
}

function sitemap(routes: string[]): string {
  const now = new Date().toISOString();
  const urls = routes.sort().map((route) => {
    const lastmod = lastCommitDate(route) ?? now;
    let changefreq = 'monthly';
    let priority = 0.6;
    if (route === '/') [changefreq, priority] = ['weekly', 1];
    else if (/^\/(getting-started|platform|self-hosting|developers|demos|reference|releases|cli|enterprise|guides)\/?$/.test(route)) [changefreq, priority] = ['weekly', 0.8];
    return `<url><loc>${SITE}${route === '/' ? '' : route}</loc><lastmod>${lastmod}</lastmod><changefreq>${changefreq}</changefreq><priority>${priority}</priority></url>`;
  });
  return `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls.join('\n')}\n</urlset>\n`;
}

const ROBOTS = `# *
User-agent: *
Allow: /
Disallow: /md/

# Host
Host: ${SITE}

# Sitemaps
Sitemap: ${SITE}/sitemap.xml
`;

export function docs(): AstroIntegration {
  return {
    name: 'learnhouse-docs',
    hooks: {
      'astro:build:done': async ({ dir, logger }) => {
        const dist = fileURLToPath(dir);
        const html = walk(dist).filter((f) => f.endsWith('.html') && !f.endsWith('404.html'));
        const routes = html.map((f) => routeOf(dist, f));

        // Redirects: static rules first (Cloudflare counts a static rule after
        // a dynamic one as dynamic), and none may hide a real page.
        const isDynamic = (from: string) => /[:*]/.test(from);
        const rules = [...REDIRECTS.filter(([f]) => !isDynamic(f)), ...REDIRECTS.filter(([f]) => isDynamic(f))];
        for (const [from, , status] of rules) {
          if (status !== 200 && routes.includes(from)) throw new Error(`Redirect ${from} would hide a page`);
        }
        fs.writeFileSync(path.join(dist, '_redirects'), rules.map((r) => r.join(' ')).join('\n') + '\n');
        fs.writeFileSync(path.join(dist, '_headers'), HEADERS);
        fs.writeFileSync(path.join(dist, '_routes.json'), JSON.stringify({ version: 1, include: ['/api/reference-proxy'], exclude: [] }, null, 2) + '\n');

        // Sitemap and robots.txt.
        fs.writeFileSync(path.join(dist, 'sitemap-0.xml'), sitemap(routes));
        fs.writeFileSync(
          path.join(dist, 'sitemap.xml'),
          `<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n<sitemap><loc>${SITE}/sitemap-0.xml</loc></sitemap>\n</sitemapindex>\n`,
        );
        fs.writeFileSync(path.join(dist, 'robots.txt'), ROBOTS);

        // Search index, from the built pages, linked by route like before.
        const pagefind = await import('pagefind');
        const { index, errors } = await pagefind.createIndex({});
        if (!index || errors.length) throw new Error(errors.join('\n'));
        for (const file of html) {
          const result = await index.addHTMLFile({ sourcePath: path.relative(dist, file).split(path.sep).join('/'), content: fs.readFileSync(file, 'utf8') });
          if (result.errors.length) throw new Error(`${file}: ${result.errors.join('\n')}`);
        }
        const written = await index.writeFiles({ outputPath: path.join(dist, '_pagefind') });
        if (written.errors.length) throw new Error(written.errors.join('\n'));
        await pagefind.close();

        const files = walk(dist).length;
        if (files > CF_MAX_FILES) throw new Error(`${files} files in dist; Cloudflare Pages allows ${CF_MAX_FILES}`);
        logger.info(`${routes.length} pages, ${files} files, search index built`);
      },
    },
  };
}
