import { defineConfig, devices } from '@playwright/test';

// End-to-end tests against a built site: `bun run build`, `bun run preview`
// (wrangler pages dev on :8788), then `bun run test:e2e`. BASE_URL points them
// at a Cloudflare Pages preview instead.
export default defineConfig({
  testDir: 'tests/e2e',
  testMatch: '**/*.e2e.ts',
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? 'github' : 'list',
  use: { baseURL: process.env.BASE_URL ?? 'http://localhost:8788', trace: 'retain-on-failure' },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
  ],
});
