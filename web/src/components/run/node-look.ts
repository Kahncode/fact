import type { StageData } from "@/components/run/graph-parts";
import { NODE_STYLES } from "@/lib/run-graph";
import { cn } from "@/lib/utils";

// The one look of a step's box on the run graph, a main-path node's and a chip's alike (docs/design/components-product.md,
// Run graph). The border says what happened to the step, a ring that it is pointed at or ran again, and a fill with a
// ring that it is selected; nothing else fills a box.

/** `taken`: without a run (Insights), whether the version's runs took it. */
export function nodeLook({ node, again, selected, linked }: StageData, taken: boolean): string {
  return cn(
    "flex h-full w-full flex-col justify-center rounded-md border-2 bg-card text-left",
    node.status ? NODE_STYLES[node.status] : taken ? "border-border" : NODE_STYLES.not_needed,
    (again || linked === "highlighted") && "ring-2 ring-sage/60",
    (selected || linked === "selected") && "bg-sage-soft ring-2 ring-sage",
  );
}
