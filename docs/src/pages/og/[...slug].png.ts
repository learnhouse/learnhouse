import type { APIRoute } from 'astro';
import * as route from '@/app/og/[[...slug]]/route.jsx';
import { cachedOg } from '@/src/lh/og-cache';

// Share images, drawn once at build time: /og/<route>.png, /og/index.png for
// the home page (lib/seo.js ogImagePath). The .png extension lets /og/cli.png
// sit next to the /og/cli/ folder on a static host.
export function getStaticPaths() {
  return route.generateStaticParams().map(({ slug }: { slug: string[] }) => ({ params: { slug: slug.length ? slug.join('/') : 'index' } }));
}

export const GET: APIRoute = async ({ params }) => {
  const slug = params.slug === 'index' ? [] : String(params.slug).split('/');
  const png = await cachedOg(String(params.slug), null, async () => {
    const res = await route.GET(new Request('https://docs.learnhouse.app'), { params: Promise.resolve({ slug }) });
    if (res.status !== 200) throw new Error(`/og/${params.slug} returned ${res.status}`);
    return res.arrayBuffer();
  });
  return new Response(png, { headers: { 'Content-Type': 'image/png' } });
};
