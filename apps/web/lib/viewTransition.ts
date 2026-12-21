type ViewTransitionLike = { ready?: Promise<unknown> }
type ViewTransitionDocument = { startViewTransition?: (_update: () => void) => ViewTransitionLike | undefined }

/**
 * Runs `update` inside a view transition. Returns false, without running it,
 * when the browser has no view transitions, so the caller can apply the
 * change directly.
 *
 * The browser skips the animation when the page is hidden or another
 * transition starts, and rejects `ready` with an InvalidStateError. The update
 * still runs, so only that rejection is handled here. An error thrown by
 * `update` still surfaces through `updateCallbackDone` and `finished`.
 */
export function startViewTransition(
  update: () => void,
  doc: ViewTransitionDocument = document as ViewTransitionDocument,
): boolean {
  if (typeof doc.startViewTransition !== 'function') return false
  doc.startViewTransition(update)?.ready?.catch(() => {})
  return true
}
