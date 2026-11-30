import { expect, test, type Page } from '@playwright/test';

async function open(page: Page, path: string) {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('console', (m) => {
    if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(m.text());
  });
  await page.route(/posthog/, (r) => r.abort());
  const res = await page.goto(path);
  return { res, errors };
}

async function expectIslandsLive(page: Page) {
  await expect
    .poll(() => page.evaluate(() => [...document.querySelectorAll<HTMLElement>('lh-island')].filter((e) => e.dataset.lhState !== 'live').map((e) => `${e.dataset.c}:${e.dataset.lhState ?? 'pending'}`)), { timeout: 15_000 })
    .toEqual([]);
}

const PAGES = [
  '/', '/getting-started/quickstart', '/platform/courses', '/self-hosting', '/developers', '/developers/react', '/cli/commands',
  '/guides/build-learning-platform', '/enterprise', '/reference', '/reference/courses', '/reference/guides/authentication', '/releases', '/demos',
];

for (const path of PAGES) {
  test(`${path} renders and hydrates`, async ({ page }) => {
    const { res, errors } = await open(page, path);
    expect(res?.status()).toBe(200);
    await expect(page.locator('h1').first()).toBeVisible();
    await expectIslandsLive(page);
    expect(errors).toEqual([]);
  });
}

test('search finds pages', async ({ page, isMobile }) => {
  test.skip(isMobile, 'search box is in the desktop navbar');
  await open(page, '/');
  await expectIslandsLive(page);
  const input = page.getByRole('searchbox', { name: 'Search the docs' }).first();
  await input.fill('webhooks');
  await expect(page.getByRole('option').first()).toContainText('Webhooks', { timeout: 15_000 });
  await input.press('Enter');
  await expect(page).toHaveURL(/webhooks/);
});

test('tabs switch panels', async ({ page }) => {
  await open(page, '/guides/build-learning-platform');
  await expectIslandsLive(page);
  const tabs = page.locator('.lh-tabs').first();
  await expect(tabs.locator('[role=tabpanel]').nth(1)).toBeHidden();
  await tabs.getByRole('tab').nth(1).click();
  await expect(tabs.locator('[role=tabpanel]').nth(1)).toBeVisible();
  await expect(tabs.locator('[role=tabpanel]').nth(0)).toBeHidden();
});

test('unknown pages return the 404 page', async ({ page }) => {
  const { res } = await open(page, '/no/such/page');
  expect(res?.status()).toBe(404);
  await expect(page.getByRole('heading', { level: 1 })).toContainText('doesn');
});

test('markdown versions, share images, sitemap and search index', async ({ request }) => {
  for (const [path, type] of [
    ['/platform/courses.md', 'text/markdown'],
    ['/index.md', 'text/markdown'],
    ['/og/index.png', 'image/png'],
    ['/og/platform/courses.png', 'image/png'],
    ['/sitemap.xml', 'xml'],
    ['/robots.txt', 'text/plain'],
    ['/llms-full.txt', 'text/plain'],
    ['/reference/openapi.json', 'application/json'],
    ['/_pagefind/pagefind.js', 'javascript'],
  ] as const) {
    const res = await request.get(path);
    expect(res.status(), path).toBe(200);
    expect(res.headers()['content-type'], path).toContain(type);
  }
});

test('moved pages redirect permanently', async ({ request, baseURL }) => {
  for (const [from, to] of [
    ['/developers/demos', '/demos'],
    ['/platform/courses/collections', '/platform/courses/library'],
    ['/md/platform/courses', '/platform/courses.md'],
  ]) {
    const res = await request.get(from, { maxRedirects: 0 });
    expect([301, 308], from).toContain(res.status());
    expect(new URL(res.headers()['location'], baseURL).pathname).toBe(to);
  }
});

test('the API Reference proxy only forwards API paths', async ({ request }) => {
  const res = await request.post('/api/reference-proxy', { data: { method: 'GET', path: '/etc/passwd' } });
  expect(res.status()).toBe(400);
});
