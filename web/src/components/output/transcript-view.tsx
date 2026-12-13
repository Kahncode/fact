import { useEffect, useMemo, useState } from "react";

import { NoticeRow } from "@/components/output/notice-row";
import { OutputToolbar, StreamNote } from "@/components/output/output-toolbar";
import { Highlighted, SearchBox } from "@/components/output/search-box";
import {
  FailedEndRow,
  NumberedRow,
  ReturnedCard,
  SubagentLine,
  TextRow,
  UsageLine,
  WorkRow,
  type Highlight,
  type Mark,
} from "@/components/output/transcript-items";
import { VirtualList } from "@/components/output/virtual-list";
import type { CallPlace } from "@/lib/files-edited";
import type { StreamState } from "@/lib/output-stream";
import type { Agent, Item } from "@/lib/transcript";
import { matchPosition, stepMatch } from "@/lib/search";
import { searchTranscript, transcriptErrors, type Place } from "@/lib/transcript-places";
import { cn } from "@/lib/utils";
import { CARD } from "@/components/ui/surface";

// An agent step's transcript (docs/spec/11-ui-and-notifications.md, Step output), from fact's transcript events, with
// the usage they reported last in its bar beside its Download menu (the events, the raw transcript). A subagent is one line in its
// parent's transcript; opening it shows its own transcript in a pane beside its parent's when the step panel is wide
// enough (56rem, a container query), else in its parent's place, with a breadcrumb back up, so which agent started
// which stays visible at any depth. Each pane numbers its own rows. The bar searches the transcript (the log's
// search) and, when there are errors (failed tool calls, `error` notices, the step's own failure), steps through them
// with `N errors ‹ ›`: a move opens the subagent and the folded line holding it, opens the call, brings it to the
// middle and highlights it (an error for a moment, a search match while it is current), and stops following. The
// step's output (`StepOutput`) reads the stream, as its other tabs derive from it too; `focus` opens the transcript at
// a tool call (a file of the Files edited tab).

const ROW_PX = 40;
const ERROR_HIGHLIGHT_MS = 2500;

/** A place moved to: brought into view, and highlighted while `highlight` is set. `n` counts the moves. */
interface Target {
  place: Place;
  highlight: Highlight | undefined;
  n: number;
}

function agentsById(root: Agent): Map<string, Agent> {
  const found = new Map<string, Agent>();
  const walk = (agent: Agent) => {
    found.set(agent.id, agent);
    for (const item of agent.items) if (item.itemType === "subagent") walk(item.agent);
  };
  walk(root);
  return found;
}

