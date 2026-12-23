import type { Onboarding } from "@/api/onboarding-queries";
import { agentDocUrl, type AgentPage } from "@/lib/agent-docs";

// The prompt onboarding gives the person's own coding agent (docs/spec/onboarding.md, The prompt): product copy, written
// by the voice rules (docs/brand/voice.md) and filled in for this project and this factory's fact version from what
// `GET /projects/<project>/onboarding` says. It holds everything the agent needs to start: what fact is and what to do,
// the pages of the docs for agents it needs, on this factory's own address, the starter files, what to fill in, the
// check to pass with the command that runs it, and the rules for the PR. `fixPrompt` is the same work on a
// `.fact/project.yaml` that does not read.

type Facts = Pick<
  Onboarding,
  | "project"
  | "home"
  | "default_branch"
  | "task_source"
  | "runner_pool"
  | "fact_version"
  | "docs_url"
  | "check_command"
  | "starter_files"
>;

const FENCE = "```";

/** The docs the setup needs, and what each is for. */
const PAGES: [AgentPage, string][] = [
  ["fact.md", "What fact is, and its terms"],
  ["project-folder.md", "What goes in `.fact/`"],
  ["config.md", "The rules and the schema of `project.yaml`"],
  ["sandboxes.md", "What the stock image holds, and how to add to it"],
  ["check.md", "The check"],
  ["examples.md", "Examples that pass the check"],
];

function starter(facts: Facts, lead = "Start from these files"): string {
  const tasks =
    facts.task_source === "github"
      ? `Its tasks are the GitHub issues of \`${facts.home}\`.`
      : "Its tasks are fact's own, written in fact's UI.";
  const files = (facts.starter_files ?? []).map(
    (file) => `\`${file.path}\`:\n\n${FENCE}yaml\n${file.content.trimEnd()}\n${FENCE}`,
  );
  return [
    `${lead}, written for the project \`${facts.project}\`. ${tasks} Its runs go to the runner pool \`${facts.runner_pool}\`; keep it.`,
    ...files,
  ].join("\n\n");
}

function work(facts: Facts): string {
  return `What to fill in:

- In \`.fact/repo.yaml\`, the setup, lint, test and build commands. Take them from the CI workflows first (\`.github/workflows/\`), as those are known to pass there, then from the package manifests and the README. Leave a command empty rather than guess it.
- When a command needs what fact's stock image lacks (a database, a toolchain, a system package), give the project a sandbox of its own, built on the stock image, as the docs describe.

Before you push, run fact's check at this factory's version. It needs only \`uv\`, nothing of fact installed:

${FENCE}sh
${facts.check_command}
${FENCE}

Fix what it names and run it again until it passes.

Then:

- Change only \`.fact/\`. Nothing else in the repository.
- Push it on a branch of its own and open a pull request on \`${facts.default_branch}\`.
- Tell me in plain words what you chose and why: each command and where you found it, and what you left out.

fact reads the file once the pull request is merged.`;
}

function docs(facts: Facts): string {
  const pages = PAGES.map(([page, use]) => `- ${use}: ${agentDocUrl(facts.docs_url, page)}`);
  return `fact's docs for agents, at the version this factory runs (fact ${facts.fact_version}):

${pages.join("\n")}

Read them before you write anything, and write for that version only. For a workflow of the project's own, which most projects do not need, read ${agentDocUrl(facts.docs_url, "workflows.md")} too.`;
}

/** The prompt that writes the home's first `.fact/`. */
export function setupPrompt(facts: Facts): string {
  return [
    `You are setting up fact on \`${facts.home}\`, in this checkout. fact is a software factory: it turns a repository's tasks into reviewed pull requests, running coding agents through the workflows its \`.fact/\` folder names. Your job is to write that folder so fact can run this project's tasks.`,
    docs(facts),
    starter(facts),
    work(facts),
  ].join("\n\n");
}

/** The prompt that fixes a `.fact/project.yaml` fact cannot read, `problem` being what fact says of it. */
export function fixPrompt(facts: Facts, problem: string): string {
  return [
    `fact cannot read the \`.fact/\` on \`${facts.default_branch}\` of \`${facts.home}\`, in this checkout, so the project \`${facts.project}\` is not live yet. fact is a software factory: it turns a repository's tasks into reviewed pull requests, running coding agents through the workflows \`.fact/\` names. Your job is to fix \`.fact/\` so fact can read it.`,
    `What fact says:\n\n${FENCE}text\n${problem}\n${FENCE}`,
    docs(facts),
    starter(facts, "If the folder is beyond repair, start again from these files"),
    work(facts),
  ].join("\n\n");
}
