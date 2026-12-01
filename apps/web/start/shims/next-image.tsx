// `next/image` as a plain <img>. Next's optimizer is not used for dashboard
// pages; remote media already comes from the CDN at the right size.

import { forwardRef, type CSSProperties, type ImgHTMLAttributes } from 'react'

type StaticImport = { src: string; width?: number; height?: number } | { default: { src: string; width?: number; height?: number } }

export type ImageProps = Omit<ImgHTMLAttributes<HTMLImageElement>, 'src' | 'width' | 'height' | 'loading'> & {
  src: string | StaticImport
  width?: number | `${number}`
  height?: number | `${number}`
  fill?: boolean
  priority?: boolean
  quality?: number
  placeholder?: string
  blurDataURL?: string
  unoptimized?: boolean
  loader?: (p: { src: string; width: number; quality?: number }) => string
  loading?: 'lazy' | 'eager'
  sizes?: string
  overrideSrc?: string
}

function resolveSrc(src: ImageProps['src']): { src: string; width?: number; height?: number } {
  if (typeof src === 'string') return { src }
  return 'default' in src ? src.default : src
}

const Image = forwardRef<HTMLImageElement, ImageProps>(function Image(
  { src, width, height, fill, priority, quality, placeholder: _p, blurDataURL: _b, unoptimized: _u, loader, loading, style, overrideSrc, ...rest },
  ref,
) {
  const resolved = resolveSrc(src)
  const w = width !== undefined ? Number(width) : fill ? undefined : resolved.width
  const h = height !== undefined ? Number(height) : fill ? undefined : resolved.height
  const finalSrc = overrideSrc ?? (loader && w ? loader({ src: resolved.src, width: w, quality }) : resolved.src)
  const fillStyle: CSSProperties | undefined = fill
    ? { position: 'absolute', inset: 0, width: '100%', height: '100%', ...style }
    : style
  return (
    <img
      ref={ref}
      src={finalSrc}
      width={w}
      height={h}
      loading={priority ? 'eager' : (loading ?? 'lazy')}
      fetchPriority={priority ? 'high' : undefined}
      decoding="async"
      style={fillStyle}
      {...rest}
    />
  )
})

export default Image
export function getImageProps(props: ImageProps) {
  return { props: { ...props, src: resolveSrc(props.src).src } }
}
