import { useMemo, useState, type CSSProperties } from "react";

import { OutputToolbar, StreamNote } from "@/components/output/output-toolbar";
import { Icon } from "@/components/icons";
import { CopyButton } from "@/components/ui/copy-button";
import { Input } from "@/components/ui/input";
import { VirtualList } from "@/components/output/virtual-list";
import { parseAnsi, stripAnsi, type AnsiSegment } from "@/lib/ansi";
import { useOutputStream, type StepAttempt } from "@/lib/output-stream";

// A step attempt's log (docs/spec/11-ui-and-notifications.md, Step output): ANSI colors, line numbers, search,
// follow while the step runs, download. It reads the output stream from the start and keeps up as lines arrive.

const LINE_PX = 20;
const asLine = (line: string) => line;

function css(segment: AnsiSegment): CSSProperties {
  const { style } = segment;
  return {
    color: style.color,
    backgroundColor: style.background,
    fontWeight: style.bold ? 700 : undefined,
    opacity: style.dim ? 0.7 : undefined,
    fontStyle: style.italic ? "italic" : undefined,
    textDecoration: style.underline ? "underline" : undefined,
  };
}

function highlight(text: string, query: string) {
  if (!query) return text;
  const parts: (string | { match: string })[] = [];
  const lower = text.toLowerCase();
  let at = 0;
  for (let found = lower.indexOf(query, at); found >= 0; found = lower.indexOf(query, at)) {
    parts.push(text.slice(at, found), { match: text.slice(found, found + query.length) });
    at = found + query.length;
  }
  parts.push(text.slice(at));
  return parts.map((part, i) =>
    typeof part === "string" ? (
      part
    ) : (
      <mark key={i} className="rounded-xs bg-status-waiting/40 text-inherit">
        {part.match}
      </mark>
    ),
  );
}

function LogLine({ number, line, query }: { number: number; line: string; query: string }) {
  return (
    <div className="flex w-max min-w-full font-mono text-xs leading-5 whitespace-pre">
      <span className="sticky left-0 w-14 shrink-0 bg-paper-sunken pr-3 text-right text-muted-foreground select-none">
        {number}
      </span>
      <span>
        {parseAnsi(line).map((segment, i) => (
          <span key={i} style={css(segment)}>
            {highlight(segment.text, query)}
          </span>
        ))}
      </span>
    </div>
  );
}

/** The lines holding `needle` (lower case), by index; the tail counts as the line after the last. */
function useMatches(items: readonly string[], count: number, tail: string, needle: string) {
  return useMemo(() => {
    if (!needle) return [];
    const found: number[] = [];
    const holds = (line: string) => stripAnsi(line).toLowerCase().includes(needle);
    for (let i = 0; i < count; i++) if (holds(items[i] ?? "")) found.push(i);
    if (tail && holds(tail)) found.push(count);
    return found;
  }, [items, count, tail, needle]);
}

function SearchBox({
  query,
  onQuery,
  onStep,
  position,
}: {
  query: string;
  onQuery: (query: string) => void;
  onStep: (by: number) => void;
  position: string;
}) {
  return (
    <>
      <Input
        type="search"
        size="sm"
        icon={<Icon name="search" />}
        aria-label="Search the log"
        placeholder="Search"
        value={query}
        onChange={(event) => {
          onQuery(event.target.value);
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") onStep(event.shiftKey ? -1 : 1);
        }}
        className="w-40"
      />
      {query && (
        <span className="font-mono text-xs text-muted-foreground" aria-live="polite">
          {position}
        </span>
      )}
    </>
  );
}

export function LogView({
  step,
  live,
  download,
}: {
  step: StepAttempt;
  live: boolean;
  download: string;
}) {
  const output = useOutputStream(step, "log", asLine);
  const [follow, setFollow] = useState(live); // a finished log opens at its start
  const [query, setQuery] = useState("");
  const [current, setCurrent] = useState(0);
  const { items, count, tail } = output;
  const total = count + (tail ? 1 : 0);
  const needle = query.toLowerCase();
  const matches = useMatches(items, count, tail, needle);
  const at = Math.min(current, matches.length - 1);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <OutputToolbar
        state={output.state}
        follow={follow}
        onFollowChange={setFollow}
        download={download}
      >
        <SearchBox
          query={query}
          onQuery={(next) => {
            setQuery(next);
            setCurrent(0);
            if (next) setFollow(false);
          }}
          onStep={(by) => {
            if (matches.length === 0) return;
            setFollow(false);
            setCurrent((at + by + matches.length) % matches.length);
          }}
          position={matches.length ? `${String(at + 1)} of ${String(matches.length)}` : "No match"}
        />
      </OutputToolbar>
      <StreamNote state={output.state} empty={total === 0} what="log" />
      {total > 0 && (
        // the copy button in a column of its own, clear of the list's scrollbars
        <div className="flex min-h-64 flex-1 items-start rounded-md border bg-paper-sunken/60">
          <VirtualList
            label="Log lines"
            count={total}
            estimate={LINE_PX}
            follow={follow && output.state !== "ended"}
            onFollowChange={setFollow}
            scrollTo={matches[at]}
            className="min-w-0 flex-1 self-stretch"
            renderRow={(index) => (
              <LogLine
                number={index + 1}
                line={index < count ? (items[index] ?? "") : tail}
                query={needle}
              />
            )}
          />
          <CopyButton
            text={() =>
              [...items.slice(0, count), ...(tail ? [tail] : [])].map(stripAnsi).join("\n")
            }
            label="Copy the log"
            className="m-0.5 shrink-0"
          />
        </div>
      )}
    </div>
  );
}
