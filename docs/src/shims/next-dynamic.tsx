import React, { lazy, Suspense, useEffect, useState, type ComponentType } from 'react';

type Loader<P> = () => Promise<ComponentType<P> | { default: ComponentType<P> }>;
type Options = { ssr?: boolean; loading?: ComponentType<any> };

/**
 * next/dynamic. With `ssr: false` the component renders nothing on the
 * server and loads after hydration, as in Next.js.
 */
export default function dynamic<P extends object>(loader: Loader<P>, options: Options = {}): ComponentType<P> {
  const load = () => loader().then((m) => ('default' in (m as object) ? (m as { default: ComponentType<P> }) : { default: m as ComponentType<P> }));
  const Loading = options.loading;
  if (options.ssr === false) {
    return function DynamicClientOnly(props: P) {
      const [Comp, setComp] = useState<ComponentType<P> | null>(null);
      useEffect(() => {
        let alive = true;
        load().then((m) => alive && setComp(() => m.default));
        return () => {
          alive = false;
        };
      }, []);
      if (Comp) return <Comp {...props} />;
      return Loading ? <Loading /> : null;
    };
  }
  const Lazy = lazy(load);
  return function Dynamic(props: P) {
    return (
      <Suspense fallback={Loading ? <Loading /> : null}>
        <Lazy {...(props as any)} />
      </Suspense>
    );
  };
}
