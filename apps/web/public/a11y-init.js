// Runs synchronously in <head>, before <body> paints, so a reader who turned
// on accessible mode never sees the page in its standard look first (no jump
// in text size, no flash of faint greys). Same mechanism as theme-init.js.
//
// Mirrors lib/a11y/preferences.ts (A11Y_STORAGE_KEY, a11yAttributes,
// isA11yExempt); tests/accessibility.test.mjs keeps them in sync.
(function () {
  try {
    if (/^\/embed\//.test(location.pathname)) return;
    var raw = localStorage.getItem('lh:a11y');
    if (!raw) return;
    var p = JSON.parse(raw);
    if (!p || p.enabled !== true) return;
    var root = document.documentElement;
    var set = function (name, value) { root.setAttribute(name, value); };
    set('data-a11y', '');
    if (p.textScale === 112 || p.textScale === 125 || p.textScale === 150) set('data-a11y-text', String(p.textScale));
    if (p.highContrast === true) set('data-a11y-contrast', 'high');
    if (p.reduceMotion === true) set('data-a11y-motion', 'reduce');
    if (p.strongFocus === true) set('data-a11y-focus', 'strong');
    if (p.font === 'legible' || p.font === 'reading') set('data-a11y-font', p.font);
    if (p.textSpacing === true) set('data-a11y-spacing', 'wide');
    if (p.underlineLinks === true) set('data-a11y-links', 'underline');
    if (p.largeTargets === true) set('data-a11y-targets', 'large');
    if (p.largeCursor === true) set('data-a11y-cursor', 'large');
  } catch (e) { /* storage blocked or bad JSON: standard look */ }
})();
