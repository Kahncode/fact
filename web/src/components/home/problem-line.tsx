import { Link } from "@tanstack/react-router";
import { Fragment } from "react";

import type { Schemas } from "@/api/client";
import { CodeSpans } from "@/components/code-spans";
import { apiDate, formatDateTime, formatExact } from "@/lib/format";

// A project problem's line in its banner (docs/spec/project-problems.md, The banner): what is wrong first, then the
// whole error; the file, the commit and the checks it names are links. All of it is the API's data.

type Problem = Schemas["ProjectProblem"];
type ProblemLink = Schemas["ProblemLink"];

/** A link to GitHub, or the name alone when its page is not known. */
function Named({ link }: { link: ProblemLink }) {
  if (!link.url) return link.text;
  return (
    <a href={link.url} target="_blank" rel="noreferrer" className="text-sage-ink hover:underline">
      {link.text}
    </a>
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
function PausedLine({ project, problem }: { project: string; problem: Problem }) {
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

/** A usage reserve's pause says its end in the reader's time zone, from its own field. */
function ReserveLine({ until, pool, reason }: { until: Date; pool: string; reason: string }) {
  return (
    <>
      Runner pool <code>{pool}</code> paused by its usage reserve until{" "}
      <time dateTime={until.toISOString()} title={formatExact(until)}>
        {formatDateTime(until)}
      </time>
      {reason && `: ${reason}`}
    </>
  );
}

/** A red branch's line: "`main` is red in acme/app: lint and test failed on 85c997c". */
function RedLine({ problem }: { problem: Problem }) {
  const { headline, checks, commit } = problem;
  return (
    <>
      <CodeSpans text={headline} />
      {checks.length > 0 && ": "}
      {checks.map((check, index) => (
        <Fragment key={`${check.text} ${check.url ?? ""}`}>
          {index > 0 && (index === checks.length - 1 ? " and " : ", ")}
          <Named link={check} />
        </Fragment>
      ))}
      {commit && (
        <>
          {checks.length > 0 ? " failed on " : " on "}
          <Named link={commit} />
        </>
      )}
    </>
  );
}

/** A repository GitHub refuses fact: its Inbox item, which leads to Check access, then the error. */
function AccessLine({ project, problem }: { project: string; problem: Problem }) {
  return (
    <>
      <CodeSpans text={problem.headline} />
      {problem.notification_id != null && (
        <>
          {" "}
          <Link
            to="/projects/$project/inbox"
            params={{ project }}
            search={{ item: problem.notification_id }}
            className="text-sage-ink hover:underline"
          >
            See the refusal
          </Link>
        </>
      )}
      {problem.error && (
        <>
          {": "}
          <CodeSpans text={problem.error} />
        </>
      )}
    </>
  );
}

export function ProblemLine({ project, problem }: { project: string; problem: Problem }) {
  const { headline, file, error } = problem;
  if (problem.case === "project_paused") return <PausedLine project={project} problem={problem} />;
  if (problem.case === "access_refused") return <AccessLine project={project} problem={problem} />;
  if (problem.case === "default_branch_red") return <RedLine problem={problem} />;
  if (problem.case === "pool_reserve" && problem.paused_until && problem.pool) {
    const pool = problem.pool.split("/").at(-1) ?? problem.pool;
    return (
      <ReserveLine until={apiDate(problem.paused_until)} pool={pool} reason={problem.reason} />
    );
  }
  // what follows a sentence follows it; anything else is introduced by a colon
  const separator = headline.endsWith(".") ? " " : ": ";
  return (
    <>
      <CodeSpans text={headline} />
      {file && (
        <>
          {separator}
          <Named link={file} />
        </>
      )}
      {error && (
        <>
          {file ? ": " : separator}
          <CodeSpans text={error} />
        </>
      )}
    </>
  );
}
