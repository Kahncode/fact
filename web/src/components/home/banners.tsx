import { useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { projectProblemsQuery } from "@/api/queries";
import { LiftBudget, Resume, ToSettings } from "@/components/home/problem-actions";
import { FixWithAi } from "@/components/needs-you/fix-with-ai";
import { Callout, type CalloutTone } from "@/components/ui/callout";
import { useAllowed } from "@/lib/access";
import { apiDate, formatDateTime, formatExact } from "@/lib/format";
import { LOGIN_PATH } from "@/lib/session";

// The banners at the top of every page of a project (docs/spec/project-problems.md, Project problems): its most severe
// problem's, and a project seen read only: by an anonymous visitor of a public project, or by a signed-in viewer.

type Problem = Schemas["ProjectProblem"];

const PROBLEM_TONES: Record<Problem["severity"], CalloutTone> = {
  error: "error",
  warning: "attention",
  info: "neutral",
};

/** A line with its `code` spans, as the API writes a machine's or a pool's name. */
/** Text whose backticked parts are code: `studio-mac` reads as a <code> span. */
export function CodeSpans({ text }: { text: string }) {
  return (
    <>
      {text.split("`").map((part, index) =>
        // the parts never reorder: their position is their identity
        index % 2 === 1 ? <code key={index}>{part}</code> : part,
      )}
    </>
  );
}

/** The problem's action, an admin's: none for a factory problem, which the factory's admins fix. */
function ProblemAction({ project, problem }: { project: string; problem: Problem }) {
  switch (problem.case) {
    case "config_refused":
      return problem.refusal ? (
        <FixWithAi project={project} fix={{ refusal: problem.refusal, error: problem.detail }} />
      ) : null;
    case "deprecated_config":
      return <FixWithAi project={project} fix={{ refusal: undefined, error: problem.detail }} />;
    case "no_runner":
      return <ToSettings project={project}>Connect a runner</ToSettings>;
    case "runner_problem":
      return <ToSettings project={project}>Open Runners</ToSettings>;
    case "pool_misconfigured":
      return (
        <>
          {problem.refusal && (
            <FixWithAi
              project={project}
              fix={{ refusal: problem.refusal, error: problem.detail, raised: true }}
            />
          )}
          <Resume project={project} paused={problem.case} pool={problem.pool} />
        </>
      );
    case "pool_reserve":
    case "pool_paused":
    case "project_paused":
      return <Resume project={project} paused={problem.case} pool={problem.pool} />;
    case "budget_reached":
      return <LiftBudget project={project} />;
    default:
      return null;
  }
}

/**
 * The top of every page of a project with a problem (docs/spec/project-problems.md, Project problems): its most
 * severe one alone, styled by its severity, gone once its cause is; its action for an admin only. The project's Inbox
 * lists them all. A paused project's is its case 9.
 */
export function ProblemBanner({ project }: { project: string }) {
  const { admin } = useAllowed();
  const problem = useQuery(projectProblemsQuery(project)).data?.[0];
  if (!problem) return null;
  return (
    <Callout
      banner
      tone={PROBLEM_TONES[problem.severity]}
      {...((problem.case === "project_paused" || problem.case === "budget_reached") && {
        icon: "held",
      })}
      role="status"
      className="sm:px-6"
      actions={admin && <ProblemAction project={project} problem={problem} />}
    >
      <ProblemTitle project={project} problem={problem} />
    </Callout>
  );
}

/** How many of the paused project's runs or chats are open, linking to them. */
function OpenCount({ project, count, of }: { project: string; count: number; of: "run" | "chat" }) {
  return (
    <Link
      to={of === "run" ? "/projects/$project/runs" : "/projects/$project/chats"}
      params={{ project }}
      className="text-sage-ink hover:underline"
    >
      {count} {count === 1 ? of : `${of}s`}
    </Link>
  );
}

/** A paused project's line, with what is still open in it; nothing about it when nothing is. */
function PausedTitle({ project, problem }: { project: string; problem: Problem }) {
  const runs = problem.open_runs ?? 0;
  const chats = problem.open_chats ?? 0;
  return (
    <>
      <span className="font-semibold">{project} is paused</span>: fact starts nothing by itself.
      {(runs > 0 || chats > 0) && (
        <>
          {" "}
          {runs > 0 && <OpenCount project={project} count={runs} of="run" />}
          {runs > 0 && chats > 0 && " and "}
          {chats > 0 && <OpenCount project={project} count={chats} of="chat" />} still open.
        </>
      )}
    </>
  );
}

/** A repository GitHub refuses fact: the line links its Inbox item, which holds the error and leads to Check access. */
function AccessTitle({ project, problem }: { project: string; problem: Problem }) {
  return (
    <>
      <CodeSpans text={problem.title} />
      {problem.notification_id != null && (
        <>
          {" "}
          <Link
            to="/projects/$project/inbox"
            params={{ project }}
            search={{ item: problem.notification_id }}
            className="text-sage-ink hover:underline"
          >
            See the error
          </Link>
        </>
      )}
    </>
  );
}

/** A problem's line; a usage reserve's pause says its end in the local time zone, from its own field. */
function ProblemTitle({ project, problem }: { project: string; problem: Problem }) {
  if (problem.case === "project_paused") return <PausedTitle project={project} problem={problem} />;
  if (problem.case === "access_refused") return <AccessTitle project={project} problem={problem} />;
  if (problem.case !== "pool_reserve" || !problem.paused_until || !problem.pool) {
    return <CodeSpans text={problem.title} />;
  }
  const until = apiDate(problem.paused_until);
  const pool = problem.pool.split("/").at(-1);
  return (
    <>
      Runner pool <code>{pool}</code> paused by its usage reserve until{" "}
      <time dateTime={until.toISOString()} title={formatExact(until)}>
        {formatDateTime(until)}
      </time>
      {problem.reason && `: ${problem.reason}`}
    </>
  );
}

/** The top of every page of a public project an anonymous visitor reads: Sign in comes back to this page. */
export function PublicViewBanner() {
  const { href } = useLocation();
  return (
    <Callout
      banner
      tone="neutral"
      icon="makePublic"
      role="status"
      className="sm:px-6"
      actions={
        <Link to={LOGIN_PATH} search={{ redirect: href }} className="text-sage-ink hover:underline">
          Sign in
        </Link>
      }
    >
      <span className="font-semibold">Public view, read only.</span> Sign in to interact.
    </Callout>
  );
}

/** Where the demo's banner links: the site it is the demo of. */
export const DEMO_SITE = "https://sofact.dev";

/**
 * The public view's banner in the demo (docs/spec/demo.md, The demo): what the visitor looks at, and no sign-in, as
 * the demo has none; its link goes back to the site.
 */
export function DemoBanner() {
  return (
    <Callout
      banner
      tone="neutral"
      icon="makePublic"
      role="status"
      className="sm:px-6"
      actions={
        <a href={DEMO_SITE} className="text-sage-ink hover:underline">
          sofact.dev
        </a>
      }
    >
      <span className="font-semibold">Demo:</span> a static snapshot of fact building fact, edited
      to show every state. Read only.
    </Callout>
  );
}

/** The top of every page of a project a signed-in person only reads: their access comes from GitHub, so no sign-in. */
export function ViewerBanner() {
  return (
    <Callout banner tone="neutral" icon="user" role="status" className="sm:px-6">
      <span className="font-semibold">Read only.</span> You can view this project. Your access comes
      from GitHub: write access to its repository lets you act here.
    </Callout>
  );
}
