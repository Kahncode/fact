import type { Schemas } from "@/api/client";
import { gateSection } from "@/components/agent-prompt/gate-prompt";
import type { ChoiceLabels } from "@/components/needs-you/gate-choice";
import { fixMessage, type Fix } from "@/components/needs-you/fix-message";
import { agentDocUrl, type AgentPage } from "@/lib/agent-docs";
import { homeBranch } from "@/lib/github";
import { trackerUrl } from "@/lib/task-key";
import { UNTRUSTED_NOTE, UNTRUSTED_OPEN, untrustedBlock } from "@/lib/untrusted";

// The prompt of a chat run with the person's own agent (docs/spec/ui-chats.md, In fact or with your agent): the one place
// that writes each of them, from what the chat in fact would have started from. The agent works in the person's
// checkout and knows nothing of fact, so a prompt says what fact is, writes the context out whole and links the pages
// of the docs for agents it needs. None holds a token: the agent asks the person for one, as the API page says.
// Product copy, by the voice rules (docs/brand/voice.md).

/** Text somebody else wrote that goes with a message, and where it came from. */
interface Attached {
  source: string;
  text: string;
}

/** What a chat is about: all a button says, the rest being read once its dialog opens (`usePromptFacts`). */
export type ChatSubject =
  /** New chat, or one about something fact knows (a red branch). */
  | { chat: "plan"; message?: string; attached?: Attached }
  /** Plan or Chat on a task; `held` is why it waits for a person. */
  | { chat: "task"; taskKey: string; held?: string | undefined }
  /** AI edit: a fix, a message (New experiment, Ship), or neither (the agent speaks first). */
  | { chat: "edit"; fix?: Fix; message?: string; attached?: Attached | undefined }
  | {
      chat: "gate";
      runId: string;
      gateId: string;
      question: string;
      /** A choice's own button names. */
      labels?: ChoiceLabels | undefined;
    }
  | { chat: "analyze"; experiment: string; description: string; variants: string[] }
  | { chat: "analyze_comparison"; id: number; experiment: string; variants: string[] };

/** What every prompt is written from: the project, and this factory's version, docs and check. */
export interface PromptFacts {
  project: Schemas["ProjectDetail"];
  version: Pick<Schemas["VersionOut"], "fact_version" | "agents">;
  /** The chat's task, or its gate's run's. */
  task?: Pick<Schemas["TaskDetail"], "key" | "title" | "body" | "acceptance_criteria"> | undefined;
  /** The gate's run. */
  run?: Pick<Schemas["RunDetail"], "task_key" | "prs"> | undefined;
}

/** The factory's own address, which its docs are on. */
export function factoryUrl(facts: PromptFacts): string {
  return new URL(facts.version.agents.docs_url).origin;
}

function page(facts: PromptFacts, name: AgentPage): string {
  return agentDocUrl(facts.version.agents.docs_url, name);
}

function docs(facts: PromptFacts, pages: [AgentPage, string][]): string {
  const lines = pages.map(([name, use]) => `- ${use}: ${page(facts, name)}`);
  return `Read these pages of fact's docs for agents first, at the version this factory runs (fact ${facts.version.fact_version}):\n\n${lines.join("\n")}`;
}

function opening(facts: PromptFacts, job: string): string {
  const { name, home_repo } = facts.project;
  return `You are in my checkout of \`${home_repo}\`, the home repository of the project \`${name}\` on fact (${factoryUrl(facts)}/projects/${encodeURIComponent(name)}). fact is a software factory: it turns a project's tasks into reviewed pull requests. ${job}`;
}

/** How to call the API as the person: never a token here, the docs say how the person makes one. */
function calling(facts: PromptFacts, right: "Read" | "Read and write"): string {
  return `Call fact's API as me, with the API token in the environment variable \`FACT_API_TOKEN\`. Never print it. If it is not set, ask me to make one with the right **${right}** and walk me through it, as ${page(facts, "api.md")} says.`;
}

function attached(found: Attached | undefined): string[] {
  return found ? [untrustedBlock(found.source, found.text)] : [];
}

interface Settings {
  task_source?: { repo: string } | null;
  planning?: { direct_paths?: string[] };
}

/** Where the project's spec is and where its tasks are filed, from its config; when it does not read, where to look. */
function places(facts: PromptFacts): string {
  const settings = facts.project.settings as Settings | null | undefined;
  const others = facts.project.repositories
    .map((repository) => repository.full_name)
    .filter((name) => name.toLowerCase() !== facts.project.home_repo.toLowerCase());
  const also = others.length
    ? [
        `- Its other repositories: ${others.map((name) => `\`${name}\``).join(", ")}. Ask me where their checkouts are when you need them.`,
      ]
    : [];
  if (!settings) {
    return [
      "- Its spec: the paths under `planning.direct_paths` in `.fact/project.yaml`.",
      "- Its tasks: the issues of the repository under `task_source` in the same file.",
      ...also,
    ].join("\n");
  }
  const paths = settings.planning?.direct_paths ?? [];
  const spec = paths.length
    ? `${paths.map((path) => `\`${path}\``).join(", ")} in this repository`
    : "`.fact/project.yaml` names no place for it, so ask me where it goes";
  const tasks = settings.task_source
    ? `the GitHub issues of \`${settings.task_source.repo}\`. File them there yourself, once I agree`
    : "fact's own, which only a chat in fact can create. Give me each one's title and body, to paste there";
  return [`- Its spec: ${spec}.`, `- Its tasks: ${tasks}.`, ...also].join("\n");
}

