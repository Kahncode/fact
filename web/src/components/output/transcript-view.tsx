import { useMemo, useState } from "react";

import { NoticeRow } from "@/components/output/notice-row";
import { OutputToolbar, StreamNote } from "@/components/output/output-toolbar";
import {
  ReturnedCard,
  SubagentLine,
  TextRow,
  UsageLine,
  WorkRow,
} from "@/components/output/transcript-items";
import { VirtualList } from "@/components/output/virtual-list";
import type { CallPlace } from "@/lib/files-edited";
import type { StreamState } from "@/lib/output-stream";
import type { Agent, Item } from "@/lib/transcript";
import { cn } from "@/lib/utils";
import { CARD } from "@/components/ui/surface";

// An agent step's transcript (docs/spec/11-ui-and-notifications.md, Step output), from fact's transcript events, with
// the usage they reported last in its bar beside the downloads of the events and of the raw transcript. A subagent is one line in its
// parent's transcript; opening it shows its own transcript in a pane beside its parent's when the step panel is wide
// enough (56rem, a container query), else in its parent's place, with a breadcrumb back up, so which agent started
// which stays visible at any depth. The step's output (`StepOutput`) reads the stream, as its other tabs derive from it
// too; `focus` opens the transcript at a tool call (a file of the Files edited tab).

const ROW_PX = 40;

function agentsById(root: Agent): Map<string, Agent> {
  const found = new Map<string, Agent>();
  const walk = (agent: Agent) => {
    found.set(agent.id, agent);
    for (const item of agent.items) if (item.itemType === "subagent") walk(item.agent);
  };
  walk(root);
  return found;
}

function Pane({
  agent,
  opened,
  onOpen,
  follow,
  onFollowChange,
  expanded,
  onToggle,
  scrollTo,
}: {
  agent: Agent;
  opened: string | undefined;
  onOpen: (id: string) => void;
  follow: boolean;
  onFollowChange: (follow: boolean) => void;
  expanded: ReadonlySet<string>;
  onToggle: (key: string) => void;
  scrollTo?: number | undefined;
}) {
  const returned = agent.call?.result ? agent.call : undefined;
  const items: Item[] = agent.items;
  const row = (index: number) => {
    const item = items[index];
    if (!item) return returned ? <ReturnedCard call={returned} /> : null;
    switch (item.itemType) {
      case "text":
        return <TextRow role={item.role} text={item.text} />;
      case "notice":
        return <NoticeRow notice={item.notice} />;
      case "work":
        return (
          <WorkRow
            calls={item.calls}
            open={expanded.has(item.key)}
            onToggle={() => {
              onToggle(item.key);
            }}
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
          />
        );
    }
  };
  return (
    <VirtualList
      label={agent.id ? `Transcript of ${agent.name}` : "Transcript"}
      count={items.length + (returned ? 1 : 0)}
      estimate={ROW_PX}
      follow={follow}
      onFollowChange={onFollowChange}
      scrollTo={scrollTo}
      className={cn(CARD, "min-h-64 flex-1 px-3")}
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

type Shared = Pick<
  Parameters<typeof Pane>[0],
  "follow" | "onFollowChange" | "expanded" | "onToggle"
>;

/** The parent's transcript, and beside it the open subagent's: `chain` runs from the step's session to it. */
function Panes({
  chain,
  onPath,
  shared,
  scrollTo,
}: {
  chain: Agent[];
  onPath: (path: string[]) => void;
  shared: Shared;
  /** A row of the innermost agent's transcript to bring into view. */
  scrollTo: number | undefined;
}) {
  const path = chain.slice(1).map((agent) => agent.id);
  const child = chain.length > 1 ? chain[chain.length - 1] : undefined;
  const parent = chain[chain.length - (child ? 2 : 1)];
  if (!parent) return null;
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
            onPath([...path.slice(0, child ? -1 : undefined), id]);
          }}
          scrollTo={child ? undefined : scrollTo}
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
            scrollTo={scrollTo}
            {...shared}
          />
        </section>
      )}
    </div>
  );
}

/** Which folded work rows are open, by item key. */
function useExpanded(initial: string | undefined): [ReadonlySet<string>, (key: string) => void] {
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(
    () => new Set(initial === undefined ? [] : [initial]),
  );
  const toggle = (key: string) => {
    setExpanded((keys) => {
      const next = new Set(keys);
      if (!next.delete(key)) next.add(key);
      return next;
    });
  };
  return [expanded, toggle];
}

export function TranscriptView({
  root,
  state,
  count,
  live,
  download,
  raw,
  focus,
}: {
  root: Agent;
  state: StreamState;
  /** Messages read so far. */
  count: number;
  live: boolean;
  download: string;
  /** The harness's own output, for debugging. */
  raw?: string | undefined;
  focus?: CallPlace | undefined;
}) {
  const agents = useMemo(() => agentsById(root), [root]);
  // the open subagents, outermost first
  const [path, setPath] = useState<string[]>(() => focus?.path ?? []);
  const [follow, setFollow] = useState(live && !focus);
  const [expanded, toggle] = useExpanded(focus?.key);
  const chain = [root, ...path.map((id) => agents.get(id)).filter((agent) => agent !== undefined)];
  const focused = path.join("/") === focus?.path.join("/") ? focus.index : undefined;
  const shared = {
    follow: follow && state !== "ended",
    onFollowChange: setFollow,
    expanded,
    onToggle: toggle,
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <OutputToolbar
        state={state}
        follow={follow}
        onFollowChange={setFollow}
        download={download}
        raw={raw}
      >
        {root.usage && <UsageLine usage={root.usage} />}
      </OutputToolbar>
      <StreamNote state={state} empty={count === 0} what="transcript" />
      {count > 0 && (
        <Panes
          chain={chain}
          shared={shared}
          scrollTo={focused}
          onPath={(next) => {
            setPath(next);
          }}
        />
      )}
    </div>
  );
}
