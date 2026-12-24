import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { StepButtons } from "@/components/output/step-buttons";
import { Input } from "@/components/ui/input";
import { useNarrow } from "@/lib/narrow";

// The one search of a step's output, the log's and the transcript's (docs/spec/ui-runs.md, Step
// output): a search field in the output's bar, Enter and Shift+Enter moving to the next and previous match, and where
// the current match is ("2 of 7", "No match"). On a narrow window the field takes the row, and two buttons move between
// the matches, as a phone's keyboard has no Shift+Enter. What matches and how a move shows it is the view's own.

/** `text` with each occurrence of `needle` (lower case) marked. */
export function Highlighted({ text, needle }: { text: string; needle: string }): ReactNode {
  if (!needle) return text;
  const parts: (string | { match: string })[] = [];
  const lower = text.toLowerCase();
  let at = 0;
  for (let found = lower.indexOf(needle, at); found >= 0; found = lower.indexOf(needle, at)) {
    parts.push(text.slice(at, found), { match: text.slice(found, found + needle.length) });
    at = found + needle.length;
  }
  if (parts.length === 0) return text;
  parts.push(text.slice(at));
  // the parts never reorder: their position is their identity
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

export function SearchBox({
  label,
  query,
  onQuery,
  onStep,
  position,
}: {
  /** What it searches, for screen readers: "Search the log". */
  label: string;
  query: string;
  onQuery: (query: string) => void;
  onStep: (by: number) => void;
  position: string;
}) {
  const narrow = useNarrow();
  return (
    <>
      <Input
        type="search"
        size={narrow ? "default" : "sm"}
        autoFocus={narrow}
        icon={<Icon name="search" />}
        aria-label={label}
        placeholder="Search"
        value={query}
        onChange={(event) => {
          onQuery(event.target.value);
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") onStep(event.shiftKey ? -1 : 1);
        }}
        className={narrow ? "min-w-0 flex-1" : "w-40"}
      />
      {query && (
        <span className="font-mono text-xs text-muted-foreground" aria-live="polite">
          {position}
        </span>
      )}
      {narrow && query && <StepButtons what="match" onStep={onStep} />}
    </>
  );
}
