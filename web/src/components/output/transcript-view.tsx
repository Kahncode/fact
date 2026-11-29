import { useMemo, useState } from "react";

import { OutputToolbar, StreamNote } from "@/components/output/output-toolbar";
import {
  AnswerCard,
  ReturnedCard,
  SubagentLine,
  TextRow,
  WorkRow,
} from "@/components/output/transcript-items";
import { VirtualList } from "@/components/output/virtual-list";
import { useOutputStream } from "@/lib/output-stream";
import { buildTranscript, parseMessage, type Agent, type Item } from "@/lib/transcript";
import { cn } from "@/lib/utils";

// An agent step's transcript (docs/spec/11-ui-and-notifications.md, Step output). A subagent is one line in its
// parent's transcript; opening it shows its own transcript in a pane beside its parent's when the step panel is wide
// enough (56rem, a container query), else in its parent's place, with a breadcrumb back up, so which agent started
// which stays visible at any depth.

const ROW_PX = 40;

function agentsById(root: Agent): Map<string, Agent> {
  const found = new Map<string, Agent>();
  const walk = (agent: Agent) => {
    found.set(agent.id, agent);
    for (const item of agent.items) if (item.kind === "subagent") walk(item.agent);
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
}: {
  agent: Agent;
  opened: string | undefined;
  onOpen: (id: string) => void;
  follow: boolean;
  onFollowChange: (follow: boolean) => void;
  expanded: ReadonlySet<string>;
  onToggle: (key: string) => void;
}) {
  const returned = agent.call?.result ? agent.call : undefined;
  const items: Item[] = agent.items;
  const row = (index: number) => {
    const item = items[index];
    if (!item) return returned ? <ReturnedCard call={returned} /> : null;
    switch (item.kind) {
      case "text":
        return <TextRow role={item.role} text={item.text} />;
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
      case "answer":
        return <AnswerCard answer={item.answer} />;
    }
  };
  return (
    <VirtualList
      label={agent.id ? `Transcript of ${agent.name}` : "Transcript"}
      count={items.length + (returned ? 1 : 0)}
      estimate={ROW_PX}
      follow={follow}
      onFollowChange={onFollowChange}
      className="min-h-64 flex-1 rounded-md border bg-paper-raised px-3"
      row={row}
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
                className="text-sage-ink hover:underline"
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
}: {
  chain: Agent[];
  onPath: (path: string[]) => void;
  shared: Shared;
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
            {...shared}
          />
        </section>
      )}
    </div>
  );
}

/** Which folded work rows are open, by item key. */
function useExpanded(): [ReadonlySet<string>, (key: string) => void] {
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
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
  stepId,
  live,
  download,
}: {
  stepId: string;
  live: boolean;
  download: string;
}) {
  const output = useOutputStream(stepId, "transcript", parseMessage);
  const root = useMemo(
    () => buildTranscript(output.items, output.count),
    [output.items, output.count],
  );
  const agents = useMemo(() => agentsById(root), [root]);
  const [path, setPath] = useState<string[]>([]); // the open subagents, outermost first
  const [follow, setFollow] = useState(live);
  const [expanded, toggle] = useExpanded();
  const chain = [root, ...path.map((id) => agents.get(id)).filter((agent) => agent !== undefined)];
  const shared = {
    follow: follow && output.state !== "ended",
    onFollowChange: setFollow,
    expanded,
    onToggle: toggle,
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <OutputToolbar
        state={output.state}
        follow={follow}
        onFollowChange={setFollow}
        download={download}
      />
      <StreamNote state={output.state} empty={output.count === 0} what="transcript" />
      {output.count > 0 && (
        <Panes
          chain={chain}
          shared={shared}
          onPath={(next) => {
            setPath(next);
          }}
        />
      )}
    </div>
  );
}
