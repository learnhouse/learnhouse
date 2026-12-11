import React, { forwardRef } from 'react';

type Props = Omit<React.AnchorHTMLAttributes<HTMLAnchorElement>, 'href'> & {
  href: string | { pathname: string; query?: Record<string, string>; hash?: string };
  prefetch?: boolean | null;
  scroll?: boolean;
  replace?: boolean;
  shallow?: boolean;
  locale?: string | false;
  legacyBehavior?: boolean;
  passHref?: boolean;
};

/** next/link without client-side routing: a plain anchor. */
const Link = forwardRef<HTMLAnchorElement, Props>(function Link(
  { href, prefetch: _p, scroll: _s, replace: _r, shallow: _sh, locale: _l, legacyBehavior: _lb, passHref: _ph, ...rest },
  ref,
) {
  let url: string;
  if (typeof href === 'string') url = href;
  else {
    const qs = href.query ? new URLSearchParams(href.query).toString() : '';
    url = href.pathname + (qs ? `?${qs}` : '') + (href.hash ? `#${href.hash.replace(/^#/, '')}` : '');
  }
  return <a ref={ref} href={url} {...rest} />;
});

export default Link;
