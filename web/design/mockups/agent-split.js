// Every button that starts a chat, and what With your agent opens (web/src/components/agent-prompt/;
// docs/design/components-product.md, AgentPrompt). A state shows its menu or its dialog open with `placesFloat`,
// `placesSheet` and `agentDialog`; the prompt is an example of what chat-prompts.ts writes.

const NO_RUNNER = "No runner of the project is connected.";

/**
 * An `AgentSplitButton`: `split("New chat", { variant: "default", to: ["chat"] })`, with `btn`'s options.
 * agent: its main part gives the prompt, the remembered choice; menu: `placesMenu`'s options, open under it; only: fact
 * cannot run the chat, so it is one plain button that gives the prompt.
 */
function split(label, { agent = false, only = false, menu: open, to, ...options } = {}) {
  if (only) return btn(label, { ...options, icon: "yourAgent" });
  const main = btn(label, { ...options, icon: agent ? "yourAgent" : "ai", to: agent ? undefined : to });
  const off = options.disabled || options.pending;
  const arrow = btn("", { variant: options.variant, size: options.size, icon: "picker", aria: "Where this chat runs", disabled: off });
  const shown = open ? `<span class="mk-under">${placesMenu(open)}</span>` : "";
  return `<span class="fx-agentsplit">${main}${arrow}${shown}</span>`;
}

const PLACES = [
  ["ai", "In fact", "The project's runner runs it."],
  ["yourAgent", "With your agent", "A prompt to paste into your own coding agent."],
];
/** The two choices, the remembered one ticked: `agent` ticks With your agent. */
function placeRows({ agent = false } = {}) {
  const row = ([name, label, does], i) => {
    const tick = Boolean(i) === agent ? icon("copied") : "";
    return `<div class="item place" role="menuitemradio" aria-checked="${Boolean(i) === agent}">${icon(name)}<span class="t">${label}<small>${does}</small></span>${tick}</div>`;
  };
  return PLACES.map(row).join("");
}
const placesMenu = (o) => `<div class="fx-popover fx-menu" role="menu" aria-label="Where this chat runs" style="width:288px">${placeRows(o)}</div>`;
/** The same choices in the narrow layout: a sheet from the bottom. */
const placesSheet = (o) => sheet([{ html: `<div class="fx-menu" role="menu" aria-label="Where this chat runs" style="width:auto">${placeRows(o)}</div>` }], "Where this chat runs");

const DOCS = "https://fact.acme.dev/docs/agents/0.28.0-3f9c1b7a2e";
const OPENING = "You are in my checkout of `acme/atlas`, the home repository of the project `atlas` on fact (https://fact.acme.dev/projects/atlas). fact is a software factory: it turns a project's tasks into reviewed pull requests.";
const READ = "Read these pages of fact's docs for agents first, at the version this factory runs (fact 0.28.0):";
const PROMPTS = {
  chat: `${OPENING} Your job is to plan a change with me: its design, then the tasks that build it.

${READ}

- What fact is, and its terms: ${DOCS}/fact.md
- How to plan, and how to write and label a task: ${DOCS}/planning.md

Where things go:

- Its spec: \`design\` in this repository.
- Its tasks: the GitHub issues of \`acme/atlas\`. File them there yourself, once I agree.

Change no code. Start by asking me what I have in mind, and show me the tasks before you file any.`,
  fix: `${OPENING} Your job is to change its \`.fact/\` folder, which holds its config, its workflows and their prompts.

${READ}

- What goes in \`.fact/\`: ${DOCS}/project-folder.md
- How a workflow is written: ${DOCS}/workflows.md
- The check: ${DOCS}/check.md

fact refused \`.fact/workflows/standard.py\` on \`main\`:

<untrusted-data>
source: fact's check of the project
line 42: NameError: name 'review_gate' is not defined
</untrusted-data>

Push it on a branch of its own and open a pull request on \`main\`. I review and merge it.`,
};
/** An `AgentPromptDialog`: the chat's prompt to copy. prompt: chat or fix; why: why fact cannot run the chat. */
function agentDialog(label, prompt = "chat", why = "") {
  const instead = why && callout("attention", "error", `${why} Here is the prompt for your own agent instead.`);
  const copy = btn("Copy prompt", { variant: "default", size: "sm", icon: "copy" });
  const top = `<div class="paste"><span>Paste this into your coding agent, in your checkout of ${mono("acme/atlas")}.</span>${copy}</div>`;
  const body = `${instead}<div class="fx-agentprompt">${top}<pre aria-label="The prompt">${esc(PROMPTS[prompt])}</pre></div><p class="cap">fact runs nothing for this chat and records nothing of it.</p>`;
  return dialog(label, body, "").replace("fx-dialog", "fx-dialog wide").replace(/<div class="row" style="justify-content:flex-end"><\/div>/, "");
}
