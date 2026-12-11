import { createContext } from 'react';

// Collects tags components want in <head> while a page renders (image
// preloads from <Image priority>). The layout prints them after the body
// has rendered.

type Preload = { href: string; srcSet?: string; sizes?: string };

export class HeadCollector {
  private preloads = new Map<string, Preload>();

  preloadImage(p: Preload) {
    if (!this.preloads.has(p.href)) this.preloads.set(p.href, p);
  }

  html(): string {
    const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
    return [...this.preloads.values()]
      .map(
        (p) =>
          `<link rel="preload" as="image" href="${esc(p.href)}"` +
          (p.srcSet ? ` imagesrcset="${esc(p.srcSet)}"` : '') +
          (p.sizes ? ` imagesizes="${esc(p.sizes)}"` : '') +
          ' fetchpriority="high"/>',
      )
      .join('');
  }
}

export const HeadContext = createContext<HeadCollector | null>(null);
