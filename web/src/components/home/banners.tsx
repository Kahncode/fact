import { useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { projectProblemsQuery } from "@/api/queries";
import { PlanRedBranch } from "@/components/home/plan-red-branch";
import { LiftBudget, Resume, ToSettings } from "@/components/home/problem-actions";
import { ProblemLine } from "@/components/home/problem-line";
import { Icon } from "@/components/icons";
import { FixWithAi } from "@/components/needs-you/fix-with-ai";
import { BannerLine } from "@/components/ui/banner-line";
import { Button } from "@/components/ui/button";
import {
  Callout,
  CALLOUT_ICON_TONES,
  CALLOUT_ICONS,
  type CalloutTone,
} from "@/components/ui/callout";
import { useAllowed } from "@/lib/access";
import type { IconName } from "@/lib/icons";
import { LOGIN_PATH } from "@/lib/session";
import { cn } from "@/lib/utils";

// The banners at the top of every page of a project (docs/spec/project-problems.md, Project problems): its
// problems', and a project seen read only: by an anonymous visitor of a public project, or by a signed-in viewer.

type Problem = Schemas["ProjectProblem"];

const PROBLEM_TONES: Record<Problem["severity"], CalloutTone> = {
  error: "error",
  warning: "attention",
  info: "neutral",
};

/**
 * The problem's actions, an admin's, but Plan (whoever may write): the first shows at every width, the second with
 * the whole line. None for a factory problem, which the factory's admins fix.
 */
function problemActions(
  project: string,
  problem: Problem,
  { admin, write }: { admin: boolean; write: boolean },
): { first?: ReactNode; second?: ReactNode } {
  if (problem.case === "default_branch_red") {
    return {
      first: write && (
        <PlanRedBranch project={project} title={problem.title} detail={problem.detail} />
      ),
    };
  }
  if (!admin) return {};
  switch (problem.case) {
    case "config_refused":
      return {
        first: problem.refusal && (
          <FixWithAi project={project} fix={{ refusal: problem.refusal, error: problem.detail }} />
        ),
      };
    case "deprecated_config":
      return {
        first: <FixWithAi project={project} fix={{ refusal: undefined, error: problem.detail }} />,
      };
    case "no_runner":
      return { first: <ToSettings project={project}>Connect a runner</ToSettings> };
    case "runner_problem":
    case "sign_ins_differ":
      return { first: <ToSettings project={project}>Open Runners</ToSettings> };
    case "pool_misconfigured": {
      const resume = <Resume project={project} paused={problem.case} pool={problem.pool} />;
      if (!problem.refusal) return { first: resume };
      return {
        first: (
          <FixWithAi
            project={project}
            fix={{ refusal: problem.refusal, error: problem.detail, raised: true }}
          />
        ),
        second: resume,
      };
    }
    case "pool_reserve":
    case "pool_paused":
    case "project_paused":
      return { first: <Resume project={project} paused={problem.case} pool={problem.pool} /> };
    case "budget_reached":
      return { first: <LiftBudget project={project} /> };
    default:
      return {};
  }
}

/** What tells one problem from another, so a line shown whole stays with its problem. */
const problemKey = (problem: Problem) =>
  problem.dedupe_key ?? `${problem.case} ${problem.machine_id ?? ""} ${problem.title}`;

const toneOf = (problem: Problem) => PROBLEM_TONES[problem.severity];

const iconOf = (problem: Problem): IconName =>
  problem.case === "project_paused" || problem.case === "budget_reached"
    ? "held"
    : CALLOUT_ICONS[toneOf(problem)];

/** "+2 more" ("+2" on a phone), which opens the other problems under the first. */
function MoreProblems({
  count,
  open,
  onToggle,
}: {
  count: number;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <Button
      size="sm"
      variant="ghost"
      aria-label={`+${String(count)} more`}
      aria-expanded={open}
      onClick={onToggle}
    >
      <span>
        +{count}
        <span className="max-sm:hidden"> more</span>
      </span>
      <Icon name="picker" className={cn(open && "rotate-180")} />
    </Button>
  );
}

/**
 * The top of every page of a project with a problem (docs/spec/project-problems.md, The banner): its most severe one
 * on one line, styled by its severity, gone once its cause is, and "+2 more", which opens the others under it. Closed
 * at each page load.
 */
export function ProblemBanner({ project }: { project: string }) {
  const allowed = useAllowed();
  const problems = useQuery(projectProblemsQuery(project)).data;
  const [openFor, setOpenFor] = useState<string>();
  const [first, ...others] = problems ?? [];
  if (!first) return null;
  const open = openFor === project;
  const { first: action, second } = problemActions(project, first, allowed);
  return (
    <Callout
      key={`${project} ${problemKey(first)}`}
      banner
      tone={toneOf(first)}
      icon={iconOf(first)}
      role="status"
      className="sm:px-6"
      actions={action}
      second={second}
      end={
        others.length > 0 && (
          <MoreProblems
            count={others.length}
            open={open}
            onToggle={() => {
              setOpenFor(open ? undefined : project);
            }}
          />
        )
      }
      under={
        open &&
        others.map((problem) => {
          const actions = problemActions(project, problem, allowed);
          return (
            <BannerLine
              key={`${project} ${problemKey(problem)}`}
              icon={iconOf(problem)}
              iconClassName={CALLOUT_ICON_TONES[toneOf(problem)]}
              actions={actions.first}
              second={actions.second}
              className="border-t"
            >
              <ProblemLine project={project} problem={problem} />
            </BannerLine>
          );
        })
      }
    >
      <ProblemLine project={project} problem={first} />
    </Callout>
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
