import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { projectQuery, versionQuery } from "@/api/queries";
import { OpenPools } from "@/components/admin/open-pools";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { fixMessage } from "@/components/needs-you/fix-message";
import { AI_EDIT_ADMINS } from "@/components/settings/ai-edit";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useAllowed } from "@/lib/access";
import { EDIT_CHAT } from "@/lib/chats";
import { isFactory } from "@/lib/factory";
import { sentence } from "@/lib/format";
import { homeBranch } from "@/lib/github";

// A refused version's card (docs/spec/project-problems.md, Refusals): whose problem it is and how to fix it,
// by its `refusal.class`. A project's problem leads to the file to fix at the refused SHA; access to the project's
// Settings. A project's problem leads with Fix with AI: its AI edit, the first message prefilled from the refusal and
// sent only by Send (an admin's, as Settings' AI edit). A factory problem (`factory`, `machine`) says no change in a project fixes it and who does, and never
// sends a project's maintainers into its `.fact/` for it, but for a pool or harness the project could name another of;
// it links to Admin's Pools.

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

function External({
  href,
  primary,
  children,
}: {
  href: string;
  primary?: boolean;
  children: ReactNode;
}) {
  return (
    <Button size="sm" variant={primary ? "destructive" : "secondary"} asChild>
      <a href={href} target="_blank" rel="noreferrer">
        {children}
        <Icon name="external" />
      </a>
    </Button>
  );
}

/** The cause and subject of a factory problem, from its key (`factory_refused:<cause>:<subject>`, `machine_refused:...`). */
function refusalCause(key: string | undefined): { cause: string; subject: string } {
  const parts = (key ?? "").split(":");
  if (parts[0] === "factory_refused")
    return { cause: parts[1] ?? "", subject: parts.slice(2).join(":") };
  if (parts[0] === "machine_refused") return { cause: parts.at(-1) ?? "", subject: "" };
  return { cause: "", subject: "" };
}

/** Fix with AI: opens the project's AI edit with `message` prefilled; nothing starts before Send. An admin's.
 * Off while `message` is not ready (the factory's version not loaded yet): it never opens without that version. */
function FixWithAi({ project, message }: { project: string; message: string | undefined }) {
  const { admin } = useAllowed();
  const navigate = useNavigate();
  const button = (
    <Button
      size="sm"
      variant="destructive"
      disabled={!admin || message === undefined}
      onClick={() => {
        if (message === undefined) return;
        void navigate({
          to: "/projects/$project/chats/$key",
          params: { project, key: EDIT_CHAT },
          search: { message },
        });
      }}
    >
      <Icon name="ai" />
      Fix with AI
    </Button>
  );
  if (admin) return button;
  // A disabled button shows no tooltip of its own: its focusable wrapper carries it.
  return (
    <Tooltip content={AI_EDIT_ADMINS}>
      <TooltipTarget>{button}</TooltipTarget>
    </Tooltip>
  );
}

function ProjectRefusal({
  refusal,
  error,
  project,
}: {
  refusal: Refusal;
  error: string;
  project: string | undefined;
}) {
  const known = useProject(project);
  const factVersion = useQuery(versionQuery).data?.fact_version;
  const file = refusal.file ?? FACT_DIR;
  // the factory's own `.fact/` ships with fact: nothing of it is edited from the UI
  const fix = known && !isFactory(known.name);
  return (
    <NeedsYouCard
      reason={`Fix \`.fact/\` in ${known?.home_repo ?? project ?? "its home"}. This ends once a fixed version loads.`}
    >
      {fix && (
        <FixWithAi
          project={known.name}
          message={
            factVersion
              ? fixMessage({ refusal, error, home: known.home_repo, factVersion })
              : undefined
          }
        />
      )}
      {known && (
        <External href={githubUrl(known, refusal.home_sha, file, refusal.line)} primary={!fix}>
          Open {file}
        </External>
      )}
    </NeedsYouCard>
  );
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
    case "pool":
    case "harness": {
      const what = cause === "pool" ? "runner pool" : "harness";
      return {
        problem: `${what} \`${subject}\` is not in the factory's settings`,
        fixes: [
          `provide ${what} \`${subject}\` in the factory's settings`,
          `or name one the factory has in the project's \`${PROJECT_YAML}\``,
        ],
      };
    }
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
  // only a pool or a harness can the project name another of: its config is then a fix too
  const other = (cause === "pool" || cause === "harness") && known;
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
      <OpenPools />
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
}: {
  refusal: Refusal;
  refusalKey: string | undefined;
}) {
  const { cause } = refusalCause(refusalKey);
  const runner = refusal.worker === "runner" && refusal.machine_id;
  const machine = runner ? `\`${refusal.machine_id ?? ""}\`` : "worker `control`";
  const worker = runner
    ? `runner \`${refusal.machine_id ?? ""}\`${refusal.pool ? ` of pool \`${refusal.pool}\`` : ""}`
    : "worker `control`";
  const problem = MACHINE_PROBLEMS[cause] ?? "a project version cannot be loaded";
  return (
    <NeedsYouCard
      reason={`${sentence(worker)}: ${problem}. It is in the factory: no change in a project fixes it.`}
      body={
        <p>
          {FIXED_BY} on that machine: {machineFix(cause, machine)}.
        </p>
      }
    >
      <OpenPools />
    </NeedsYouCard>
  );
}

/** The card of a refused version, by its class. */
export function RefusalCard({
  refusal,
  refusalKey,
  error,
  project,
}: {
  refusal: Refusal;
  /** Its notification's body: the error, whole. */
  error: string;
  /** Its notification's dedupe key: a factory problem's cause and subject. */
  refusalKey: string | undefined;
  project: string | undefined;
}) {
  switch (refusal.class) {
    case "project":
      return <ProjectRefusal refusal={refusal} error={error} project={project} />;
    case "access":
      return <AccessRefusal project={project} />;
    case "factory":
      return <FactoryRefusal refusal={refusal} refusalKey={refusalKey} />;
    case "machine":
      return <MachineRefusal refusal={refusal} refusalKey={refusalKey} />;
  }
}