/** The errors each subagent's transcript holds, by its id. */
function errorsByAgent(errors: readonly Place[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const place of errors)
    for (const id of place.path) counts.set(id, (counts.get(id) ?? 0) + 1);
  return counts;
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
  follow,
  onFollowChange,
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
  follow: boolean;
  onFollowChange: (follow: boolean) => void;
  expanded: ReadonlySet<string>;
  onToggle: (key: string) => void;
  openCalls: ReadonlySet<string>;
  onCallOpen: (id: string, open: boolean) => void;
  errors: ReadonlyMap<string, number>;
  mark: Mark;
  /** A place in this pane moved to. */
  target: Target | undefined;
}) {
  const returned = agent.call?.result ? agent.call : undefined;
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
      label={agent.id ? `Transcript of ${agent.name}` : "Transcript"}
      count={items.length + (returned || end !== undefined ? 1 : 0)}
      estimate={ROW_PX}
      follow={follow}
      onFollowChange={onFollowChange}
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

type Shared = Pick<
  Parameters<typeof Pane>[0],
  | "cwd"
  | "failure"
  | "follow"
  | "onFollowChange"
  | "expanded"
  | "onToggle"
  | "openCalls"
  | "onCallOpen"
  | "errors"
  | "mark"
>;

/** The parent's transcript, and beside it the open subagent's: `chain` runs from the step's session to it. */
function Panes({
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

/** A set of keys, each toggled or added. */
function useKeys(
  initial: string | undefined,
): [ReadonlySet<string>, (key: string, on?: boolean) => void] {
  const [keys, setKeys] = useState<ReadonlySet<string>>(
    () => new Set(initial === undefined ? [] : [initial]),
  );
  const set = (key: string, on?: boolean) => {
    setKeys((current) => {
      const next = new Set(current);
      if (on ?? !next.has(key)) next.add(key);
      else next.delete(key);
      return next;
    });
  };
  return [keys, set];
}

/** `N errors ‹ ›`: the transcript's errors, the previous and the next, wrapping at the ends. */
export function ErrorStepper({ count, onStep }: { count: number; onStep: (by: number) => void }) {
  const step =
    "inline-flex h-full items-center px-1.5 text-sm transition-colors hover:bg-status-failed/10 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none";
  return (
    <div
      role="group"
      aria-label="Errors"
      className="inline-flex h-7 items-center overflow-hidden rounded-md border border-status-failed/40 text-xs font-semibold text-status-failed"
    >
      <span className="px-2.5">
        {count} {count === 1 ? "error" : "errors"}
      </span>
      <span className="flex h-full border-l border-status-failed/30">
        <button
          type="button"
          aria-label="Previous error"
          className={step}
          onClick={() => {
            onStep(-1);
          }}
        >
          ‹
        </button>
        <button
          type="button"
          aria-label="Next error"
          className={step}
          onClick={() => {
            onStep(1);
          }}
        >
          ›
        </button>
      </span>
    </div>
  );
}

export function TranscriptView({
  root,
  state,
  count,
  live,
  download,
  raw,
  focus,
  failure,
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
  /** The step's outcome when it failed: an error, shown after the session's last row. */
  failure?: string | undefined;
}) {
  const agents = useMemo(() => agentsById(root), [root]);
  const errors = useMemo(() => transcriptErrors(root, failure !== undefined), [root, failure]);
  const errorCounts = useMemo(() => errorsByAgent(errors), [errors]);
  // the open subagents, outermost first
  const [path, setPath] = useState<string[]>(() => focus?.path ?? []);
  const [follow, setFollow] = useState(live && !focus);
  const [expanded, setExpanded] = useKeys(focus?.key);
  const [openCalls, setOpenCall] = useKeys(undefined);
  const [target, setTarget] = useState<Target | undefined>(() =>
    focus
      ? { place: { path: focus.path, index: focus.index }, highlight: undefined, n: 0 }
      : undefined,
  );
  const [errorAt, setErrorAt] = useState<number>();
  const [query, setQuery] = useState("");
  const [matchAt, setMatchAt] = useState(0);
  const needle = query.toLowerCase();
  const matches = useMemo(() => searchTranscript(root, needle), [root, needle]);
  const at = Math.min(matchAt, matches.length - 1);
  const chain = [root, ...path.map((id) => agents.get(id)).filter((agent) => agent !== undefined)];

  // an error stays highlighted for a moment
  useEffect(() => {
    if (target?.highlight?.tone !== "error") return;
    const n = target.n;
    const timer = setTimeout(() => {
      setTarget((current) => (current?.n === n ? { ...current, highlight: undefined } : current));
    }, ERROR_HIGHLIGHT_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [target]);

  const go = (place: Place, tone: Highlight["tone"]) => {
    setPath(place.path);
    if (place.work !== undefined) setExpanded(place.work, true);
    if (place.call !== undefined) setOpenCall(place.call, true);
    setTarget((current) => ({ place, highlight: { tone }, n: (current?.n ?? 0) + 1 }));
    setFollow(false);
  };

  const shared: Shared = {
    cwd: root.cwd,
    failure,
    follow: follow && state !== "ended",
    onFollowChange: setFollow,
    expanded,
    onToggle: setExpanded,
    openCalls,
    onCallOpen: setOpenCall,
    errors: errorCounts,
    mark: needle ? (text: string) => <Highlighted text={text} needle={needle} /> : undefined,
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
        <SearchBox
          label="Search the transcript"
          query={query}
          onQuery={(next) => {
            setQuery(next);
            setMatchAt(0);
            const first = searchTranscript(root, next.toLowerCase())[0];
            if (first) go(first, "match");
            else if (target?.highlight?.tone === "match")
              setTarget({ ...target, highlight: undefined });
          }}
          onStep={(by) => {
            if (matches.length === 0) return;
            const next = stepMatch(at, by, matches.length);
            setMatchAt(next);
            const place = matches[next];
            if (place) go(place, "match");
          }}
          position={matchPosition(at, matches.length)}
        />
        {errors.length > 0 && (
          <ErrorStepper
            count={errors.length}
            onStep={(by) => {
              const next =
                errorAt === undefined
                  ? by > 0
                    ? 0
                    : errors.length - 1
                  : stepMatch(errorAt, by, errors.length);
              setErrorAt(next);
              const place = errors[next];
              if (place) go(place, "error");
            }}
          />
        )}
        {root.usage && <UsageLine usage={root.usage} />}
      </OutputToolbar>
      <StreamNote state={state} empty={count === 0} what="transcript" />
      {count > 0 && (
        <Panes
          chain={chain}
          shared={shared}
          target={target}
          onPath={(next) => {
            setPath(next);
          }}
        />
      )}
    </div>
  );
}
