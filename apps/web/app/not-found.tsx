import { HomeLogo, NotFoundCard } from '@components/Objects/StyledElements/Error/NotFoundExtras'

// Rendered per request, not prerendered. Next 16 answers an unknown Server
// Action posted to a missing path from the static 404 entry, finds a text/plain
// error where it expects an RSC payload and throws a 500 instead of a 404.
export const dynamic = 'force-dynamic'

export default function NotFound() {
  return (
    <div className="relative flex min-h-screen w-full flex-col overflow-hidden bg-[#f8f8f8] antialiased">
      {/* Dotted backdrop that fades out toward the edges. */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(#d4d4d8_1px,transparent_1px)] [background-size:22px_22px] [mask-image:radial-gradient(ellipse_at_center,black_20%,transparent_70%)]"
      />

      <header className="relative z-10 flex items-center px-6 py-5 sm:px-10">
        <HomeLogo />
      </header>

      <main className="relative z-10 flex flex-1 flex-col items-center justify-center px-4 pb-24">
        <p
          aria-hidden
          className="select-none bg-gradient-to-b from-gray-300 via-gray-200 to-gray-200/0 bg-clip-text text-[112px] font-black leading-none tracking-tighter text-transparent sm:text-[152px]"
        >
          404
        </p>
        <div className="-mt-7 w-full sm:-mt-9">
          <NotFoundCard />
        </div>
      </main>
    </div>
  )
}
