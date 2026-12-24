import DashPageSkeleton from '@components/Dashboard/Shared/DashPageSkeleton'
import LoadingFade from '@components/Dashboard/Shared/LoadingFade'

// In-pane placeholder (the sidebar stays put), shown only when the page was
// not prefetched. It used to be a full-screen spinner over everything.
export default function Loading() {
  return (
    <LoadingFade>
      <DashPageSkeleton />
    </LoadingFade>
  )
}
