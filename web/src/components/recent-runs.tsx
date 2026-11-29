import { useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";

const LIMIT = 5;

// Placeholder until the Runs page exists: the newest runs, read through the typed client.
export function RecentRuns() {
  const runs = useQuery({
    queryKey: ["runs", { limit: LIMIT }],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/runs", {
        params: { query: { limit: LIMIT } },
      });
      if (error) {
        throw new Error("could not load the runs", { cause: error });
      }
      return data;
    },
  });

  if (runs.isPending) {
    return <p className="text-muted-foreground">Loading runs…</p>;
  }
  if (runs.isError) {
    return <p role="alert">Could not load the runs.</p>;
  }
  if (runs.data.length === 0) {
    return <p className="text-muted-foreground">No runs yet.</p>;
  }
  return (
    <ul aria-label="Recent runs" className="flex flex-col gap-1">
      {runs.data.map((run) => (
        <li key={run.id} className="flex gap-3">
          <code>{run.task_key}</code>
          <span>{run.outcome ?? run.status}</span>
        </li>
      ))}
    </ul>
  );
}
