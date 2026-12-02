import type { Schemas } from "@/api/client";
import { LinkifiedText } from "@/components/linkified-text";
import { Heading } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];

// How classify routed the run's change set (`fact.core.classification.Classification`, in the outputs of the step
// that labeled the PRs) and the assumptions its agent steps wrote; shown only when there is something, folded.

interface Classification {
  route: string;
  reasons?: string[]; // the payload is a step's free-form outputs: read every field with care
  signals?: { name: string }[];
  risk: string | null;
  risk_reason: string;
  door: string | null;
  door_reason: string;
}

const ROUTES: Record<string, string> = { auto_merge: "Auto-merge", human_review: "Needs a review" };
const DOORS: Record<string, string> = { one_way: "one-way door", two_way: "two-way door" };

function isClassification(value: unknown): value is Classification {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as { route?: unknown }).route === "string"
  );
}

/** The latest classification a step recorded, if any. */
function latestClassification(run: Run): Classification | null {
  for (const step of [...run.steps].reverse()) {
    const found = step.outputs?.classification;
    if (isClassification(found)) return found;
  }
  return null;
}

/** Every agent step's `assumptions`, once each, in order. */
function assumptions(run: Run): string[] {
  const found: string[] = [];
  for (const step of run.steps) {
    const listed: unknown = step.outputs?.assumptions;
    if (!Array.isArray(listed)) continue;
    for (const item of listed) {
      if (typeof item === "string" && item.trim() && !found.includes(item.trim()))
        found.push(item.trim());
    }
  }
  return found;
}

function Verdict({ classification }: { classification: Classification }) {
  const signals = (classification.signals ?? []).map((signal) => signal.name);
  const reasons = classification.reasons ?? [];
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
      <dt className="text-muted-foreground">Route</dt>
      <dd>{ROUTES[classification.route] ?? classification.route}</dd>
      <dt className="text-muted-foreground">Risk</dt>
      <dd>
        {classification.risk ?? "unknown"}
        {classification.risk_reason && (
          <>
            {" · "}
            <LinkifiedText text={classification.risk_reason} />
          </>
        )}
      </dd>
      <dt className="text-muted-foreground">Door</dt>
      <dd>
        {classification.door ? (DOORS[classification.door] ?? classification.door) : "unknown"}
        {classification.door_reason && (
          <>
            {" · "}
            <LinkifiedText text={classification.door_reason} />
          </>
        )}
      </dd>
      <dt className="text-muted-foreground">Signals</dt>
      <dd>{signals.length > 0 ? signals.join(", ") : "none"}</dd>
      {reasons.length > 0 && (
        <>
          <dt className="text-muted-foreground">Why a review</dt>
          <dd>
            <LinkifiedText text={reasons.join("; ")} />
          </dd>
        </>
      )}
    </dl>
  );
}

export function ClassificationSection({ run }: { run: Run }) {
  const classification = latestClassification(run);
  const assumed = assumptions(run);
  if (!classification && assumed.length === 0) return null;
  return (
    <details aria-label="Classification" className={cn(CARD, "group p-3")}>
      <summary className="cursor-pointer">
        <Heading level="section" className="inline">
          Classification and assumptions
        </Heading>
      </summary>
      <div className="mt-2 flex flex-col gap-2">
        {classification && <Verdict classification={classification} />}
        {assumed.length > 0 && (
          <div className="text-sm">
            <Heading level="subsection">Assumptions</Heading>
            <ul className="list-disc pl-5">
              {assumed.map((item) => (
                <li key={item}>
                  <LinkifiedText text={item} />
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </details>
  );
}