const PLANNING_PAGES: [AgentPage, string][] = [
  ["fact.md", "What fact is, and its terms"],
  ["planning.md", "How to plan, and how to write and label a task"],
];

function planPrompt(facts: PromptFacts, chat: Extract<ChatSubject, { chat: "plan" }>): string[] {
  return [
    opening(
      facts,
      "Your job is to plan a change with me: its design, then the tasks that build it.",
    ),
    docs(facts, PLANNING_PAGES),
    `Where things go:\n\n${places(facts)}`,
    ...(chat.message ? [chat.message, ...attached(chat.attached)] : []),
    chat.message
      ? "Change no code. Ask me what the repository does not answer, and show me the tasks before you file any."
      : "Change no code. Start by asking me what I have in mind, and show me the tasks before you file any.",
  ];
}

/** The task, its text whole; a gate's whose task could not be read names it alone. */
function taskText(facts: PromptFacts, taskKey: string): string[] {
  const { task } = facts;
  const url = `${factoryUrl(facts)}/projects/${encodeURIComponent(facts.project.name)}/tasks/${encodeURIComponent(taskKey)}`;
  const tracker = trackerUrl(taskKey);
  const where = `The task is \`${taskKey}\` (${tracker ? `${tracker}, in fact ${url}` : url}).`;
  if (!task) return [where];
  const criteria = task.acceptance_criteria.map((each) => `- ${each}`).join("\n");
  const text = [task.title, task.body, criteria && `Acceptance criteria:\n${criteria}`];
  return [where, untrustedBlock(`task ${taskKey}`, text.filter(Boolean).join("\n\n"))];
}

function taskPrompt(facts: PromptFacts, chat: Extract<ChatSubject, { chat: "task" }>): string[] {
  const held = chat.held
    ? [
        untrustedBlock("why fact holds the task", chat.held),
        "fact holds this task until I answer it in fact. Help me settle what it waits for. If a run follows, write me the instructions it needs, to paste there.",
      ]
    : [];
  return [
    opening(
      facts,
      "Your job is to talk one of its tasks through with me, and to plan it if I ask.",
    ),
    docs(facts, PLANNING_PAGES),
    ...taskText(facts, chat.taskKey),
    ...held,
    `Where things go, if we plan:\n\n${places(facts)}`,
    "Change no code. Read what the task touches, tell me where it stands and what you recommend, then ask me what I want. Show me any task before you file it.",
  ];
}

function editAsk(facts: PromptFacts, chat: Extract<ChatSubject, { chat: "edit" }>): string[] {
  if (chat.fix) {
    const { refusal, error } = chat.fix;
    const message = fixMessage({
      refusal,
      error: untrustedBlock("fact's check of the project", error),
      home: facts.project.home_repo,
      factVersion: facts.version.fact_version,
      check: facts.version.agents.check_command,
    });
    return [message];
  }
  if (chat.message) return [chat.message, ...attached(chat.attached)];
  return [
    "Read the folder, tell me what in it is out of date, and ask me what I would like to change.",
  ];
}

function editPrompt(facts: PromptFacts, chat: Extract<ChatSubject, { chat: "edit" }>): string[] {
  const branch = homeBranch(facts.project);
  return [
    opening(
      facts,
      "Your job is to change its `.fact/` folder, which holds its config, its workflows and their prompts.",
    ),
    docs(facts, [
      ["project-folder.md", "What goes in `.fact/`"],
      ["config.md", "The rules and the schema of `project.yaml`, experiments included"],
      ["workflows.md", "How a workflow is written"],
      ["sdk.md", "Every name of the SDK"],
      ["sandboxes.md", "Sandboxes"],
      ["check.md", "The check"],
    ]),
    ...editAsk(facts, chat),
    `Before you push, run fact's check from the repository's root. It needs only \`uv\`, nothing of fact installed:\n\n\`\`\`sh\n${facts.version.agents.check_command}\n\`\`\`\n\nFix what it names and run it again until it passes.`,
    `Then:\n\n- Change only \`.fact/\`, and nothing I did not ask for.\n- Push it on a branch of its own and open a pull request on \`${branch}\`. I review and merge it.\n- Tell me in plain words what you changed and why.`,
  ];
}

