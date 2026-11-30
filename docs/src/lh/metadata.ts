// Renders a Next.js-style `Metadata` object as <head> tags, in the same
// order and format Next.js used, so pages keep their generateMetadata()
// functions and search engines see the same tags as before the move.

const BASE = 'https://docs.learnhouse.app';

type Any = Record<string, any>;

export { ROOT_METADATA } from './root-metadata';

/**
 * Shallow merge, like Next.js merging layout and page metadata. A string
 * title from a page goes through the root layout's title template.
 */
export function mergeMetadata(...parts: (Any | undefined | null)[]): Any {
  const out: Any = {};
  let template: string | undefined;
  for (const p of parts) {
    if (!p) continue;
    const t = out.title;
    if (t && typeof t === 'object' && t.template) template = t.template;
    Object.assign(out, p);
  }
  if (typeof out.title === 'string' && template && parts[0]?.title !== out.title) {
    out.title = template.replace('%s', out.title);
  }
  return out;
}

function esc(s: unknown): string {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#x27;');
}

function abs(url: unknown): string {
  const s = String(url instanceof URL ? url.href : url);
  if (/^[a-z][a-z0-9+.-]*:/i.test(s) || s.startsWith('//')) return s;
  return new URL(s, BASE).href;
}

const meta = (name: string, content: unknown) =>
  content === undefined || content === null || content === '' ? '' : `<meta name="${esc(name)}" content="${esc(content)}"/>`;
const prop = (property: string, content: unknown) =>
  content === undefined || content === null || content === '' ? '' : `<meta property="${esc(property)}" content="${esc(content)}"/>`;
const arr = <T>(v: T | T[] | undefined | null): T[] => (v === undefined || v === null ? [] : Array.isArray(v) ? v : [v]);

const ROBOT_FLAGS = ['nocache', 'noarchive', 'nosnippet', 'noimageindex', 'notranslate'] as const;
const ROBOT_VALUES = ['max-video-preview', 'max-image-preview', 'max-snippet'] as const;

function robotsValue(r: Any | string | undefined): string | undefined {
  if (r === undefined || r === null) return undefined;
  if (typeof r === 'string') return r;
  const out: string[] = [];
  if (r.index === true) out.push('index');
  else if (r.index === false) out.push('noindex');
  if (r.follow === true) out.push('follow');
  else if (r.follow === false) out.push('nofollow');
  for (const f of ROBOT_FLAGS) if (r[f]) out.push(f);
  if (r.unavailable_after) out.push(`unavailable_after:${r.unavailable_after}`);
  for (const k of ROBOT_VALUES) if (r[k] !== undefined) out.push(`${k}:${r[k]}`);
  return out.length ? out.join(', ') : undefined;
}

function titleOf(t: unknown): string | undefined {
  if (t === undefined || t === null) return undefined;
  if (typeof t === 'string') return t;
  const o = t as Any;
  return o.absolute ?? o.default;
}

function images(list: unknown, prefix: 'og' | 'twitter'): string {
  return arr(list as any)
    .map((img: any) => {
      const o = typeof img === 'string' || img instanceof URL ? { url: img } : img;
      if (prefix === 'og') {
        return [
          prop('og:image', abs(o.url)),
          o.secureUrl ? prop('og:image:secure_url', abs(o.secureUrl)) : '',
          prop('og:image:type', o.type),
          prop('og:image:width', o.width),
          prop('og:image:height', o.height),
          prop('og:image:alt', o.alt),
        ].join('');
      }
      return [
        meta('twitter:image', abs(o.url)),
        meta('twitter:image:alt', o.alt),
        meta('twitter:image:width', o.width),
        meta('twitter:image:height', o.height),
      ].join('');
    })
    .join('');
}

function openGraph(og: Any | undefined): string {
  if (!og) return '';
  const out = [
    prop('og:title', titleOf(og.title)),
    prop('og:description', og.description),
    og.url ? prop('og:url', abs(og.url)) : '',
    prop('og:site_name', og.siteName),
    prop('og:locale', og.locale),
    prop('og:country_name', og.countryName),
    images(og.images, 'og'),
    ...arr(og.videos).map((v: any) => prop('og:video', abs(typeof v === 'string' ? v : v.url))),
    ...arr(og.audio).map((v: any) => prop('og:audio', abs(typeof v === 'string' ? v : v.url))),
    ...arr(og.emails).map((v) => prop('og:email', v)),
    ...arr(og.alternateLocale).map((l) => prop('og:locale:alternate', l)),
    prop('og:type', og.type),
  ];
  if (og.type === 'article') {
    out.push(
      prop('article:published_time', og.publishedTime),
      prop('article:modified_time', og.modifiedTime),
      prop('article:expiration_time', og.expirationTime),
      ...arr(og.authors).map((a) => prop('article:author', a)),
      prop('article:section', og.section),
      ...arr(og.tags).map((t) => prop('article:tag', t)),
    );
  }
  return out.join('');
}

