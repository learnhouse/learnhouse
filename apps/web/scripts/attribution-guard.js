/*! LearnHouse | (c) 2022-present LearnHouse, Inc. | AGPL-3.0 */
// Keeps "Made with LearnHouse" on the public pages of community edition sites.
//
// components/Objects/Watermark.tsx renders the badge. When a page ends up
// without a visible one (removed, hidden by custom CSS or a script), this adds
// a plain copy, and takes it away again once the original is back.
//
// Source of public/attribution.js, which scripts/attribution.js writes on each
// dev start and build. Cloud plans and the Enterprise Edition decide for
// themselves whether the badge shows, so nothing runs there. Nothing is sent
// anywhere: the only request asks this site's own API which edition it is.
;(function () {
  if (window.__lhAttribution) return
  window.__lhAttribution = true

  var INTERVAL = 3000
  // Not a visitor's page: the dashboard, editors, sign-in, consent screens and
  // the /embed pages (which carry their own badge).
  var SKIP = /^\/(dash|dashboard|editor|board|messages|copilot|embed|lti|auth|login|signup|reset|forgot|verify-email|oauth|payments|home|organizations|billing|subscriptions|new|aws-marketplace|backoffice|license-locked|health|redirect_from_auth|design-system)(\/|$)|\/edit\/?$/

  var root = document.documentElement
  var host = null
  var community = null
  var asking = false
  var failures = 0
  var misses = 0

  function isPublicPage() {
    // In a frame, only pages made to be framed.
    var chromeless = new URLSearchParams(location.search).get('chrome') === 'none'
    if (window.top !== window.self && !chromeless) return false
    return !SKIP.test(location.pathname)
  }

  function isReadable(el) {
    var box = el.getBoundingClientRect()
    if (box.width < 80 || box.height < 16) return false
    if (box.right <= 0 || box.bottom <= 0 || box.left >= window.innerWidth || box.top >= window.innerHeight) return false
    if (/hidden|collapse/.test(getComputedStyle(el).visibility)) return false
    var opacity = 1
    for (var node = el; node && node.nodeType === 1; node = node.parentElement) {
      opacity *= parseFloat(getComputedStyle(node).opacity || '1')
    }
    return opacity >= 0.5
  }

  function namesLearnHouse(el) {
    if (/learnhouse/i.test(el.textContent || '')) return true
    var logo = el.querySelector('img[alt="LearnHouse"]')
    return Boolean(logo) && logo.getBoundingClientRect().width >= 40
  }

  function badgeIsShown() {
    var badges = document.querySelectorAll('a[data-lh-badge][href*="learnhouse.app"]')
    for (var i = 0; i < badges.length; i++) {
      if (isReadable(badges[i]) && namesLearnHouse(badges[i])) return true
    }
    return false
  }

  function remove() {
    if (host && host.parentNode) host.parentNode.removeChild(host)
  }

  function show() {
    if (!host) {
      host = document.createElement('div')
      // Closed, so the page's own CSS and scripts don't reach the copy.
      host.attachShadow({ mode: 'closed' }).innerHTML =
        '<style>a{display:block;padding:10px 20px;border-radius:16px;background:rgba(255,255,255,.92);color:#374151;' +
        'font:600 12px/16px system-ui,sans-serif;text-decoration:none;white-space:nowrap;' +
        'box-shadow:0 0 0 1px rgba(0,0,0,.06),0 2px 8px rgba(0,0,0,.08)}</style>' +
        '<a href="https://www.learnhouse.app/?source=in-app" target="_blank" rel="noopener" title="© 2022–present LearnHouse, Inc.">Made with LearnHouse</a>'
    }
    // Like Watermark.tsx: the chat dock owns the end corner when it's there.
    var dock = document.querySelector('[data-chat-dock]')
    var side = dock && dock.getClientRects().length ? 'inset-inline-start' : 'inset-inline-end'
    // Inline and important: a stylesheet can't override it.
    host.style.cssText =
      'all:initial!important;display:block!important;position:fixed!important;z-index:2147483000!important;' +
      side + ':32px!important;bottom:calc(32px + var(--lh-mobile-nav-h, 0px))!important;' +
      'visibility:visible!important;opacity:1!important;pointer-events:auto!important'
    if (host.parentNode !== document.body) document.body.appendChild(host)
  }

  // The API has the last word on the edition: the page falls back to
  // "community" when it couldn't ask, and a paying customer must not get a
  // badge out of that.
  function askEdition() {
    if (asking || failures >= 5) return
    asking = true
    fetch('/api/v1/instance/info', { credentials: 'omit' })
      .then(function (res) {
        if (!res.ok) throw new Error(String(res.status))
        return res.json()
      })
      .then(function (info) {
        if (!info || !info.mode) throw new Error('no mode')
        community = info.mode === 'oss'
      })
      .catch(function () {
        failures++
      })
      .then(function () {
        asking = false
      })
  }

  function check() {
    var mode = root.getAttribute('data-lh-mode')
    if (community === false || mode === 'saas' || mode === 'ee') return remove()
    if (document.visibilityState === 'hidden') return
    if (!isPublicPage() || badgeIsShown()) {
      misses = 0
      return remove()
    }
    // Twice in a row, so a page that is still loading doesn't get a copy.
    if (++misses < 2) return
    if (community === null) return askEdition()
    show()
  }

  function start() {
    if (/^(saas|ee)$/.test(root.getAttribute('data-lh-mode') || '')) return
    if (root.getAttribute('data-lh-mode') === 'oss') {
      console.info('LearnHouse © 2022–present LearnHouse, Inc. AGPL-3.0, without warranty. https://www.learnhouse.app')
    }
    check()
    setInterval(check, INTERVAL)
  }

  if (document.readyState === 'complete') setTimeout(start, INTERVAL)
  else window.addEventListener('load', function () { setTimeout(start, INTERVAL) })
})()
