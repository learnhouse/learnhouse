import fs from 'node:fs';
import path from 'node:path';
import { transformWithOxc, type Plugin } from "vite";

// Turns 'use client' modules into islands, React Server Components style.
//
// On the server (SSR), an import of a client module from server code
// resolves to a proxy that re-exports the module with every component export
// wrapped by `island()` (see server.tsx). Imports between client modules are
// left alone: those components belong to the same island.
//
// In the browser, `virtual:lh-islands` maps every client module to a lazy
// import, so the islands runtime loads only what a page uses.

const DIRECTIVE = /^(?:\s|\/\/[^\n]*\n|\/\*[\s\S]*?\*\/)*['"]use client['"]/;
const SCAN_DIRS = ['app', 'components', 'lib', 'src'];
const PROXY_PREFIX = '\0lh-island:';
const VIRTUAL_ID = 'virtual:lh-islands';
const RESOLVED_VIRTUAL_ID = '\0virtual:lh-islands';

/** Export names of a module after oxc has compiled it to plain ESM. */
export function exportNames(code: string): string[] {
  const names = new Set<string>();
  if (/(^|[\s;])export\s+default\b/.test(code)) names.add('default');
  for (const m of code.matchAll(/(?:^|[\s;])export\s+(?:async\s+)?(?:function\*?|class|const|let|var)\s+([A-Za-z_$][\w$]*)/g)) names.add(m[1]);
  for (const m of code.matchAll(/(?:^|[\s;])export\s*\{([^}]*)\}/g)) {
    for (const part of m[1].split(',')) {
      const name = part.trim().split(/\s+as\s+/).pop()?.trim();
      if (name && name !== 'type' && /^[A-Za-z_$][\w$]*$/.test(name)) names.add(name);
    }
  }
  return [...names];
}

export function islandsPlugin(root: string): Plugin {
  const clientCache = new Map<string, boolean>();
  const serverModule = path.join(root, 'src/lh/islands/server.tsx');

  const isClientFile = (file: string): boolean => {
    if (!/\.(t|j)sx?$/.test(file) || file.includes(`${path.sep}node_modules${path.sep}`)) return false;
    if (!file.startsWith(root)) return false;
    const cached = clientCache.get(file);
    if (cached !== undefined) return cached;
    let result = false;
    try {
      result = DIRECTIVE.test(fs.readFileSync(file, 'utf8'));
    } catch {}
    clientCache.set(file, result);
    return result;
  };

  const moduleId = (file: string) => path.relative(root, file).split(path.sep).join('/');

  const scan = (): string[] => {
    const out: string[] = [];
    const walk = (dir: string) => {
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        if (entry.name === 'node_modules' || entry.name.startsWith('.')) continue;
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(full);
        else if (/\.(t|j)sx?$/.test(entry.name) && !/\.test\.(t|j)sx?$/.test(entry.name) && isClientFile(full)) out.push(full);
      }
    };
    for (const d of SCAN_DIRS) {
      const full = path.join(root, d);
      if (fs.existsSync(full)) walk(full);
    }
    return out.sort();
  };

  return {
    name: 'lh-islands',
    enforce: 'pre',

    async resolveId(source, importer, options) {
      if (source === VIRTUAL_ID) return RESOLVED_VIRTUAL_ID;
      if (!options?.ssr || !importer || source.startsWith('\0')) return null;
      if (importer.startsWith(PROXY_PREFIX)) return null;
      const importerFile = importer.split('?')[0];
      if (isClientFile(importerFile)) return null;
      const resolved = await this.resolve(source, importer, { ...options, skipSelf: true });
      if (!resolved || resolved.external) return resolved;
      const file = resolved.id.split('?')[0];
      if (file === resolved.id && isClientFile(file)) return PROXY_PREFIX + file;
      return resolved;
    },

    async load(id) {
      if (id === RESOLVED_VIRTUAL_ID) {
        const entries = scan().map((f) => `  ${JSON.stringify(moduleId(f))}: () => import(${JSON.stringify(f)}),`);
        return `export default {\n${entries.join('\n')}\n};\n`;
      }
      if (!id.startsWith(PROXY_PREFIX)) return null;
      const file = id.slice(PROXY_PREFIX.length);
      this.addWatchFile(file);
      const src = fs.readFileSync(file, 'utf8');
      const { code } = await transformWithOxc(src, file, { lang: file.endsWith("x") ? "tsx" : "ts", jsx: { runtime: "automatic" } });
      const names = exportNames(code);
      if (/export\s*\*\s*from/.test(code)) {
        this.warn(`${moduleId(file)}: 'export * from' in a client module is not wrapped as an island`);
      }
      const mid = JSON.stringify(moduleId(file));
      const lines = [
        `import * as m from ${JSON.stringify(file)};`,
        `import { island } from ${JSON.stringify(serverModule)};`,
        `export * from ${JSON.stringify(file)};`,
      ];
      for (const name of names) {
        if (name === 'default') lines.push(`export default island(m.default, ${mid}, "default");`);
        else lines.push(`export const ${name} = island(m.${name}, ${mid}, ${JSON.stringify(name)});`);
      }
      return lines.join('\n') + '\n';
    },

    handleHotUpdate({ file }) {
      clientCache.delete(file);
    },
  };
}
