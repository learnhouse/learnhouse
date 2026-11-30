import React, { type ComponentType, type ReactNode } from 'react';
import { renderToReadableStream } from 'react-dom/server';
import { PageIslands, PageIslandsContext } from './islands/server';
import { HeadCollector, HeadContext } from './head';
import { RouteProvider } from './route-context';
import { mergeMetadata, renderMetadata, ROOT_METADATA } from './metadata';
import Shell from './Shell';

// Renders one page to HTML with React 19's streaming renderer, which runs
// async server components, the way the Next.js App Router rendered them.
// 'use client' components become islands (src/lh/islands).

export type PageParams = Record<string, string | string[] | undefined>;

export type PageModule = {
  default: ComponentType<any>;
  generateMetadata?: (props: any) => Promise<Record<string, any>> | Record<string, any>;
  metadata?: Record<string, any>;
  generateStaticParams?: () => Promise<PageParams[]> | PageParams[];
};

export type RenderedPage = { head: string; body: string; pageData: string };

function scriptJson(value: unknown): string {
  return JSON.stringify(value)
    .replace(/</g, '\\u003c')
    .replace(new RegExp(String.fromCharCode(0x2028), 'g'), '\\u2028')
    .replace(new RegExp(String.fromCharCode(0x2029), 'g'), '\\u2029');
}

async function toHtml(tree: ReactNode, label: string): Promise<string> {
  let failure: unknown = null;
  const stream = await renderToReadableStream(tree, {
    onError(error) {
      failure ??= error;
    },
  });
  await stream.allReady;
  const html = await new Response(stream).text();
  if (failure) throw new Error(`Render failed for ${label}: ${(failure as Error)?.stack ?? failure}`);
  return html;
}

export async function renderPage(opts: {
  page: PageModule;
  /** Layouts between the root and the page, outermost first. */
  layouts?: ComponentType<{ children: ReactNode }>[];
  params?: PageParams;
  pathname: string;
}): Promise<RenderedPage> {
  const { page, layouts = [], params = {}, pathname } = opts;
  const props = { params: Promise.resolve(params) };
  const metadata = mergeMetadata(
    ROOT_METADATA,
    page.metadata,
    page.generateMetadata ? await page.generateMetadata(props) : undefined,
  );

  const islands = new PageIslands();
  const head = new HeadCollector();
  const Page = page.default;
  let content: ReactNode = <Page {...props} />;
  for (const Layout of [...layouts].reverse()) content = <Layout>{content}</Layout>;

  const body = await toHtml(
    <PageIslandsContext.Provider value={islands}>
      <HeadContext.Provider value={head}>
        <RouteProvider value={{ pathname }}>
          <Shell>{content}</Shell>
        </RouteProvider>
      </HeadContext.Provider>
    </PageIslandsContext.Provider>,
    pathname,
  );

  return {
    head: renderMetadata(metadata) + head.html(),
    body,
    pageData: scriptJson({ route: { pathname } }),
  };
}

/** Expand a Next.js optional catch-all param (`[[...slug]]`) into a path. */
export function slugPath(slug: string[] | string | undefined): string {
  const parts = Array.isArray(slug) ? slug : slug ? [slug] : [];
  return parts.length ? `/${parts.join('/')}` : '/';
}
