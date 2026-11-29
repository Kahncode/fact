import { RecentRuns } from "@/components/recent-runs";
import { Button } from "@/components/ui/button";

// Placeholder until the real pages exist: shows the design tokens and the three fonts.

const statuses = [
  { label: "Queued", className: "bg-status-queued text-ink" },
  { label: "Waiting on you", className: "bg-status-waiting text-ink" },
  { label: "Running", className: "bg-status-running text-paper-raised" },
  { label: "Passed", className: "bg-status-passed text-paper-raised" },
  { label: "Failed", className: "bg-status-failed text-paper-raised" },
] as const;

const swatches = [
  { name: "paper", className: "bg-paper" },
  { name: "sage", className: "bg-sage" },
  { name: "ink", className: "bg-ink" },
  { name: "line", className: "bg-line" },
] as const;

export function HomePage() {
  return (
    <main className="mx-auto flex max-w-3xl flex-col gap-10 px-6 py-12">
      <header className="flex items-center gap-4">
        <img src="/brand/logomark.png" alt="fact logo" className="size-16 rounded-full" />
        <div>
          <h1 className="text-4xl font-semibold">fact</h1>
          <p className="text-muted-foreground">A software factory, from issue to reviewed PR.</p>
        </div>
      </header>

      <section className="flex flex-col gap-3">
        <h2 className="text-2xl">Palette</h2>
        <div className="flex gap-3">
          {swatches.map((swatch) => (
            <div key={swatch.name} className="flex flex-col items-center gap-1">
              <div className={`size-14 rounded-md border ${swatch.className}`} />
              <code className="text-xs">{swatch.name}</code>
            </div>
          ))}
        </div>
      </section>

      <section className="flex flex-col gap-3">
        <h2 className="text-2xl">Statuses</h2>
        <div className="flex flex-wrap gap-2">
          {statuses.map((status) => (
            <span
              key={status.label}
              className={`rounded-md px-2.5 py-1 text-sm font-medium ${status.className}`}
            >
              {status.label}
            </span>
          ))}
        </div>
      </section>

      <section className="flex flex-col gap-3 rounded-md border bg-card p-6">
        <h2 className="text-2xl">Run 01JD7Q2X</h2>
        <p>
          Text is DM Sans. Keys, ids and numbers are JetBrains Mono:{" "}
          <code>gh:Kahncode/fact#30</code>, <code className="font-bold">$1.42</code>,{" "}
          <code className="font-bold">12 m 04 s</code>.
        </p>
        <div className="flex gap-2">
          <Button>Approve</Button>
          <Button variant="outline">Open the PR</Button>
          <Button variant="destructive">Stop</Button>
        </div>
      </section>

      <section className="flex flex-col gap-3">
        <h2 className="text-2xl">Recent runs</h2>
        <RecentRuns />
      </section>
    </main>
  );
}
