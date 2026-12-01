// Router-wide pending, error and not-found states: the same screens the Next
// app shows (app/not-found.tsx, app/error.tsx, PageLoading).

import type { ErrorComponentProps } from '@tanstack/react-router'
import PageLoading from '@components/Objects/Loaders/PageLoading'
import NotFound from '../../app/not-found'
import AppError from '../../app/error'

export function RoutePending() {
  return <PageLoading />
}

export function NotFoundPage() {
  return <NotFound />
}

export function RouteErrorPage({ error, reset }: ErrorComponentProps) {
  return <AppError error={error as Error & { digest?: string }} reset={reset} />
}
