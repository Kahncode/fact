# Steering a running agent: Claude Code, Codex, and other factories and harnesses (research, 10 Dec 2026)

Read from public docs, official changelogs, source code on GitHub (pinned to a commit), the Claude Agent SDK type
definitions on npm (`@anthropic-ai/claude-agent-sdk` 0.3.337, `sdk.d.ts`), and the `claude --help` of Claude Code
2.1.336. No accounts and no logged-in pages. I tried a live run of `claude -p --input-format stream-json
--replay-user-messages` on this machine, but it was not logged in. The run showed only the shape of the replay echo, not
mid-turn behaviour. Unverified: how the Claude Code replay echo is timed for a message that arrives mid-turn; what
Devin's API, Cursor's v0 follow-up and Copilot PR comments do against a turn that is running; whether Aider kills a
running shell command on Ctrl-C; and everything marked "unverified" below. Used for the decision on how fact delivers a
person's "Add instruction" to a running step.

Short names for pinned sources used below:
- CC-CL = `https://github.com/anthropics/claude-code/blob/1f40e7335f45a434ae776bda3c8234d432e8ccdd/CHANGELOG.md`
- CODEX = `https://github.com/openai/codex/blob/d87c8990222a2310c8bd40ab4b0af1976b561331`

## Claude Code

**Mid-turn injection with stream-json input: yes, at the next tool-call boundary, inside the same turn.** This is
documented. It is not a side effect.

- Agent SDK, "Send messages to a running agent" (https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode): "A
  message you send during tool calls reaches Claude after those tool calls finish. Claude then answers it and your
  earlier message in one response. If the turn ends first, Claude starts a new turn for it."
- The `priority` field on `SDKUserMessage` sets the timing (https://code.claude.com/docs/en/agent-sdk/typescript,
  section `SDKUserMessage`):
  - `'next'`, or no `priority` field: "Claude reads the message in the same turn, as soon as the tool calls it is
    running finish. If the turn ends first, the message starts the next turn."
  - `'later'`: "Claude Code holds the message until the turn ends and sends it as a new turn."
  - `'now'` with `origin: { kind: "human" }` (v2.1.286+): "work that can continue in the background moves there, and
    Claude reads the message in the same turn". This covers shell commands, subagents and MCP calls, plus WebFetch and
    WebSearch from v2.1.287. "When Claude is only writing a response, or the work it is running can't move, Claude Code
    interrupts the turn instead and Claude reads the message next."
  - `'now'` without that origin: "Claude Code interrupts the turn and Claude reads the message next."
- The same field is in the npm types: `priority?: 'now' | 'next' | 'later'` (`sdk.d.ts` L7301). The SDK is a wrapper
  that spawns the CLI and talks stream-json on its stdin and stdout. The CLI help for `--input-format` says
  `"stream-json" (realtime streaming input)`. So these rules apply to a host that writes stream-json lines to `claude
  -p` itself. That last step is my inference, but the docs back it: changelog 2.1.299 fixes "queued prompts sent as
  content blocks over `--input-format stream-json` running together ... when merged into one turn" (CC-CL#L4357).
- Several messages can merge into one turn. The result's `user_message_uuids` lists "all members of a prompt batch ...
  then any queued user message folded into the running turn between tool rounds" (`sdk.d.ts` L6588). Each assistant
  frame carries the same list "folded into the turn before this frame" (`sdk.d.ts` L4060). This is the delivery signal:
  a uuid in that list means the model has the message.
- The result also carries `queued_turn_count`: "Greater than 0 means at least one more user turn (and result) follows
  without further input" (`sdk.d.ts` L6549). A host that stops reading at the first `result` can miss the turn its own
  message started.
