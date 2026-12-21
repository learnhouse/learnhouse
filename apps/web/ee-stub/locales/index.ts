// Strings an edition adds, per language. English is merged at build time
// (scripts/split-en-locale.js reads locales/en.json next to this file).
export const EDITION_LOCALES: Record<string, () => Promise<{ default: any }>> = {}
