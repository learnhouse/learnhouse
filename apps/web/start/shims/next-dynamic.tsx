// `next/dynamic` on React.lazy. `ssr: false` renders nothing on the server and
// during hydration, then loads the component after mount, like Next.

import { lazy, Suspense, useEffect, useState, type ComponentType, type JSX, type ReactNode } from 'react'

type Loaded<P> = ComponentType<P> | { default: ComponentType<P> }
type Loader<P> = () => Promise<Loaded<P>>
type LoadingProps = { error?: Error | null; isLoading?: boolean; pastDelay?: boolean; retry?: () => void; timedOut?: boolean }

export interface DynamicOptions<P> {
  ssr?: boolean
  loading?: (props: LoadingProps) => ReactNode
  loader?: Loader<P>
}

function useMounted() {
  const [mounted, setMounted] = useState(false)
  useEffect(() => setMounted(true), [])
  return mounted
}

export default function dynamic<P extends object = object>(
  loaderOrOptions: Loader<P> | DynamicOptions<P>,
  maybeOptions?: DynamicOptions<P>,
): ComponentType<P> {
  const options = typeof loaderOrOptions === 'function' ? { ...maybeOptions, loader: loaderOrOptions } : loaderOrOptions
  const load = options.loader!
  const Lazy = lazy(async () => {
    const mod = await load()
    const component = (mod as { default?: ComponentType<P> }).default ?? (mod as ComponentType<P>)
    return { default: component }
  })
  const fallback = options.loading ? options.loading({ isLoading: true, pastDelay: true, error: null }) : null

  function DynamicComponent(props: P) {
    const mounted = useMounted()
    if (options.ssr === false && !mounted) return <>{fallback}</>
    return (
      <Suspense fallback={fallback}>
        <Lazy {...(props as P & JSX.IntrinsicAttributes)} />
      </Suspense>
    )
  }
  DynamicComponent.displayName = 'Dynamic'
  return DynamicComponent
}
