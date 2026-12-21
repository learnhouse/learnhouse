// Paths only vulnerability scanners ask for: dotfiles (/.env, /.git/config),
// server-side scripts and backups (/wp-config.php, /site.sql, /backup.zip) and
// other stacks' admin areas (/wp-admin, /actuator/env). No LearnHouse route
// serves any of them, so they were always a 404, but each one went through
// tenant resolution and a full render of the 404 page, hundreds of thousands a
// week. The proxy answers them with a plain 404 before doing any of that.
//
// Keep this narrow: a real page must never match. Real 404s (a deleted course,
// a mistyped slug) still get the branded page.

// A path segment starting with a dot, except /.well-known/.
const DOT_SEGMENT = /(?:^|\/)\.(?!well-known(?:\/|$))[^/]/

// File types no page, feed or asset here uses. proxy.ts's matcher repeats the
// list (it must be a literal there) so root-level files like /wp-config.php,
// which the main pattern skips, still reach the proxy.
export const PROBE_EXTENSIONS = [
  'php', 'php3', 'php4', 'php5', 'php7', 'phtml', 'asp', 'aspx', 'ashx', 'jsp', 'cgi',
  'env', 'sql', 'bak', 'old', 'orig', 'swp', 'config', 'tfstate',
  'zip', 'tar', 'gz', 'tgz', 'rar', '7z',
] as const

const PROBE_EXTENSION = new RegExp(`\\.(?:${PROBE_EXTENSIONS.join('|')})$`, 'i')

const PROBE_PREFIX = /^\/(?:wp-admin|wp-content|wp-includes|wp-json|cgi-bin|phpmyadmin|actuator|_profiler|server-status|server-info)(?:\/|$)/i

export function isScannerProbe(pathname: string): boolean {
  return DOT_SEGMENT.test(pathname) || PROBE_EXTENSION.test(pathname) || PROBE_PREFIX.test(pathname)
}
