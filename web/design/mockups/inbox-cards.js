// Inbox: the Needs you cards that are not a gate's (web/src/components/needs-you/): a held task's, a human task's, a
// review's, a forgotten chat's, a red branch's and a refused version's, and a filed idea's green card. Each takes the
// pane's options: { keys, phone, readOnly, dropping, admin }.
(() => {
  const { needsCard, cardActions, noteField, tile } = INBOX;
  const DO_THE_TASK = "Do what the task says, then choose Done.";
  const instructions = (o) => noteField("Instructions (optional)", "What you did or found, and what the agent should do next.", { disabled: o.readOnly });
  const chat = (o, label = "Chat") => split(label, { size: "sm", disabled: o.readOnly, to: o.readOnly ? undefined : ["chat"] });

  /** `DropForm`, under the buttons: an optional reason, then Drop. */
  const dropForm = () =>
    card(`<label class="fx-label">Reason (optional)</label>${textarea("Done elsewhere, out of scope, a duplicate…", { rows: 2 })}<span class="fx-help">fact closes the task as not planned, with your reason in its comment.</span><div class="row" style="gap:8px">${btn("Drop", { variant: "destructive", size: "sm", icon: "drop" })}${btn("Cancel", { variant: "ghost", size: "sm" })}</div>`, "compact");

  INBOX.cards = {
    /** `HeldCard` after a run's end: the stage that ended it, Reschedule, the last run, the step, Chat. */
    heldByRun: (o) =>
      needsCard({
        look: "instruction",
        reason: "<b>Wait for CI</b> still not passing after 2 attempts.",
        body: instructions(o),
        actions: cardActions(btn("Reschedule", { variant: "default", size: "sm", icon: "retry", disabled: o.readOnly }), btn("Open the last run", { size: "sm", icon: "runs", to: ["run"] }) + btn("Open the step", { size: "sm", icon: "failed", to: ["run"] }), chat(o), o),
      }),

    /** `HeldCard` with no run: a hold set by hand, Done and Chat. */
    heldNoRun: (o) =>
      needsCard({ look: "action", reason: DO_THE_TASK, body: instructions(o), actions: btn("Done", { variant: "default", size: "sm", icon: "done", disabled: o.readOnly }) + chat(o) }),

    /** `HumanTaskCard`: Done closes the task, Drop opens its form under the card, Chat. */
    human: (o) =>
      needsCard({
        look: "action",
        reason: DO_THE_TASK,
        body: o.dropping ? dropForm() : "",
        actions: cardActions(btn("Done", { variant: "default", size: "sm", icon: "done", disabled: o.readOnly }), o.dropping ? "" : btn("Drop", { variant: "destructive", size: "sm", icon: "drop", disabled: o.readOnly }), chat(o), o),
      }),

    /** `ReviewCard`: its reasons, Review PR #n on GitHub, the run. */
    review: (reasons, o) =>
      needsCard({
        look: "prs_ready",
        reason: "The pull request waits for your review.",
        body: reasons,
        actions: cardActions(btn("Review PR #418", { variant: "default", size: "sm", icon: "pr" }), btn("Open the run", { size: "sm", icon: "runs", to: ["run"] }), "", o),
      }),

    /** `ChatOpenCard`: a chat nobody wrote in for 24 hours keeps a ready task from starting. */
    chatOpen: (o) =>
      needsCard({
        look: "chat_open",
        reason: "Nobody wrote in this chat for 24 hours, and the task does not start while it is open. Open the chat to go on, or discard it so the task can start.",
        actions: cardActions(btn("Open chat", { variant: "default", size: "sm", icon: "ai", to: ["chat"] }), btn("Discard chat", { size: "sm", icon: "delete", disabled: o.readOnly }), "", o),
      }),

    /** `RedBranchCard`: the failed checks as sent, and Plan, which opens a new chat with them prefilled. */
    redBranch: (o) =>
      needsCard({
        look: "default_branch_red",
        reason: "The default branch is red.",
        message: "Commit 85c997c on main of acme/atlas failed these checks (<a href=\"#\">https://github.com/acme/atlas/commit/85c997c</a>):\n\n- test (2/2): <a href=\"#\">https://github.com/acme/atlas/actions/runs/1290</a>\n- lint: <a href=\"#\">https://github.com/acme/atlas/actions/runs/1291</a>",
        actions: split("Plan", { size: "sm", disabled: o.readOnly, to: o.readOnly ? undefined : ["chat"] }),
      }),

    /** `ProblemCard` of a pool fact paused for a machine not set up: what it lacks, and Resume (an admin's). */
    misconfigured: (o) =>
      needsCard({
        look: "pool_paused",
        reason: "Fix the machine as the error says, then resume the pool. Its runs wait and go on from there.",
        message: "runner <code>studio-mac</code>: harness codex needs CODEX_API_KEY, which is not set there: run <code>fact runner configure</code> on the machine, or on GitHub runners, set it in the repository's Actions secrets",
        actions: o.readOnly ? "" : btn("Resume", { size: "sm", icon: "start" }),
      }),
    /** `ProblemCard` of a pool fact paused for an error a workflow's code raised: Fix with AI and Resume (an admin's). */
    codeError: (o) =>
      needsCard({
        look: "pool_paused",
        reason: "Fix the workflow's code, then resume the pool. The task then starts again in a new run.",
        message: ".fact/workflows/standard.py, line 41: TypeError: Workflow.gate() got an unexpected keyword argument 'level'",
        actions: o.readOnly ? "" : split("Fix with AI", { variant: "destructive", size: "sm", to: ["chat"], ...o.start }) + btn("Resume", { size: "sm", icon: "start" }),
      }),
    /** `RefusalCard` of a project's problem: the error as sent, Fix with AI (an admin's) and the file at the refused SHA. */
    refusal: (o) => {
      const fix = split("Fix with AI", { variant: "destructive", size: "sm", disabled: o.readOnly || o.admin === false, to: o.readOnly ? undefined : ["chat"], ...o.start });
      return needsCard({
        look: "error",
        reason: "Fix `.fact/` in acme/atlas. This ends once a fixed version loads.",
        message: "`.fact/workflows/standard.py`, line 42: NameError: name 'review_gate' is not defined",
        actions: cardActions(fix, btn("Open .fact/workflows/standard.py", { size: "sm", after: "external" }), "", o),
      });
    },

    /** `FiledCard`: a filed idea, in green: "Idea.", the task's first lines, Plan and Drop. */
    idea: (o) => {
      const line = `<p class="fx-nline">${tile("task_filed", true)}<span><b>Idea.</b> A run left this for later.</span></p>`;
      const text = `<p class="fx-reading">Scrubbing a long transcript blocks the API's event loop for up to a second. Move it to a thread.</p>`;
      const actions = `<div class="row" style="gap:8px">${split("Plan", { size: "sm", disabled: o.readOnly, to: o.readOnly ? undefined : ["chat"] })}${btn("Drop", { variant: "destructive", size: "sm", icon: "drop", disabled: o.readOnly })}</div>`;
      return `<section aria-label="Idea" class="fx-callout success fx-ncard">${line}${text}${actions}</section>`;
    },
  };
})();
