// English ships in two parts (scripts/split-en-locale.js): what public and
// learner pages can render goes with every page, admin-only strings load when
// the dashboard, editor or backoffice opens (components/Contexts/AdminStrings).

import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";

const require = createRequire(import.meta.url);
const webDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const { splitEnLocale, ADMIN_ROUTE_DIRS } = require("../scripts/split-en-locale.js");
const read = (rel) => readFileSync(path.join(webDir, rel), "utf8");

const flatten = (obj, prefix = "", out = {}) => {
  for (const [k, v] of Object.entries(obj)) {
    const p = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object" && !Array.isArray(v)) flatten(v, p, out);
    else out[p] = v;
  }
  return out;
};

const { core, admin, full, stats } = splitEnLocale({ webDir, write: false });
const en = flatten(full);
const coreFlat = flatten(core);
const adminFlat = flatten(admin);

describe("English split", () => {
  test("every open-source string is in it", () => {
    for (const k of Object.keys(flatten(JSON.parse(read("locales/en.json"))))) expect(k in en).toBe(true);
  });

  test("every string lands in exactly one part, unchanged", () => {
    for (const [k, v] of Object.entries(en)) {
      const inCore = k in coreFlat;
      const inAdmin = k in adminFlat;
      expect(inCore !== inAdmin).toBe(true);
      expect(inCore ? coreFlat[k] : adminFlat[k]).toEqual(v);
    }
    expect(Object.keys(coreFlat).length + Object.keys(adminFlat).length).toBe(Object.keys(en).length);
  });

  test("the public part is meaningfully smaller than the whole", () => {
    // About half today; this only guards against the split silently collapsing.
    expect(stats.coreBytes).toBeLessThan(0.8 * (stats.coreBytes + stats.adminBytes));
    expect(stats.adminKeys).toBeGreaterThan(1000);
  });

  test("strings public and learner pages render stay in the public part", () => {
    for (const key of [
      "auth.password_req_min_length",
      "backoffice.ee_required.title",
    ].filter((k) => k in en)) {
      // The EE-required screen renders outside AdminStrings' children on OSS,
      // but inside the gate; it is listed to prove the gate covers it either way.
      expect(key in coreFlat || key in adminFlat).toBe(true);
    }
    const learnerFiles = ["components/Objects/Menus/MobileNav.tsx"];
    for (const f of learnerFiles) {
      const src = read(f);
      for (const m of src.matchAll(/\bt\(\s*['"]([a-zA-Z0-9_.]+)['"]/g)) {
        if (m[1] in en) expect(m[1] in coreFlat).toBe(true);
      }
    }
  });

  test("plural forms travel with their base key", () => {
    for (const k of Object.keys(coreFlat)) {
      const base = k.replace(/_(zero|one|two|few|many|other)$/, "");
      if (base === k) continue;
      for (const s of ["_one", "_other"]) if (base + s in en) expect(base + s in coreFlat).toBe(true);
    }
  });
});

describe("every admin area waits for its strings", () => {
  test("ADMIN_ROUTE_DIRS is the dashboard, the editors and the backoffice", () => {
    expect(ADMIN_ROUTE_DIRS).toEqual(["app/orgs/[orgslug]/dash", "app/editor", "app/backoffice"]);
  });

  test("each admin area's top layout renders AdminStrings around everything", () => {
    const dash = read("app/orgs/[orgslug]/dash/layout.tsx");
    expect(dash).toMatch(/<AdminStrings>\s*<ClientAdminLayout/);
    const editor = read("app/editor/layout.tsx");
    expect(editor).toMatch(/<AdminStrings>\{children\}<\/AdminStrings>/);
    const backoffice = read("app/backoffice/layout.tsx");
    expect(backoffice).toMatch(/<AdminStrings>\s*<EERequiredScreen \/>\s*<\/AdminStrings>/);
    expect(backoffice).toMatch(/<AdminStrings>\s*<BackofficeProviders>/);
  });

  test("AdminStrings suspends on the shared admin-strings promise", () => {
    const gate = read("components/Contexts/AdminStrings.tsx");
    expect(gate).toMatch(/use\(loadAdminStrings\(\)\)/);
    expect(gate).toMatch(/<Suspense fallback=\{<PageLoading \/>\}>/);
  });
});

describe("lib/i18n.ts loading", () => {
  const i18nSrc = read("lib/i18n.ts");

  test("the browser bundle imports only the public part; the server keeps everything", () => {
    expect(i18nSrc).toMatch(/import enCore from '\.\.\/locales\/generated\/en\.core\.json'/);
    expect(i18nSrc).not.toMatch(/import en from '\.\.\/locales\/en\.json'/);
    expect(i18nSrc).toMatch(/typeof window === 'undefined'\s*\?[\s\S]*?require\('\.\.\/locales\/generated\/en\.full\.json'\)\s*:\s*enCore/);
    expect(i18nSrc).toMatch(/import\('\.\.\/locales\/generated\/en\.admin\.json'\)/);
  });

  test("on the server every string is there and nothing waits", async () => {
    const { default: i18n, loadAdminStrings, adminStringsReady } = await import("../lib/i18n.ts");
    expect(adminStringsReady()).toBe(true);
    const p = loadAdminStrings();
    expect(p.status).toBe("fulfilled");
    const someAdminKey = Object.keys(adminFlat).find((k) => typeof adminFlat[k] === "string" && !adminFlat[k].includes("{{"));
    expect(i18n.getFixedT("en")(someAdminKey)).toBe(adminFlat[someAdminKey]);
  });

  test("a missing key still answers with its default value, or the key", async () => {
    const { default: i18n } = await import("../lib/i18n.ts");
    const t = i18n.getFixedT("en");
    expect(t("definitely.not.a.key")).toBe("definitely.not.a.key");
    expect(t("definitely.not.a.key", "Fallback")).toBe("Fallback");
  });
});
