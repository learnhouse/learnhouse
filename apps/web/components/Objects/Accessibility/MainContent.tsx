import React from 'react'

/**
 The page's one <main> landmark, and the skip link's target. Every shell puts
 it around the page content, after its own navigation, so "Skip to main
 content" lands past the menus. The root layout has no <main> of its own, so
 shells never nest two. Focusable from script only (tabIndex -1), without a
 ring: the skip link moves focus here, the next Tab goes to the first control.
*/
export default function MainContent({
  children,
  className = '',
  ...rest
}: React.HTMLAttributes<HTMLElement> & { children: React.ReactNode }) {
  return (
    <main {...rest} id="main-content" tabIndex={-1} className={`outline-none ${className}`}>
      {children}
    </main>
  )
}
