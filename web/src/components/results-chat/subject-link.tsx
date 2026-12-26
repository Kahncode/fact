import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { ResultsAbout } from "@/api/results-chat-queries";

// Links to what a chat on results is about: its page in Improve.

const NAMES = {
  comparison: "Comparison",
  experiment: "Experiment",
  benchmark: "Benchmark task",
} as const;

const STYLE = "text-sage-ink hover:underline";

export function SubjectLink({
  project,
  about: { subject, name },
  children,
}: {
  project: string;
  about: ResultsAbout;
  children: ReactNode;
}) {
  if (subject === "comparison")
    return (
      <Link
        to="/projects/$project/improve/comparisons/$id"
        params={{ project, id: name }}
        className={STYLE}
      >
        {children}
      </Link>
    );
  if (subject === "experiment")
    return (
      <Link
        to="/projects/$project/improve/experiments/$name"
        params={{ project, name }}
        className={STYLE}
      >
        {children}
      </Link>
    );
  return (
    <Link
      to="/projects/$project/improve/benchmarks/$key"
      params={{ project, key: `fact:${project}/${name}` }}
      className={STYLE}
    >
      {children}
    </Link>
  );
}

/** Improve / Comparison. */
export function SubjectCrumbs({ project, about }: { project: string; about: ResultsAbout }) {
  return (
    <>
      <Link to="/projects/$project/improve" params={{ project }} className={STYLE}>
        Improve
      </Link>
      {" / "}
      <SubjectLink project={project} about={about}>
        {NAMES[about.subject]}
      </SubjectLink>
    </>
  );
}
