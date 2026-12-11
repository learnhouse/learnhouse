import type { APIRoute } from 'astro';
import * as route from '@/app/reference/llms/[file]/route.js';

export function getStaticPaths() {
  return route.generateStaticParams().map(({ file }: { file: string }) => ({ params: { file } }));
}

export const GET: APIRoute = ({ params }) =>
  route.GET(new Request('https://docs.learnhouse.app'), { params: Promise.resolve({ file: String(params.file) }) });
