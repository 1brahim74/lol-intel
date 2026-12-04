// Shown the moment a champion link is tapped, while the server builds the page.
// Without it a dynamic route shows nothing until the server answers, so a slow
// page looks like the tap did nothing.
export default function Loading() {
  return (
    <main
      aria-busy="true"
      aria-label="Loading champion page"
      className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-6 px-4 py-10 sm:px-6 lg:py-14"
    >
      <div className="flex items-center gap-4">
        <div className="size-16 animate-pulse rounded-md bg-muted" />
        <div className="space-y-2">
          <div className="h-7 w-48 animate-pulse rounded bg-muted" />
          <div className="h-4 w-32 animate-pulse rounded bg-muted" />
        </div>
      </div>
      <div className="h-40 animate-pulse rounded-lg bg-muted" />
      <div className="h-64 animate-pulse rounded-lg bg-muted" />
    </main>
  );
}
