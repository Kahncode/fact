import { NoticeRow } from "@/components/output/notice-row";
import {
  FailedEndRow,
  NumberedRow,
  ReturnedCard,
  SubagentLine,
  TextRow,
} from "@/components/output/transcript-items";
import { WorkRow } from "@/components/output/transcript-calls";
import type { Highlight, Mark } from "@/components/output/transcript-highlight";
import { VirtualList } from "@/components/output/virtual-list";
import type { Agent, Item } from "@/lib/transcript";
import type { Place } from "@/lib/transcript-places";
import { cn } from "@/lib/utils";
import { CARD } from "@/components/ui/surface";

// A transcript's panes (`transcript-view.tsx`): the parent's and, beside it, the open subagent's, each a virtual list
// of numbered rows, with a breadcrumb back up.

const ROW_PX = 40;

/** A place moved to: brought into view, and highlighted while `highlight` is set. `n` counts the moves. */
export interface Target {
  place: Place;
  highlight: Highlight | undefined;
  n: number;
}

function samePath(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((id, i) => id === b[i]);
}

function Pane({
  agent,
  cwd,
  failure,
  opened,
  onOpen,
  ended,
  expanded,
  onToggle,
  openCalls,
  onCallOpen,
  errors,
  mark,
  target,
}: {
  agent: Agent;
  /** The step's session folder, which edits' paths show relative to. */
  cwd: string | undefined;
  /** The step's own failure (its outcome), after the step's session's last row. */
  failure: string | undefined;
  opened: string | undefined;
  onOpen: (id: string) => void;
  /** No more rows can arrive: the step ended. */
  ended: boolean;
  expanded: ReadonlySet<string>;
  onToggle: (key: string) => void;
  openCalls: ReadonlySet<string>;
  onCallOpen: (id: string, open: boolean) => void;
  errors: ReadonlyMap<string, number>;
  mark: Mark;
  /** A place in this pane moved to. */
  target: Target | undefined;
}) {
  const returned = agent.call?.result && !agent.call.background ? agent.call : undefined;
  const end = agent.id === "" ? failure : undefined;
  const items: Item[] = agent.items;
  const content = (item: Item | undefined, here: Target | undefined) => {
    if (!item) {
      if (returned) return <ReturnedCard call={returned} mark={mark} />;
      return end === undefined ? null : <FailedEndRow outcome={end} />;
    }
    switch (item.itemType) {
      case "text":
        return <TextRow role={item.role} text={item.text} mark={mark} />;
      case "notice":
        return <NoticeRow notice={item.notice} mark={mark} />;
      case "work":
        return (
          <WorkRow
            calls={item.calls}
            cwd={cwd}
            open={expanded.has(item.key)}
            onToggle={() => {
              onToggle(item.key);
            }}
            openCalls={openCalls}
            onCallOpen={onCallOpen}
            highlighted={
              here?.place.call && here.highlight
                ? { call: here.place.call, highlight: here.highlight }
                : undefined
            }
            mark={mark}
          />
        );
      case "subagent":
        return (
          <SubagentLine
            agent={item.agent}
            open={opened === item.agent.id}
            onOpen={() => {
              onOpen(item.agent.id);
            }}
            errors={errors.get(item.agent.id) ?? 0}
          />
        );
    }
  };
  const row = (index: number) => {
    const item = items[index];
    const here = target?.place.index === index ? target : undefined;
    return (
      <NumberedRow
        number={item ? index + 1 : undefined}
        highlight={here?.place.call ? undefined : here?.highlight}
      >
        {content(item, here)}
      </NumberedRow>
    );
  };
  return (
    <VirtualList
      key={agent.id}
      label={agent.id ? `Transcript of ${agent.name}` : "Transcript"}
      count={items.length + (returned || end !== undefined ? 1 : 0)}
      estimate={ROW_PX}
      ended={ended}
      scrollTo={target?.place.index}
      scrollKey={target?.n}
      className={cn(CARD, "min-h-64 flex-1 px-3 py-1")}
      renderRow={row}
    />
  );
}

function Breadcrumb({ chain, onPick }: { chain: Agent[]; onPick: (depth: number) => void }) {
  return (
    <nav aria-label="Subagents">
      <ol className="flex flex-wrap items-center gap-1 text-sm">
        {chain.map((agent, depth) => (
          <li key={agent.id || "main"} className="flex items-center gap-1">
            {depth > 0 && <span aria-hidden="true">›</span>}
            {depth === chain.length - 1 ? (
              <span aria-current="page" className="font-semibold">
                {agent.name}
              </span>
            ) : (
              <button
                type="button"
                className="rounded-md text-sage-ink underline-offset-4 hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                onClick={() => {
                  onPick(depth);
                }}
              >
                {agent.name}
              </button>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}

export type Shared = Pick<
  Parameters<typeof Pane>[0],
  | "cwd"
  | "failure"
  | "ended"
  | "expanded"
  | "onToggle"
  | "openCalls"
  | "onCallOpen"
  | "errors"
  | "mark"
>;

/** The parent's transcript, and beside it the open subagent's: `chain` runs from the step's session to it. */
export function Panes({
  chain,
  onPath,
  shared,
  target,
}: {
  chain: Agent[];
  onPath: (path: string[]) => void;
  shared: Shared;
  /** A place to bring into view, in whichever pane shows its agent. */
  target: Target | undefined;
}) {
  const path = chain.slice(1).map((agent) => agent.id);
  const child = chain.length > 1 ? chain[chain.length - 1] : undefined;
  const parent = chain[chain.length - (child ? 2 : 1)];
  if (!parent) return null;
  const parentPath = child ? path.slice(0, -1) : path;
  const targetIn = (panePath: string[]) =>
    target && samePath(target.place.path, panePath) ? target : undefined;
  return (
    <div
      className={cn(
        "grid min-h-0 flex-1 grid-rows-[minmax(0,1fr)] gap-3",
        child && "@4xl:grid-cols-2",
      )}
    >
      <div className={cn("flex min-h-0 flex-col", child && "hidden @4xl:flex")}>
        <Pane
          agent={parent}
          opened={child?.id}
          onOpen={(id) => {
            onPath([...parentPath, id]);
          }}
          target={targetIn(parentPath)}
          {...shared}
        />
      </div>
      {child && (
        <section aria-label={`Subagent ${child.name}`} className="flex min-h-0 flex-col gap-2">
          <Breadcrumb
            chain={chain}
            onPick={(depth) => {
              onPath(path.slice(0, depth));
            }}
          />
          {child.task && <p className="text-sm text-muted-foreground">{child.task}</p>}
          <Pane
            agent={child}
            opened={undefined}
            onOpen={(id) => {
              onPath([...path, id]);
            }}
            target={targetIn(path)}
            {...shared}
          />
        </section>
      )}
    </div>
  );
}
