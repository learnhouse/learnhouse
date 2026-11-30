import { useSyncExternalStore } from 'react';
import { useRoute } from '@/src/lh/route-context';

// next/navigation for a static site: pages are prerendered, so these read the
// route the page was built for, and the browser URL after hydration.

export function usePathname(): string {
  return useRoute().pathname;
}

const noop = () => () => {};

/** Empty during the server render and hydration, then the real query string. */
export function useSearchParams(): URLSearchParams {
  return new URLSearchParams(useSyncExternalStore(noop, () => window.location.search, () => ''));
}

export function useRouter() {
  return {
    push: (href: string) => window.location.assign(href),
    replace: (href: string) => window.location.replace(href),
    back: () => window.history.back(),
    forward: () => window.history.forward(),
    refresh: () => window.location.reload(),
    prefetch: () => {},
  };
}

export function useParams(): Record<string, string> {
  return {};
}

/** Static paths only list pages that exist, so reaching this is a build bug. */
export function notFound(): never {
  throw new Error('NEXT_NOT_FOUND');
}

export function redirect(url: string): never {
  throw new Error(`redirect(${url}) is not supported in static pages; add it to src/lh/integration.ts`);
}

export const permanentRedirect = redirect;
