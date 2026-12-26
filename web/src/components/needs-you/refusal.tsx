import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { projectQuery } from "@/api/queries";
import { ToSettings } from "@/components/home/problem-actions";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { Button } from "@/components/ui/button";
import { useAllowed } from "@/lib/access";
import { sentence } from "@/lib/format";
import { homeBranch } from "@/lib/github";

// A refusal's card in the Inbox (docs/spec/project-problems.md, Refusals): whose problem it is and how to fix it, by its
// `refusal.class`. Access leads to the project's Settings. A `factory` problem says no change in a project fixes it and
// who does, and never sends a project's maintainers into its `.fact/` for it, but for a harness the project could name
// another of. A `machine` problem's fix is on that machine. A `project` one is in its project's banner alone.

type Refusal = Schemas["Refusal"];
type Project = Schemas["ProjectOut"];

const FIXED_BY = "Whoever runs the factory fixes it";
const FACT_DIR = ".fact/";
const PROJECT_YAML = ".fact/project.yaml";

function useProject(name: string | null | undefined): Project | undefined {
  const known = useQuery({ ...projectQuery(name ?? ""), enabled: Boolean(name) });
  return name ? known.data : undefined;
}

/** A file or folder of the project's home on GitHub, at the refused SHA (its default branch when unknown). */
function githubUrl(
  project: Project,
  sha: string | null | undefined,
  path: string,
  line?: number | null,
) {
  const ref = sha ?? homeBranch(project);
  if (path === FACT_DIR) return `https://github.com/${project.home_repo}/tree/${ref}/.fact`;
  return `https://github.com/${project.home_repo}/blob/${ref}/${path}${line ? `#L${String(line)}` : ""}`;
}

function External({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Button size="sm" variant="secondary" asChild>
      <a href={href} target="_blank" rel="noreferrer">
        {children}
        <Icon name="external" />
      </a>
    </Button>
  );
}

/** The cause and subject of a factory's or a machine's problem, from its key (`factory_refused:<cause>:<subject>`, `machine_refused:...`). */
function refusalCause(key: string | undefined): { cause: string; subject: string } {
  const parts = (key ?? "").split(":");
  if (parts[0] === "factory_refused")
    return { cause: parts[1] ?? "", subject: parts.slice(2).join(":") };
  if (parts[0] === "machine_refused") return { cause: parts.at(-1) ?? "", subject: "" };
  return { cause: "", subject: "" };
}

function AccessRefusal({ project }: { project: string | undefined }) {
  return (
    <NeedsYouCard reason="GitHub does not let fact reach one of the project's repositories. Check the GitHub App's access to them.">
      {project && (
        <Button size="sm" asChild>
          <Link to="/projects/$project/settings" params={{ project }}>
            <Icon name="settings" />
            Check access
          </Link>
        </Button>
      )}
    </NeedsYouCard>
  );
}

/** A factory setting's problem in a few words, and the fixes whoever runs the factory has. */
function factoryProblem(cause: string, subject: string): { problem: string; fixes: string[] } {
  switch (cause) {
    case "harness":
      return {
        problem: `harness \`${subject}\` is not in the factory's settings`,
        fixes: [
          `provide harness \`${subject}\` in the factory's settings`,
          `or name one the factory has in the project's \`${PROJECT_YAML}\``,
        ],
      };
    case "fact_version":
      return {
        problem: `a project needs fact \`${subject}\`, newer than this factory runs`,
        fixes: ["upgrade the factory to a version that range includes"],
      };
    case "shared_home":
      return {
        problem: `two projects share the home \`${subject}\``,
        fixes: ["remove one of them from the factory, or give it a home of its own"],
      };
    default:
      return {
        problem: "a factory setting refuses a project version",
        fixes: ["fix the setting the error below names, in the factory's settings"],
      };
  }
}

function FactoryRefusal({
  refusal,
  refusalKey,
}: {
  refusal: Refusal;
  refusalKey: string | undefined;
}) {
  const { cause, subject } = refusalCause(refusalKey);
  const { problem, fixes } = factoryProblem(cause, subject);
  const known = useProject(refusal.project);
  // only a harness can the project name another of: its config is then a fix too
  const other = cause === "harness" && known;
  return (
    <NeedsYouCard
      reason={`${sentence(problem)}. It is in the factory: no change in a project fixes it.`}
      body={
        <p>
          {FIXED_BY}: {fixes.join(", ")}.
        </p>
      }
    >
      {other && (
        <External href={githubUrl(known, refusal.home_sha, refusal.file ?? PROJECT_YAML)}>
          Open {PROJECT_YAML}
        </External>
      )}
    </NeedsYouCard>
  );
}

const MACHINE_PROBLEMS: Record<string, string> = {
  docker: "Docker is not available",
  git: "git cannot reach a project's home",
  filesystem: "a disk or file-system error",
};

/** The fix on the machine, by its cause. */
function machineFix(cause: string, machine: string): string {
  switch (cause) {
    case "docker":
      return `start Docker Desktop on ${machine}`;
    case "git":
      return `check that ${machine} reaches GitHub (its network, its git)`;
    case "filesystem":
      return `free disk space or fix the file system on ${machine}`;
    default:
      return `fix what the error below says on ${machine}`;
  }
}

function MachineRefusal({
  refusal,
  refusalKey,
  project,
}: {
  refusal: Refusal;
  refusalKey: string | undefined;
  project: string | undefined;
}) {
  const { admin } = useAllowed();
  const { cause } = refusalCause(refusalKey);
  const machine = `\`${refusal.machine_id ?? ""}\``;
  const pool = refusal.pool ? ` of pool \`${refusal.pool}\`` : "";
  const problem = MACHINE_PROBLEMS[cause] ?? "a project version cannot be loaded";
  return (
    <NeedsYouCard
      reason={`Runner ${machine}${pool}: ${problem}. No change in \`${FACT_DIR}\` fixes it.`}
      body={<p>Whoever runs it fixes it on that machine: {machineFix(cause, machine)}.</p>}
    >
      {project && admin && <ToSettings project={project}>Open Runners</ToSettings>}
    </NeedsYouCard>
  );
}

/** The card of a refused version, by its class. */
export function RefusalCard({
  refusal,
  refusalKey,
  project,
}: {
  refusal: Refusal;
  /** Its notification's dedupe key: a factory problem's cause and subject. */
  refusalKey: string | undefined;
  project: string | undefined;
}) {
  switch (refusal.class) {
    case "project":
      return null; // no Inbox holds it: the project's banner does
    case "access":
      return <AccessRefusal project={project} />;
    case "factory":
      return <FactoryRefusal refusal={refusal} refusalKey={refusalKey} />;
    case "machine":
      return <MachineRefusal refusal={refusal} refusalKey={refusalKey} project={project} />;
  }
}
