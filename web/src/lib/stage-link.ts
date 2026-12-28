import { useEffect, useRef, useState, type RefObject } from "react";

import type { Schemas } from "@/api/client";
import type { StageLink } from "@/components/run/graph-flow";
import type { DrillScope } from "@/lib/drill";
import type { NarrowFrame } from "@/lib/narrow";

// The stage open on a workflow's dashboard (`WorkflowInsightsView`): how its graph, table and panel share it, and what
// the narrow layout's header says of it.

type StageInsight = Schemas["StageInsight"];

const FIELDS = "input, textarea, select, [contenteditable=true]";

/** The narrow layout's frame: with a stage open, Back to the dashboard and the stage named. */
export function stageFrame(
  scope: DrillScope,
  workflow: string,
  search: Record<string, string | number>,
  stage: StageInsight | undefined,
): NarrowFrame {
  if (!stage) return {};
  return {
    back: {
      label: "the dashboard",
      to: "/projects/$project/insights",
      params: { project: scope.project },
      search,
      inPlace: true,
    },
    title: stage.label,
    line: `${workflow} · Insights`,
  };
}

/**
 * The stage pointed at and the one picked, shared by the graph and the table; Escape lets the picked one go (not on a
 * narrow window, where Back does and Escape is its sheets').
 */
export function useStageLink(
  table: RefObject<HTMLElement | null>,
  picked: string | null,
  setPicked: (stage: string | undefined) => void,
  narrow: boolean,
): StageLink & { close: () => void } {
  const [highlighted, setHighlighted] = useState<string | null>(null);
  const close = useRef(setPicked);
  useEffect(() => {
    close.current = setPicked;
  });
  useEffect(() => {
    if (picked === null || narrow) return;
    const row = table.current?.querySelector(`[data-stage="${CSS.escape(picked)}"]`);
    row?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (event.target instanceof Element && event.target.closest(FIELDS)) return;
      close.current(undefined);
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, [picked, table, narrow]);
  return {
    highlighted,
    picked,
    onHover: setHighlighted,
    onPick: (stage) => {
      setPicked(picked === stage ? undefined : stage);
    },
    close: () => {
      setPicked(undefined);
    },
  };
}
