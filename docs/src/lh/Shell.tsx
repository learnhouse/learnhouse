import type { ReactNode } from 'react';
import CustomNavbar from '@/components/Navbar/Navbar';
import SectionMain from '@/components/site/SectionMain';
import CustomFooter from '@/components/Footer/Footer';
import PostHogProvider from '@/components/Analytics/PostHogProvider';
import { getLatestVersions } from '@/lib/releases';

// The site frame around every page (was the root layout's body).

async function latestAppVersion(): Promise<string | null> {
  try {
    const { app } = await getLatestVersions();
    return app?.version ?? null;
  } catch {
    return null;
  }
}

export default async function Shell({ children }: { children: ReactNode }) {
  const version = await latestAppVersion();
  return (
    <PostHogProvider>
      <CustomNavbar version={version} />
      <SectionMain>{children}</SectionMain>
      <CustomFooter />
    </PostHogProvider>
  );
}
