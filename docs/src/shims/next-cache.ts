// next/cache: the site is built once, so caching is a per-build memo.
export function unstable_cache<A extends unknown[], R>(
  fn: (...args: A) => Promise<R>,
  _keys?: string[],
  _opts?: { revalidate?: number | false; tags?: string[] },
): (...args: A) => Promise<R> {
  const memo = new Map<string, Promise<R>>();
  return (...args: A) => {
    const key = JSON.stringify(args);
    let p = memo.get(key);
    if (!p) {
      p = fn(...args);
      memo.set(key, p);
    }
    return p;
  };
}

export function revalidatePath() {}
export function revalidateTag() {}
