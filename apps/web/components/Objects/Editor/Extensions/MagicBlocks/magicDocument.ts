// The HTML document a Magic block shows in its sandboxed frame.
import { extractHtmlDocument } from './extractHtml'

const CSP =
  "default-src 'self' 'unsafe-inline' 'unsafe-eval' data: blob: https:; script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.tailwindcss.com https://cdn.jsdelivr.net https://cdnjs.cloudflare.com https://d3js.org https://unpkg.com https://cdn.plot.ly https://cdn.babylonjs.com; style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com https://fonts.googleapis.com https://unpkg.com; img-src 'self' data: blob: https:; font-src 'self' data: https://fonts.gstatic.com https://cdn.jsdelivr.net; connect-src 'self' https:; media-src 'self' https: data: blob:;"

/** The document handed to the iframe: full documents as-is, fragments wrapped (same as before the redesign). */
export function buildMagicDocument(raw: string | null | undefined): string | null {
  if (!raw) return null
  const html = extractHtmlDocument(raw) || raw
  if (html.trim().toLowerCase().startsWith('<!doctype')) return html
  return `<!DOCTYPE html>
<html style="height: 100%; width: 100%;">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta http-equiv="Content-Security-Policy" content="${CSP}">
  <style>
    * { box-sizing: border-box; }
    html, body { margin: 0; padding: 0; width: 100%; height: 100%; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; }
  </style>
</head>
<body>
${html}
</body>
</html>`
}
