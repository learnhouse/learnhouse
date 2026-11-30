// Type-only stand-ins for `import type { Metadata } from 'next'`.
export type Metadata = Record<string, any>;
export type Viewport = Record<string, any>;

// eslint-disable-next-line @typescript-eslint/no-namespace
export namespace MetadataRoute {
  export type Sitemap = {
    url: string;
    lastModified?: string | Date;
    changeFrequency?: 'always' | 'hourly' | 'daily' | 'weekly' | 'monthly' | 'yearly' | 'never';
    priority?: number;
    alternates?: { languages?: Record<string, string> };
  }[];
  export type Robots = Record<string, any>;
}
