import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";

import { formatDate, formatNumber, intlLocale } from "../lib/format.ts";

describe("intlLocale", () => {
  test("keeps valid tags and forces Latin digits for ar/fa", () => {
    expect(intlLocale("fr")).toBe("fr");
    expect(intlLocale("pt-BR")).toBe("pt-BR");
    expect(intlLocale("ar")).toBe("ar-u-nu-latn");
    expect(intlLocale("fa-IR")).toBe("fa-u-nu-latn");
  });

  test("repairs underscore tags instead of throwing", () => {
    expect(intlLocale("en_US")).toBe("en-US");
    expect(intlLocale("ar_EG")).toBe("ar-u-nu-latn");
  });

  test("falls back to English for missing or malformed tags", () => {
    expect(intlLocale(undefined)).toBe("en");
    expect(intlLocale("")).toBe("en");
    expect(intlLocale("!!")).toBe("en");
  });
});

describe("formatters never throw on a bad locale", () => {
  test("formatDate", () => {
    expect(() => formatDate("2026-01-15T10:00:00Z", "en_US")).not.toThrow();
    expect(() => formatDate("2026-01-15T10:00:00Z", "not a locale")).not.toThrow();
  });

  test("formatNumber", () => {
    expect(() => formatNumber(1234.5, "@@")).not.toThrow();
  });
});

describe("intlLocale cache", () => {
  test("returns the same answer on repeat calls", () => {
    expect(intlLocale("en_GB")).toBe("en-GB");
    expect(intlLocale("en_GB")).toBe("en-GB");
  });

  test("stays correct after many distinct inputs", () => {
    for (let i = 0; i < 200; i++) intlLocale(`x-${i}`);
    expect(intlLocale("ar")).toBe("ar-u-nu-latn");
    expect(intlLocale("fr")).toBe("fr");
  });
});

describe("dates follow the interface language", () => {
  test("each language gets its own format", () => {
    const at = Date.UTC(2026, 11, 24, 12);
    expect(formatDate(at, "en", { dateStyle: "long" })).toBe("December 24, 2026");
    expect(formatDate(at, "de", { dateStyle: "long" })).toBe("24. Dezember 2026");
    expect(formatDate(at, "es", { dateStyle: "long" })).toBe("24 de diciembre de 2026");
  });

  // These screens used to fall back to the US format in most languages.
  for (const file of [
    "app/(hub)/billing/_components/PlanUsage.tsx",
    "components/Dashboard/Pages/Course/EditCourseContributors/EditCourseContributors.tsx",
    "components/Objects/Activities/Assignment/AssignmentStudentActivity.tsx",
    "components/Pages/Activity/CourseEndView.tsx",
  ]) {
    test(`${file} names no fixed locale`, () => {
      const source = readFileSync(new URL(`../${file}`, import.meta.url), "utf8");
      expect(source).not.toMatch(/['"](en-US|fr-FR)['"]/);
    });
  }
});
