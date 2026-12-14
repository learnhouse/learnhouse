import type { IconProps } from '@phosphor-icons/react'

/**
 Phosphor icons are decorative unless they say otherwise: every <svg> they draw
 gets aria-hidden, so screen readers skip it and checkers stop flagging an
 unnamed graphic (WCAG 1.1.1). The control around an icon carries the name
 (aria-label or visible text).

 An icon that is the information itself (a "completed" tick, a lock) opts back
 in with aria-hidden={false} role="img" aria-label="…";
 tests/accessibility.test.mjs fails when a labelled icon forgets.

 Nested IconContext providers replace the value, so they spread these first.
*/
export const ICON_DEFAULTS: IconProps = { 'aria-hidden': true }
