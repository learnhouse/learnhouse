/// <reference types="astro/client" />

declare module 'virtual:lh-islands' {
  const modules: Record<string, () => Promise<Record<string, unknown>>>;
  export default modules;
}
