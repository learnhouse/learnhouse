import type { APIRoute } from 'astro';
import * as route from '@/app/md/[[...slug]]/route.js';

// Every docs page as Markdown at <route>.md (/index.md for the home page), for
// AI agents and "Copy page". Was app/md behind a rewrite.
export function getStaticPaths() {
  return route.generateStaticParams().map(({ slug }: { slug: string[] }) => ({ params: { slug: slug.join('/') } }));
}

export const GET: APIRoute = async ({ params }) => {
  const res = await route.GET(new Request('https://docs.learnhouse.app'), { params: Promise.resolve({ slug: String(params.slug).split('/') }) });
  return new Response(await res.text(), { headers: { 'Content-Type': 'text/markdown; charset=utf-8' } });
};
