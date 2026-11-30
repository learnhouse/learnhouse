// Site-wide metadata (was the root layout's `metadata` export under Next.js).
export const ROOT_METADATA: Record<string, any> = {
  title: {
    default: 'LearnHouse Docs',
    template: '%s – LearnHouse Docs',
  },
  description:
    'Docs for LearnHouse, the open-source LMS: self-host with Docker, build courses, and build on it with the REST API, TypeScript SDK and React and Vue components.',
  keywords: [
    'LearnHouse',
    'open source LMS',
    'learning management system',
    'self-hosted LMS',
    'course creation',
    'LearnHouse documentation',
    'LearnHouse docs',
    'headless LMS',
    'LMS API',
    'LMS SDK',
    'React LMS components',
    'Vue LMS components',
    'embed courses',
    'TypeScript SDK',
  ],
  metadataBase: new URL('https://docs.learnhouse.app'),
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: true,
      follow: true,
      'max-video-preview': -1,
      'max-image-preview': 'large',
      'max-snippet': -1,
    },
  },
  openGraph: {
    type: 'website',
    locale: 'en_US',
    url: 'https://docs.learnhouse.app',
    siteName: 'LearnHouse Docs',
    description:
      'Docs for LearnHouse, the open-source LMS: self-host with Docker, build courses, and build on it with the REST API, TypeScript SDK and React and Vue components.',
    images: [{ url: 'https://docs.learnhouse.app/og/index.png', alt: 'LearnHouse Docs', width: 1200, height: 630 }],
  },
  twitter: {
    creator: '@getlearnhouse',
    site: '@getlearnhouse',
    card: 'summary_large_image',
  },
  icons: {
    icon: [
      { url: '/favicons/favicon-32x32.png', sizes: '32x32', type: 'image/png' },
      { url: '/favicons/favicon-16x16.png', sizes: '16x16', type: 'image/png' },
    ],
    apple: '/favicons/apple-touch-icon.png',
  },
  manifest: '/favicons/site.webmanifest',
}