function twitter(tw: Any | undefined): string {
  if (!tw) return '';
  return [
    meta('twitter:card', tw.card ?? (tw.images ? 'summary_large_image' : 'summary')),
    meta('twitter:site', tw.site),
    meta('twitter:site:id', tw.siteId),
    meta('twitter:creator', tw.creator),
    meta('twitter:creator:id', tw.creatorId),
    meta('twitter:title', titleOf(tw.title)),
    meta('twitter:description', tw.description),
    images(tw.images, 'twitter'),
  ].join('');
}

function alternates(alt: Any | undefined): string {
  if (!alt) return '';
  const out: string[] = [];
  if (alt.canonical) {
    const href = typeof alt.canonical === 'object' && !(alt.canonical instanceof URL) ? alt.canonical.url : alt.canonical;
    out.push(`<link rel="canonical" href="${esc(abs(href))}"/>`);
  }
  for (const [lang, href] of Object.entries(alt.languages ?? {})) {
    for (const h of arr(href as any)) {
      const url = typeof h === 'object' && h && !(h instanceof URL) ? (h as Any).url : h;
      out.push(`<link rel="alternate" hrefLang="${esc(lang)}" href="${esc(abs(url))}"/>`);
    }
  }
  for (const [type, href] of Object.entries(alt.types ?? {})) {
    for (const h of arr(href as any)) {
      const url = typeof h === 'object' && h && !(h instanceof URL) ? (h as Any).url : h;
      out.push(`<link rel="alternate" type="${esc(type)}" href="${esc(abs(url))}"/>`);
    }
  }
  return out.join('');
}

function iconLink(rel: string, i: Any | string): string {
  const o = typeof i === 'string' ? { url: i } : i;
  return `<link rel="${rel}" href="${esc(o.url)}"${o.sizes ? ` sizes="${esc(o.sizes)}"` : ''}${o.type ? ` type="${esc(o.type)}"` : ''}/>`;
}

function icons(ic: Any | string | undefined): string {
  if (!ic) return '';
  if (typeof ic === 'string') return iconLink('icon', ic);
  const out: string[] = [];
  for (const i of arr(ic.icon)) out.push(iconLink('icon', i as Any));
  for (const i of arr(ic.apple)) out.push(iconLink('apple-touch-icon', i as Any));
  return out.join('');
}

/** Head tags for one page. `title` is returned separately so the layout can place it. */
export function renderMetadata(m: Any): string {
  // Like Next.js, Twitter cards fall back to the Open Graph title and description.
  if (m.twitter && m.openGraph) {
    m = {
      ...m,
      twitter: {
        ...m.twitter,
        title: m.twitter.title ?? m.openGraph.title,
        description: m.twitter.description ?? m.openGraph.description,
      },
    };
  }
  const keywords = Array.isArray(m.keywords) ? m.keywords.join(',') : m.keywords;
  const authors = arr(m.authors);
  return [
    titleOf(m.title) !== undefined ? `<title>${esc(titleOf(m.title))}</title>` : '',
    meta('description', m.description),
    meta('application-name', m.applicationName),
    ...authors.map((a: any) =>
      typeof a === 'string'
        ? meta('author', a)
        : (a.url ? `<link rel="author" href="${esc(abs(a.url))}"/>` : '') + meta('author', a.name),
    ),
    meta('generator', m.generator),
    meta('keywords', keywords),
    meta('referrer', m.referrer),
    meta('creator', m.creator),
    meta('publisher', m.publisher),
    meta('robots', robotsValue(m.robots)),
    meta('googlebot', robotsValue(m.robots?.googleBot)),
    meta('category', m.category),
    m.manifest ? `<link rel="manifest" href="${esc(m.manifest)}"/>` : '',
    meta('classification', m.classification),
    alternates(m.alternates),
    ...Object.entries(m.verification ?? {}).flatMap(([k, v]) =>
      arr(v as any).map((c) => meta(k === 'google' ? 'google-site-verification' : k === 'yandex' ? 'yandex-verification' : k, c)),
    ),
    ...Object.entries(m.other ?? {}).flatMap(([k, v]) => arr(v as any).map((c) => meta(k, c))),
    openGraph(m.openGraph),
    twitter(m.twitter),
    icons(m.icons),
  ].join('');
}