function analyzePrompt(
  facts: PromptFacts,
  chat: Extract<ChatSubject, { chat: "analyze" }>,
): string[] {
  const api = `${factoryUrl(facts)}/api/v1`;
  const project = encodeURIComponent(facts.project.name);
  const name = encodeURIComponent(chat.experiment);
  return [
    opening(facts, `Your job is to analyze its experiment \`${chat.experiment}\`.`),
    docs(facts, [
      ["fact.md", "What fact is, and its terms"],
      ["config.md", "What an experiment is"],
      ["api.md", "The API and its tokens"],
    ]),
    `The experiment runs a share of the project's runs on a variant (${chat.variants.map((each) => `\`${each}\``).join(", ") || "none declared any more"}) beside the ones that keep the default. The code that branches on it is in \`.fact/\`, at \`self.experiment("${chat.experiment}")\`.`,
    ...(chat.description ? [untrustedBlock("the experiment's description", chat.description)] : []),
    `${calling(facts, "Read")}\n\n- The experiment, its arms with their measures and scores, its exposed runs and its earlier reports: \`GET ${api}/projects/${project}/experiments/${name}\`\n- One run, with its steps, cost and pull requests: \`GET ${api}/runs/<run_id>\`\n- A run's scores: \`GET ${api}/runs/<run_id>/scores\``,
    "How to judge it:\n\n- Hold the variant against the description: what is tried, what counts as a win, what to watch.\n- Compare medians with their intervals. Intervals that overlap widely show no difference.\n- Count only exposed runs. A forced run's task was picked by a person.\n- Split by work type and complexity, and read a few runs to explain a difference you see.\n- Say how sure you are, and what more runs would settle.",
    "End with a recommendation, **continue**, **ship** or **drop**, and its main reason. Change nothing: I decide.",
  ];
}

function comparisonPrompt(
  facts: PromptFacts,
  chat: Extract<ChatSubject, { chat: "analyze_comparison" }>,
): string[] {
  const api = `${factoryUrl(facts)}/api/v1`;
  const comparison = `${api}/projects/${encodeURIComponent(facts.project.name)}/comparisons/${String(chat.id)}`;
  return [
    opening(
      facts,
      `Your job is to report on comparison ${String(chat.id)} of its experiment \`${chat.experiment}\`.`,
    ),
    docs(facts, [
      ["fact.md", "What fact is, and its terms"],
      ["config.md", "What an experiment is"],
      ["api.md", "The API and its tokens"],
    ]),
    `The comparison ran ${chat.variants.map((each) => `\`${each}\``).join(", ")} beside the default on the same benchmark tasks, past tasks replayed without opening a pull request. It ended before its last run. The code that branches on the experiment is in \`.fact/\`, at \`self.experiment("${chat.experiment}")\`.`,
    `${calling(facts, "Read")}\n\n- The comparison, with its results over every task and per task: \`GET ${comparison}\`\n- Its runs: \`GET ${comparison}/runs\`\n- One run, with its steps and cost: \`GET ${api}/runs/<run_id>\``,
    "How to judge it:\n\n- How many runs succeeded comes first. Cost, time and scores are those of the runs that succeeded.\n- Each task is compared with itself. Check whether the tasks agree.\n- A task left out counts in nothing: name it, with why.\n- Read a few runs to explain a difference you see.\n- Say how sure you are, and what more runs would settle.",
    "Rank every variant and the default, with a reason each. End with one next step, **ship**, **try on live runs**, **run more** or **drop**, and its main reason. Change nothing: I decide.",
  ];
}

function gatePrompt(facts: PromptFacts, chat: Extract<ChatSubject, { chat: "gate" }>): string[] {
  const taskKey = facts.run?.task_key;
  return [
    opening(
      facts,
      "One of its runs waits at a gate, a question only a person answers. Your job is to help me answer it.",
    ),
    docs(facts, [
      ["fact.md", "What fact is, and its terms"],
      ["api.md", "The API, its tokens and how a gate is answered"],
    ]),
    ...gateSection(chat, {
      factory: factoryUrl(facts),
      project: facts.project.name,
      prs: facts.run?.prs ?? [],
      calling: calling(facts, "Read and write"),
      task: taskKey ? taskText(facts, taskKey) : [],
    }),
  ];
}

function parts(facts: PromptFacts, chat: ChatSubject): string[] {
  switch (chat.chat) {
    case "plan":
      return planPrompt(facts, chat);
    case "task":
      return taskPrompt(facts, chat);
    case "edit":
      return editPrompt(facts, chat);
    case "gate":
      return gatePrompt(facts, chat);
    case "analyze":
      return analyzePrompt(facts, chat);
    case "analyze_comparison":
      return comparisonPrompt(facts, chat);
  }
}

/** The prompt of a chat with the person's own agent; one holding untrusted text says once, first, how to read it. */
export function chatPrompt(facts: PromptFacts, chat: ChatSubject): string {
  const [first = "", ...rest] = parts(facts, chat);
  const note = rest.some((part) => part.includes(UNTRUSTED_OPEN)) ? [UNTRUSTED_NOTE] : [];
  return [first, ...note, ...rest].join("\n\n");
}