- Interactive TUI, same rule: "If Claude is running tool calls, it reads the message as soon as those calls finish,
  within the same turn, and adjusts before its next step" (https://code.claude.com/docs/en/how-claude-code-works,
  "Interrupt and steer"). Queued messages "show in gray until Claude starts responding to them"
  (https://code.claude.com/docs/en/interactive-mode, "Queue messages while Claude works"). Slash commands and `!` shell
  commands are held until the turn ends.

**History in the changelog** (CC-CL):
- 0.2.75: "Hit Enter to queue up additional messages while Claude is working" (#L13119).
- 0.2.108: "You can now send messages to Claude while it works to steer Claude in real-time" (#L13065).
- Fixes for steering that did not work:
  - 1.0.84: "Claude sometimes ignoring real-time steering when wrapping up a task" (#L12668).
  - 2.0.68: "steering messages could be lost while a subagent is working" (#L12141).
  - 2.1.20: "agents sometimes ignoring user messages sent while actively working" (#L11737).
  - 2.1.205: "a message sent while Claude was working being silently lost when the turn ended at the `--max-turns`
    limit" (#L8428).
  - 2.1.301: "a tool call cut off by a message sent mid-turn during its permission check being reported to the model as
    rejected by the user" (#L4138).
- 2.1.325: the OpenTelemetry `user_prompt` event for "a message sent while tool calls run" has `delivery.mode:
  "mid_turn"` (#L2616).
- 2.1.332: "Changed SDK and `claude -p` mid-turn messages to count as the user's where feature flags aren't fetched ...
  from Opus 4.8 on; mark relayed text `isSynthetic: true`" (#L1398). So whether a mid-turn message is presented as the
  user's own has depended on version and environment.

**`--replay-user-messages` and `isReplay`.**
- `claude --help` (2.1.336): "Re-emit user messages from stdin back on stdout for acknowledgment (only works with
  --input-format=stream-json and --output-format=stream-json)". The CLI reference says the same
  (https://code.claude.com/docs/en/cli-reference).
- Added in 1.0.86: "SDK: Added `--replay-user-messages` to replay user messages back to stdout" (CC-CL#L12658). 2.0.5
  added `SDKUserMessageReplay.isReplay` "to prevent duplicate messages" (#L12519).
- 2.1.19 added "replay of `queued_command` attachment messages as `SDKUserMessageReplay` events when
  `replayUserMessages` is enabled" (#L11774). That is the form a message queued mid-turn takes when it is folded in.
- The echo is a `type: "user"` line with the original `message`, a `uuid`, `session_id`, `timestamp` and `isReplay:
  true` (type `SDKUserMessageReplay`, `sdk.d.ts` L7400-7487; my local run printed exactly this shape for both stdin
  messages).
- Caveat: nothing I found says whether the echo means "read from stdin" or "handed to the model". `user_message_uuids`
  is the documented delivery binding. Echo timing for a mid-turn message is unverified.

**`interrupt()`.**
- Python `ClaudeSDKClient.interrupt()` sends the control request `{"subtype": "interrupt"}`
  (https://github.com/anthropics/claude-agent-sdk-python/blob/8411d8eae17fd9531805be343123692d11f23b56/src/claude_agent_sdk/_internal/query.py#L857-L859;
  client method at `client.py#L308`).
- Docs: the interrupted response "ends with an `error_during_execution` result. Messages you sent before the interrupt
  that Claude hadn't read yet still reach Claude once the interrupted response ends" (streaming-vs-single-mode page).
- The receipt (`interrupt_receipt_v1`, CLI v2.1.205+) lists `still_queued` uuids that will still run. `cancel_queued:
  true` (v2.1.219+, `interrupt_cancel_queued_v1`) cancels them instead (TypeScript reference,
  `SDKControlInterruptResponse`).
- SIGINT also ends the turn. SIGTERM exits with 143, "leaves the turn that was in progress unfinished and records no
  result for it", "terminates the process tree of any Bash command that is still running" and "records the command as
  killed in the session" (https://code.claude.com/docs/en/headless, "Stop a run with SIGTERM").

**What happens to a tool call in flight.**
- TUI `Esc`: "The running tool call is canceled and Claude waits for your next instruction" (how-claude-code-works). The
  work done so far is kept.
- The shipped 2.1.336 binary contains the marker strings below. They are not in any public doc I found, and when each
  one is used is unverified.
  - `[Request interrupted by user]`
  - `[Request interrupted by user for tool use]`
  - `[Tool call did not complete: the turn was ended to deliver the message that follows. Nothing refused it; re-run it
    if still needed.]` (for a `'now'` delivery that interrupts).
- 2.1.333: "Fixed a queued message being sent without the interrupted tool's result when pressing Esc while a tool was
  running" (CC-CL#L1092). So the cancelled call is meant to get a tool result.
- With `'now'` + human origin, a WebFetch or WebSearch call is moved to the background. Its `tool_result` carries
  `tool_use_result: { detachedToolCall: true }`, and "Claude receives its result once it finishes" (TypeScript
  reference).
- PostToolUse hooks run, with 10 seconds to finish, on tool calls that finish after a send-now interrupt
  (https://code.claude.com/docs/en/hooks, "PostToolUse after an interrupt"; CC-CL#L3236).
- Side effects of a killed command are not rolled back. Nothing in the docs claims they are.
- Checkpoints: a message typed mid-turn "has no checkpoint of its own" (https://code.claude.com/docs/en/checkpointing).

**`--resume` after a cut-short turn.**
- "When you resume the session, Claude Code leaves the interrupted turn as it is, and your next prompt drives the
  conversation" (headless page).
- `CLAUDE_CODE_RESUME_INTERRUPTED_TURN=1` continues the turn instead, with the continuation message `Continue from where
  you left off.`.
- `CLAUDE_CODE_RESUME_SHOWS_CUT_OFF_CALLS=1` (v2.1.309+) keeps "interrupted tool calls, marked as cut off". Without it,
  "those calls are dropped before the turn continues" (https://code.claude.com/docs/en/env-vars).
- 2.1.265: after the previous process died while a tool was running, "the interrupted tool call is kept and marked
  interrupted" (CC-CL#L6837).

**Batch mode (what fact runs per step today).** With `--input-format text` (the default), stdin is the prompt. Nothing
can be added to that process afterwards. Mid-turn injection needs `--input-format stream-json`.

## OpenAI Codex CLI

- **App-server protocol: an explicit `turn/steer` method.**
  - The method list has `TurnSteer => "turn/steer"` and `TurnInterrupt => "turn/interrupt"`
    (CODEX/codex-rs/app-server-protocol/src/protocol/common.rs#L1208-L1217).
  - `TurnSteerParams` carries `input` and a required `expected_turn_id`: "The request fails when it does not match the
    currently active turn" (CODEX/codex-rs/app-server-protocol/src/protocol/v2/turn.rs#L330-L361). The response returns
    the `turn_id`.
  - Docs: "Call `turn/steer` to append user input to the currently in-flight turn without creating a new turn"
    (https://learn.chatgpt.com/docs/app-server, formerly developers.openai.com/codex/app-server).
  - Some turns refuse steering (`/review`, manual `/compact`): error `ActiveTurnNotSteerable`
    (CODEX/codex-rs/protocol/src/protocol.rs#L2131-L2134).
- **Where steered input enters.**
  - `inject_if_running` appends to the turn's pending input, or returns the input "if there is no active turn"
    (CODEX/codex-rs/core/src/session/inject.rs#L149-L174).
  - The turn loop drains pending input at the top of each sampling iteration, after the previous model response and its
    tools finished. The comment there: "pending_input would be something like a message the user submitted through the
    UI while the model was running" (CODEX/codex-rs/core/src/session/turn.rs#L566-L580).
  - Pending input also forces another sampling round: `needs_follow_up = model_needs_follow_up || has_pending_input`
    (same file #L743-L760).
  - So this is injection at the next tool/result boundary, like Claude Code's `'next'`.
- **Interrupt.**
  - `Op::Interrupt`: "Abort current task without terminating background terminal processes. This server sends
    `EventMsg::TurnAborted`" (CODEX/codex-rs/protocol/src/protocol.rs#L702-L704). There is also
    `InterruptIfNoPendingInput`.
  - On interrupt, pending input for that turn is cleared, then the session starts a turn for pending work
    (CODEX/codex-rs/core/src/tasks/mod.rs#L708-L740).
  - The next model request gets a `<turn_aborted>` note: "The user interrupted the previous turn on purpose. Any running
    unified exec processes may still be running in the background. If any tools/commands were aborted, they may have
    partially executed." (CODEX/codex-rs/core/src/context/turn_aborted.rs#L12).
  - App-server: `turn/interrupt` ends the turn with `status: "interrupted"` (app-server docs).
- **TUI.** The pending-input widget shows "Messages to be submitted after next tool call", then "Messages to be
  submitted at end of turn" (steers a turn refused), then "Queued follow-up inputs". There is a binding to "interrupt
  and send" the steers at once (CODEX/codex-rs/tui/src/bottom_pane/pending_input_preview.rs#L14-L22, #L102, #L133,
  #L154).
- **`codex exec`.** The prompt comes from an argument or stdin. `--json` streams `thread.started`, `turn.started`,
  `turn.completed`, `item.*`. `codex exec resume <SESSION_ID>` continues a session
  (https://learn.chatgpt.com/docs/non-interactive-mode). The docs say nothing about sending more input to a running
  `exec`. Steering runs through the app-server.

## Aider

- **No input while it works.** The main loop is `get_input()` → `run_one()` → repeat
  (https://github.com/Aider-AI/aider/blob/5dc9490bb35f9729ef2c95d00a19ccd30c26339c/aider/coders/base_coder.py#L876-L892).
  The only way to steer is Ctrl-C, then a new message.
- **Ctrl-C during the model reply.**
  - `send_message` catches `KeyboardInterrupt` (#L1489-L1491) and keeps the streamed text as the partial reply (#L1521,
    #L1543).
  - It then appends `"^C KeyboardInterrupt"` and a synthetic assistant turn `"I see that you interrupted my previous
    reply."` (#L1575-L1582).
  - Edits in the partial reply are not applied: it returns before `apply_updates()`.
  - Docs: "It's always safe to use Control-C to interrupt aider ... The partial response remains in the conversation"
    (aider/website/docs/usage/commands.md#L79-L81 at the same commit).
  - Two ^C within 2 s exit (base_coder.py#L986-L1000).
- **Ctrl-C during a shell command.** On a TTY the command runs through `pexpect ... interact()`, so ^C goes to the child
  (aider/run_cmd.py#L11-L16, #L116-L124). Output enters the chat only after "Add command output to the chat?". The exact
  behaviour is unverified.
- **What the person sees:** `^C again to exit`, the partial reply stays on screen, then a normal prompt. There is no
  queue.

## OpenHands

- **V0 controller** (deleted 2026-04-24; last at
  https://github.com/OpenHands/OpenHands/blob/18365e0323d92421ed2cc0b0d80f117056250981/openhands/controller/agent_controller.py).
  - A user `MessageAction` goes into the event stream and history while the agent runs (#L441-L473, #L525-L561).
  - `_step` waits while an action is pending (#L815-L833). So the agent reads the message at its next LLM step, and
    nothing in flight is cut.
  - Stop backfills the pending call with `'Stop button pressed. The action has not been executed.'` (#L103-L105,
    #L588-L624). PAUSED only blocks the next step.
- **V1 agent SDK**
  (https://github.com/OpenHands/software-agent-sdk/blob/1ba39e1aff61e5726e83992eef6458eeb60c9e73/openhands-sdk/openhands/sdk/conversation/impl/local_conversation.py).
  - `send_message` during `run()`: "A message sent while a step holds the state lock is saved when that step ends"
    (#L2545-L2595). The inbox is drained after each `agent.step()` (#L2930-L2938). This is the step boundary.
  - The host is told when a queued message is picked up (`_signal_pickup`, #L2792-L2818). How the GUI shows this is
    unverified.
  - `pause()`: "will take effect at the next iteration of the run loop (between agent steps)", and not during an LLM
    call (#L3740-L3769).
  - `interrupt()`: "Immediately cancel an in-flight `arun()`, including mid-LLM-call" (#L3771-L3804). In-flight tool
    calls get `"Tool call interrupted before completion. The conversation was paused."` (#L3708-L3738). Resume with
    another `run()`.

## Devin

- **Web app.** You choose: "send to interrupt it or queue to run after it finishes, as in the main chat" (release note,
  6 Nov 2026).
  - Auto-queue preference (17 Jul 2026).
  - "Queued messages are now delivered while Devin is in a long-running wait" (26 Aug 2026).
  - "When you send a message while Devin is still writing a reply, the part of the reply you already saw stays in the
    chat" (14 Oct 2026).
  - Queued messages can be edited, reordered and deleted (all at https://docs.devin.ai/release-notes/2026).
  - What an interrupt does to a tool call in flight in the web app: unverified.
- **Devin CLI** (https://docs.devin.ai/cli/changelog/stable).
  - v3000.11.92: "a message typed while Devin is working is handed to the running turn instead of waiting in the queue:
    Devin reads it at its next step, with nothing cancelled."
  - v3000.11.205: "Steering improved to immediately interrupt Devin when a new message is received, without losing
    progress on long-running terminal commands."
- **Sleep/wake.** "You can wake the session up at any time by sending another message"
  (https://docs.devin.ai/admin/billing/usage).
- **API.**
  - v1 `POST /v1/sessions/{id}/message` "to provide additional instructions"
    (https://docs.devin.ai/api-reference/v1/sessions/send-a-message-to-an-existing-devin-session).
  - v3 `.../messages`: "The session will be automatically resumed if suspended."
  - Whether an API message interrupts or queues against a working turn: unverified.

## Cursor background / cloud agents (now "Grok Build")

cursor.com/docs redirects to docs.grok.com/build. The changelog banner reads "Cursor is now Grok Build".

- **IDE.** Changelog 1.4 (https://cursor.com/changelog/1-4): "Messages will run at the next ideal time, usually after a
  tool call, versus waiting until the generation completes. ⌥+Enter ... will queue messages like before. ⌘+Enter ...
  will interrupt the agent to send the message immediately."
- **Cloud Agents API v0.** `POST /v0/agents/{id}/followup`: "Add a follow-up instruction to an existing cloud agent".
  Its behaviour while a run is active is not documented (https://docs.grok.com/build/agents-window/cloud-agent/api/v0).
  A follow-up to a stopped agent restarts it.
- **Cloud Agents API v1** (https://docs.grok.com/build/agents-window/cloud-agent/api/endpoints).
  - A plain follow-up while a run is active gets `409 agent_busy`.
  - With `delivery: "steer"`, the response is `steered`: "The prompt reaches that run at its next safe step unless the
    run ends first". Otherwise it is `queued` as the next follow-up.
  - A retry after a network error "can deliver the prompt twice".
  - "Cancellation is terminal".
- **CLI** (https://docs.grok.com/build/keyboard-shortcuts.md).
  - `Enter` queues by default. With `follow_up_behavior = "steer"`, "The turn picks up the prompt at its next tool or
    model step".
  - "Send now ... cancels the turn and sends the prompt".
  - What a cancel loses: unverified.

## GitHub Copilot coding agent

- **Steering in the session view:** "Copilot implements your input after it finishes its current tool call", "without
  stopping the session"; "Each steering message consumes AI credits"
  (https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/track-copilot-sessions).
- Changelog, 28 Oct 2025: Copilot "will adapt as soon as its current tool call completes". You can steer from chat or
  from a comment in "Files changed"
  (https://github.blog/changelog/2025-10-28-a-mission-control-to-assign-steer-and-track-copilot-coding-agent-tasks/).
- **`@copilot` PR comments start a new session.** "When Copilot starts a new session in response to your comment, an
  eyes emoji (👀) reaction appears". Context from earlier sessions on the PR is remembered
  (https://docs.github.com/en/copilot/how-tos/use-copilot-agents/cloud-agent/use-cloud-agent-on-github).
- A PR comment posted while a session runs (queued, injected or ignored): unverified.
- **Stop:** "Stopping a session ends the GitHub Actions run and preserves any commits already pushed". Unpushed work:
  unverified.

## Sweep

Sweep is no longer active; its last push was 2025-09-18. Nothing is ever injected into a running run
(https://github.com/sweepai/sweep/blob/a8b8b67bda4f89faac9314d34e7c7d5a64f76046/sweepai/api.py).

- **Issue comment or edit: kill and restart.** It logs "Found previous thread ... and cancelling it" and raises
  `SystemExit` in the running thread (#L141-L180). Then a fresh run starts and deletes the old PRs. Docs: "Sweep will
  rewrite the entire pull request" (docs/pages/faq.mdx#L54).
- **`sweep:` PR comments: a separate sequential run each.** They go into a per-PR queue (#L182-L209, #L362-L371).
- **What the person sees:** emoji reactions ("eyes", then "rocket"), and a progress comment edited in place.

## Others, briefly

- **Amp** (https://ampcode.com/docs/prompting#queueing-messages).
  - By default a message "is sent when the agent is done with its current step (such as a command or thinking block)".
  - Ctrl/⌘+Enter queues it until the turn ends, shown with a **Queued** badge. "Esc Esc" stops the agent and sends now.
- **Factory Droid** (https://docs.factory.ai/reference/cli-reference): "While Droid is working, it receives the message
  after its next tool call". Ctrl+Enter queues it to send after Droid finishes. Ctrl+C interrupts.
- **Warp** (https://docs.warp.dev/agents/local-agents/interacting-with-agents/prompt-queueing/).
  - Default: "Cancel the in-flight response and send the new prompt immediately".
  - During a long command the agent started, prompts queue "(queued until the command finishes)" unless you choose to
    steer mid-command.
- **Google Jules** (https://jules.google/docs/running-tasks/): "You can send feedback to Jules while it's working ...
  Jules will respond and, if needed, replan". Pause is available. Delivery timing: unverified.
- **Cline** (source, sdk/packages/core/src/runtime/turn-queue/pending-prompt-service.ts L14;
  sdk/packages/agents/src/agent-runtime.ts L1702-1710).
  - Messages are delivered as `"queue" | "steer"`. A steer message is read "at every request boundary, including retries
    and continuations".
  - The UI shows "N queued, M steering".
- **Roo Code** (apps/docs/docs/features/message-queueing.md). Messages are queued and sent first in, first out when Roo
  is ready. Note: a queued message "implicitly approves the next pending action".
- **Gemini CLI** (google-gemini/gemini-cli).
  - Queued messages are submitted only when the stream is idle (useMessageQueue.ts L71-86). Experimental `modelSteering`
    delivers "at the beginning of its next turn" (docs/cli/model-steering.md).
  - Esc aborts the request and pending tools, and writes cancelled function responses so history "does not end with an
    unanswered model functionCall turn" (useGeminiStream.ts L897-903).

## Comparison

| System | Mechanism | Loss on interrupt | What the person sees | Source |
|---|---|---|---|---|
| Claude Code | Default `'next'`: injected after running tool calls finish, same turn. `'later'`: next turn. `'now'`: background the work or interrupt | Interrupt: running tool cancelled (result marker), in-flight model request ends with `error_during_execution`; backgroundable work survives `'now'`+human; SIGTERM kills Bash tree | TUI: gray/queued until Claude responds. SDK: replay echo (`isReplay`), `user_message_uuids` on frames and result | code.claude.com agent-sdk/typescript `SDKUserMessage`; streaming-vs-single-mode; CC-CL |
| Codex | `turn/steer` (needs `expectedTurnId`): pending input drained before the next sampling request | `Op::Interrupt` aborts the turn; background exec keeps running; tools "may have partially executed"; `<turn_aborted>` note to model | TUI: "Messages to be submitted after next tool call" | CODEX core/src/session/turn.rs#L566-L580; protocol.rs#L702 |
| Aider | None while working; Ctrl-C then new message | Partial reply kept in history; its edits not applied | `^C again to exit`, no queue | aider base_coder.py#L1489-L1582 |
| OpenHands V1 | Inbox drained after each agent step; `interrupt()` cancels mid-LLM | In-flight tools get "Tool call interrupted before completion" | Pickup signal to host; GUI unverified | software-agent-sdk local_conversation.py |
| Devin | Web: send-to-interrupt or queue. CLI: read at next step | Partial reply kept (web); long terminal commands kept (CLI) | Queued list, editable | docs.devin.ai release notes, CLI changelog |
| Cursor / Grok Build | IDE: after a tool call. API v1: `delivery: "steer"` at "next safe step", else 409 | Cancel is terminal (API) | `steered` / `queued` in API response | cursor.com/changelog/1-4; docs.grok.com API v1 |
| Copilot coding agent | Session-view steering after current tool call; PR comment starts a new session | Stop ends the Actions run, pushed commits kept | 👀 reaction, timeline event | docs.github.com track-copilot-sessions |
| Sweep | Issue comment kills and restarts; PR comments run in sequence | Whole run discarded on restart | Emoji reactions | sweepai/sweep api.py#L141-L209 |
| Amp, Factory, Cline | Next step / tool call / request boundary | Esc-Esc or Ctrl-C stops | Queued / steering badges | ampcode.com; docs.factory.ai; cline source |
| Warp, Gemini CLI, Roo | Interrupt-and-send (Warp default) or queue to turn end | Warp default cancels the in-flight response; Gemini writes cancelled tool results | Queue panels | docs.warp.dev; gemini-cli source; Roo docs |

The common pattern: the default is to deliver at the next tool/step boundary without cancelling anything (Claude Code,
Codex, Copilot, Cursor steer, Amp, Factory, Cline, Devin CLI, OpenHands). A separate, explicit action does
interrupt-and-send. Restarting the run with the instruction (Sweep, Copilot PR comments) is the older pattern.

## What this means for fact

- **(a) Write to the same process's stdin (stream-json), and Claude Code decides when the agent sees it.** This is the
  documented, default path, not a workaround.
  - With no `priority`, the message reaches the model after the running tool calls finish, in the same turn. No tool
    call is cancelled and no model request is cut.
  - It needs batch steps to run with `--input-format stream-json` and stdin kept open. With today's text input, stdin is
    the prompt and nothing can be added.
  - Delivery latency is as long as the running tool calls: a 20-minute test run or a foreground subagent holds the
    message until it ends. `priority: 'now'` with `origin: {kind: "human"}` moves such work to the background instead.
  - Findings that weaken (a) or need care:
    - The replay echo is documented only as acknowledgement. Proof that the model got the message is the uuid in
      `user_message_uuids` on assistant frames or the result. Echo timing mid-turn is unverified.
    - If the turn ends first, the message starts a new turn with its own `result`. The harness must keep reading until
      `queued_turn_count` is 0 rather than stopping at the first `result`.
    - This path has had loss and ignore bugs (fixed in 1.0.84, 2.0.68, 2.1.20, 2.1.205, 2.1.301). Whether a mid-turn
      message counts as the user's own changed in 2.1.332. Pin and test the CLI version.
    - Mid-turn messages have no checkpoint of their own.
- **(b) End the turn cleanly and `--resume` with the instruction.** Nothing in flight is lost, and resume restores full
  context.
  - In fact's batch mode the whole step is one turn. "Wait for the turn to end" therefore means waiting for the step to
    finish, so the instruction lands only after the work it was meant to redirect.
  - Ending it early is an interrupt, which is (c).
- **(c) Cancel at the next tool-call boundary and resume.** Claude Code has no control for "stop at the next boundary".
  A harness would have to watch for a `tool_result` and then interrupt, which races the next model request: the partial
  model output is lost, but no tool is cut.
  - Interrupting during a tool cancels it. Claude Code records a cancel marker for the model, and SIGTERM kills the Bash
    process tree.
  - Side effects of a half-run command stay; Codex's own note to its model says such tools "may have partially
    executed".
  - On `--resume`, the interrupted turn stays as it is. With `CLAUDE_CODE_RESUME_INTERRUPTED_TURN=1` it continues, and
    cut-off calls are dropped unless `CLAUDE_CODE_RESUME_SHOWS_CUT_OFF_CALLS=1`.
  - (a) with the default priority reaches the same boundary without killing the process.
- **Across systems,** "inject at the next tool boundary, show it as queued until picked up" is the norm.
  Interrupt-and-restart is kept as a separate, explicit action.
