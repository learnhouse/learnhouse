import { expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'

test('the first page and same-origin course documents both allow unload', () => {
  // Loading the config directly also writes the runtime config to public/.
  const config = readFileSync(new URL('../next.config.js', import.meta.url), 'utf8')
  const global = config.match(/async headers\(\)[\s\S]*?source: ['"]\/:path\*['"],\s*headers: \[([^\]]+)\]/)
  expect(global?.[1]).toMatch(/key: ['"]Permissions-Policy['"],\s*value: ['"]unload=self['"]/)
  expect(config.match(/['"]Permissions-Policy['"]/gi)).toHaveLength(1)
})
