# The web app's chats

What the Chats pages, a chat over the page and a chat's own page read and do. The other pages are in
[web pages](web-pages.md), and what the chats should become is in [chats](../spec/ui-chats.md).

A project's Chats tab lists its chats, those of its open gates and those on results included, the newest message first,
beside the open one. Home's lists every project's. The tab reopens the last chat opened there, kept in the browser, else
the newest that is your turn.

Opening a chat marks it read for that person, and so does a message arriving while it is open.

New chat and New task open an empty chat, or give its prompt. Nothing exists before the first Send, which creates the
session's task and opens its chat. The older planning addresses redirect here.

**History**, the third filter, shows a search and the chats that ended (`chats/history-list.tsx`), a page more as they
scroll. Its rows are the list's `ChatRow`, with how the chat ended in place of its state (`outcomeWord`,
`chats/model.ts`) and a search's passage in place of the last message. The filter and the search are in the URL
(`?filter=history&q=`, `lib/chats-search.ts`), on Home beside the open chat's `project` and `key`; the API is asked once
typing stops. It opens no chat by itself, and one already open stays. A run's or a task's hint reads it again, so a chat
that ends appears and one resumed leaves.

## Chats on a narrow window

Below 1024 px `ChatsView` renders the list or the open chat, never both, and opens none by itself. The list scrolls with
the page. An open chat takes the window's height (`FillMain`'s `fillsNarrow`), so the page does not scroll.

- **The height** (`lib/use-fill-height.ts`) ends where the visual viewport does, above an open keyboard. Why not CSS
  alone: iOS opens its keyboard over the page and resizes no viewport unit. It follows what stands above the pane (a
  banner that loads late), which the page's own size does not show while the keyboard is open. What appears or goes
  there resizes the pane before the next paint (`flushSync`), at every width: a paint at the old height would show the
  docked composer lower than it is about to be, and a press on its field or its `HeightHandle` would miss.
- **The header** is the shell's. `PlanHeader` gives it the title, state and cost through `useChatHead`
  (`lib/chat-head.ts`), and `ChatsView` declares the frame, with no bottom bar. At every width `ChatsView` also puts
  that state in the open chat's row, in Your turn and in its count, with no request. Where the chat is, its turns and
  its run's link are the conversation's first line.
- **Chat | Plan** (`plan/narrow-session.tsx`) keeps both panes mounted and laid out, the other one `invisible`, so the
  conversation's place and the typed message stay. The switch names the panel by what the chat holds (`panelOf`: Plan,
  Changes, Answer) with its count: the tasks a plan writes (none for a plan of spec changes alone), the files of a
  `.fact/` change alone, none for Answer. Ask the agent about this, on a task's card, goes back to Chat with the field
  focused.
- **The plan** has no tabs there: the tasks, then the spec files, then those of `.fact/`, each file folded to its path
  and count of lines.

## A chat over the page

A chat opens over any page ([the spec](../spec/ui-chats.md#a-chat-over-any-page)). `useShowChat` (`lib/show-chat.ts`) is
the one way to open it: in the popup from 1024 px, on the chat's page below. `ChatLink` (`chats/chat-link.tsx`) is the
same as a link, whose new tab opens the page. On the Chats pages, and for a visitor who is not signed in, both go to the
chat's page.

- **What is kept** is in the tab's session storage (`lib/chat-popup.ts`): the chat shown, whether it is open, the last
  chat of each project, and for a new chat what it is about. A phone keeps its last chats there too.
- **What was typed** and not sent is there as well (`lib/unsent.ts`), by chat, so the popup and the chat's page hold the
  same text. `SavedChat` names the chat, and every composer reads it through `useUnsent`. Another person signing in on
  the tab forgets it (`claimUnsent`). Attached files are not kept.
- **The popup** (`chats/chat-popup.tsx`) is in the shell, beside the page, so no navigation mounts it again. Closed, on
  the Chats pages and on a narrow window it is a hidden `Activity`: its chat stays drawn, while its effects and its
  reads stop, so it has nothing in view.
- **Its place and size** (`lib/use-popup-box.ts`) are in the browser's local storage, measured from the window's right
  edge. What is kept is what the person left: a smaller window only fits it for as long as it is small. `PopupWindow`
  (`chats/popup-window.tsx`) holds them, so a drag does not draw the chat again. It gives its height as
  `--popup-height`, which caps the message field and a question in place of the window's.
- **Its chat is the page's own.** Both render `OpenChat`. `InPopupContext` gives it the narrow layout (`useNarrowChat`),
  and `useChatFrame` (`lib/chat-frame.ts`) says where a chat goes next: another address on a page, another chat in place
  in the popup.
- **What a page is about** is said by its route alone, in `staticData.about` (`lib/page-about.ts`). A route that says
  nothing is about nothing. The name comes from `GET /projects/{project}/chat-about`, so the row reads the same before
  and after the first message.
- **Full screen over a page**, the history entry says so (`HistoryState.over`) and holds that page's project and what it
  is about. A chat opened from there replaces the entry, so Back always returns to the page, and New chat is about it,
  in its project: the open chat may be another project's.
- **Which chat the icon opens** (`useShowLastChat`): the last one here of the page's project, at once. Only then does it
  read the project's chats: one that has run and is in no list of them any more is settled, and gives way to a new one,
  unless the person typed in it or left it meanwhile. Why not ask first: the popup then waited for the API at each
  press.
- **A popup closed for long** finds the cache let go of its chat: `SavedChat` puts back what the device saved.

## In fact or with your agent

Every button that starts a chat is an `AgentSplitButton` (`components/agent-prompt/`). Open chat, which returns to a
chat already started, stays a plain button. The choice is kept in the browser (`lib/chat-place.ts`) and every split
button on the page follows a change at once.

- `useAgentStart` decides what the main part does. While fact cannot run the chat the button is a plain one that gives
  the prompt, and the remembered choice stays as it was. `useChatOff` is the one rule for every chat, from the project's
  problems (`GET /projects/{project}/problems`): no runner is connected (`no_runner`), or no version of the project runs
  (an error on its config, its access to a repository or the factory). The prompt's dialog says which. Why the problem
  rather than the pools' runners: every member can read it, and the runners are an admin's. For a viewer who may only
  read, the button is disabled and the problems are not asked for.
- `chatPrompt` (`chat-prompts.ts`) writes every prompt, from what the dialog reads as it opens. Text from a tracker, a
  run or a check goes in through `untrustedBlock` (`lib/untrusted.ts`), the same block as the server's. No prompt holds
  a token: it names the environment variable the agent reads and links the page on making one.
- A gate's prompt holds the request that answers it, sent as the person with their own token.
- On Home, New chat asks for the project first. When that project has no runner, the dialog opens and says so.
- In a phone's sheet of actions, where a menu has no room, the button is two rows, its own label and Copy prompt, or one
  while fact cannot run the chat.

## Starting a chat

In fact, every button starts its chat through one hook, `useChatStart` (`components/agent-prompt/use-chat-start.ts`):
the click sends the default message as the person's own and opens the chat [over the page](#a-chat-over-the-page). What
is typed in a card's answer field goes in place of the default. The defaults are all in
`components/agent-prompt/default-messages.ts`, those with a context (failed checks, an error, a report) included, which
goes in as an untrusted block. A workflow's notification brings its own message.

- It first reads whether a chat on the same thing is open: then it opens that one and sends nothing. A task's is its
  open planning run or draft, a gate's its run or draft, and a red branch's or a workflow's notification's an open chat
  with the same first message.
- AI edit, Fix, New experiment and New scorer (`settings/edit-button.tsx`) always start a new chat, whatever is open.
- A [chat on results](gate-and-results-chats.md#a-chat-on-results) already open is only opened by Chat; a next step (Run
  more, Ship) sends it its request, to its session while its run goes, else as the message its draft or its open PR goes
  on from. With none open, the click starts a new chat on the subject (`POST /projects/{project}/planning-sessions` with
  `results`).
- A click while it starts does nothing. When the API refuses because another click was first, it opens that chat.
- Chat on a task neither held nor to plan has no default: with nothing typed, it opens the chat, which waits.

Until the agent's first reply (`starting`, `plan/use-session.ts`), the field is focused and says "Add anything it should
know…", and the turn reads "Getting ready…" until the agent has its request, unless it waits for a runner slot, which it
says.

## A chat's page

Every chat is one page, `ChatPage` (`plan/chat-page.tsx`), whatever button opened it. What it shows follows what the
chat holds, in one model, `OpenChat` (`lib/open-chat.ts`): what it is about (a task, a gate, results, nothing) and what
it holds (questions, an answer, a plan, a `.fact/` change).

- `panelOf` gives the panel (`plan/chat-panel.tsx`): Spec and Tasks for a plan, with a `.fact/` tab once the chat
  changed it; the changed files for a `.fact/` change alone; the answer's text for an answer alone. A chat that holds
  nothing yet has no panel.
- `commitOf` (`lib/chat-commit.ts`) gives the commit's words and why it is off: Commit 3 tasks, Commit 3 tasks + PR when
  a `.fact/` change goes with the plan, Open PR for that change alone. One click commits all of it.
- `endedWord` says how it ended, in the header.
- What the chat is to end in while it holds nothing (`ChatEnds`) is its workflow's: its commit then shows, off. A held
  task's, a gate's and a chat on results have none before there is something to commit.

What differs is behind the page: each chat's loader gives a `ChatSource` (`plan/chat-source.ts`), its title, its run,
and the API calls its start, its restart, its Discard and its End chat make. A task's, a gate's and one on results share
those calls (`plan/use-task-chat.ts`): a message goes to `POST /projects/{project}/tasks/{key}/plan`, and one that
starts another chat opens it. The loaders are `routes/plan.tsx` and `plan-new.tsx`, `gate-chat/gate-chat.tsx` and
`results-chat/results-chat.tsx`. A `ChatSource` never says how the page looks. An answer's three senders (a gate's, a
task's, an ending on results) are one `AnswerPart` (`plan/answer-part.tsx`).

A chat opened by its link before anyone started it, or after a discard, starts nothing: its default message is in the
field, editable, and Send starts it (`plan/first-message.tsx`, `plan/resting-composer.tsx`). The first row says why the
task is held (`plan/held-row.tsx`), or what the run asks. It asks to prepare its session at the first keystroke, as a
new chat and a draft do.

A session's page is the conversation beside what the session changes, with every action next to Send and nothing between
the conversation and the composer: an error that stopped a message shows under the composer's bar. The server side is in
[interactive sessions](interactive-sessions.md) and [planning](planning.md).

A message sent shows at once, with the turn as "Thinking…" and its seconds, before the API answers. The turn names only
a real wait (a runner slot, the workspace, the draft: `lib/session-phase.ts`) and streams live in the place its recorded
reply then takes. What the agent asks shows as a card in the composer every chat uses (`plan/question-card`, its state
in `plan/use-questions`, its steps through the questions in `lib/question-walk`): the open questions come with the
session, or with the conversation's last message when no run is open, and the answers picked so far, the question shown
and whether the card is folded live in the page until every question is answered or skipped, which sends them all. The
conversation shows an answer message from its stored `answers`, each under its question.

What the agent asks to [do in fact](../spec/chat-access.md) is `GET /runs/{id}/chat/requests`
(`api/chat-request-queries`), read with the conversation and again on its run's hint. The oldest open request shows in
the composer (`plan/request-card`) and hides the question card, whose answers picked so far are kept; the field then
holds a message, never an answer. Its answer reads the tasks and the runs again, since in a chat whose run ended it
starts the next one. While one is open `chatState` says Your turn. Requests answered or done are rows of the
conversation (`plan/request-rows`). Allow all actions (`plan/allow-all`) is in the `⋯` of a chat that goes on and of a
draft; the line that turns it off shows wherever it is on.

An agent's reply draws its own files alone (`plan/chat-file`, [files in chats](../spec/chat-files.md)). `Markdown`
learns which they are from `ReplyContext` (`lib/chat-files.ts`), which only `AgentTurn` and `LiveTurn` set: there an
image is a file of the message or a link, elsewhere it stays an image. A text (`plan/text-file`) is read once it nears
the view, and no further than its first 256 KB, since a log may be 20 MB; full screen and Copy read it whole
(`lib/chat-text.ts`). A picture, a page, a text and a reply's code block share one full-screen view (`plan/file-view`).
A page's frame is `sandbox="allow-scripts"`, and the UI's own `Content-Security-Policy: frame-src 'self'`, sent by the
API and by Vite's servers, keeps the frame from going to another site.

Files are attached in the one composer every chat uses (`plan/use-attachments`): picked, pasted or dropped, each uploads
at once with `XMLHttpRequest`, since `fetch` does not say how much of a body was sent. Send waits for the uploads, takes
the files with the message, and a refused message puts them back. A paste of text with a picture, such as a
spreadsheet's cells, stays text (`lib/given-files.ts`). A person's message lists its files (`plan/person-files`): a
picture and a text show as in a reply, any other file is a download. Until the conversation has the message, a picture
is drawn from the person's own copy.

[Dictation](../spec/ui-chats.md#dictation) is the browser's `SpeechRecognition`, or `webkitSpeechRecognition`, in that
same composer (`plan/use-dictation`), in the browser's language. Each result rewrites the field as what it held at the
start, then every word heard so far, so final words replace interim ones; the field is read-only until Stop. Stop takes
the recogniser's last words, which can come after it, as long as the field is as dictation left it. An edit, a send, the
composer going off or a change of path aborts the recogniser, so no late word lands in an edited or sent message, or in
another chat. Silence ends it without a line; any other error shows one under the bar. Stop and Send have their own
React `key`: one button reused for both would become Send within the click on Stop, and submit. Tests speak through the
fake recogniser of `web/src/test/speech.ts`.

What scrolls the conversation follows its end at every width (`lib/follow-end.ts`, used by `PlanLayout`): the box around
it from 1024 px, the narrow layout's pane below. It observes the sizes of the box and of what it holds, so anything that
grows or shrinks either keeps the end in view, before the paint. Only scrolling up stops it, and being at the end again
resumes it. The composer goes to the end on each send (`ToEndContext`).

`plan/person-message` heads a message You when its author is the session's `author` (`GET /auth/session`), which the API
signs that person's messages with (`fact.api.authors`), and with the author's username otherwise. A session task's body,
its chat's first message, has its author in `TaskDetail.body_author`: whoever started the task's first run.

In every chat, a message starting with `/` opens the command menu above the field: the project's home repository's
commands (`GET /projects/{project}/commands`), which a chat of that repository and harness last reported, so it shows
before a new chat's first message too. A turn that ran a command (`/compact`, or one a chat does not offer) shows its
text as a notice row, not a reply ([interactive sessions](interactive-sessions.md), Commands).

Every change to a proposed task stores the whole proposal at once, and the agent hears of it on its next turn. The
commit is on only while the session may commit, no message was sent since it was read and its last commit did not fail.
It commits at once, and `commitLabel` (`lib/proposal.ts`) names what it writes, at every width: Commit 3 tasks, Commit
spec, Update task when the plan only updates the chat's own task, or Commit plan when it holds nothing yet. A proposal
holding an `answer` alone shows it as the panel, its instructions as formatted text with Edit (`plan/answer-text.tsx`),
and the composer's Reschedule, Done or Drop in Commit plan's place sends it through the card's routes
(`plan/task-answer.tsx`, `plan/use-answer.ts`), as a row of the conversation; with a plan, its edited instructions are
stored in the proposal and Commit plan gives it. An edit the person made outlives the agent's next proposal, until Use
the agent's version (`plan/use-stored-answer.ts`). Commit plan, Open PR and a gate's answer are a row of the
conversation (`ActionRow`, `plan/use-action-rows.tsx`) at the time they started, with their steps from
`SessionStatus.action` or, after a reload or once the run ended, the run's `action` output (`lib/session-action.ts`);
fact's own message saying how the commit ended is left out of the conversation, as the row says it. While one runs, the
composer's field and buttons are off. A failed one says why in the row, with Try again while the session holds the
failure (`commit_error`), which retries the same commit; a refused click is a failed row at the end.

The model picker (`ModelPicker`) sits after Discard and Pause when the chat's step offers choices, read from `GET
/runs/{id}/chat/choices` (a new chat's from `GET /projects/{project}/chat-choices`). A pick is kept on the page and sent
with each message from the next on, the first one included; a new chat starts on the default, the first choice a runner
pool can run. When no pool can run any, Send is off and the composer says what is missing (`blocked`).

A plan's `.fact/` change opens as a PR once the tasks are written, the commit's last step. When that step alone fails,
the row says what was done and that the PR was not opened, and Try again opens it: the session then holds the `.fact/`
change alone, so the panel leaves out the spec files that landed (`splitChanges`).

After the run ended, `RestingComposer` is by where the chat stands (`Rest`). A draft's Send resumes the session, with
Discard draft. With the PR of its commit open, the chat is In review in the header and in the list, the conversation
ends with the PR's card (`PrCard`), Review PR its main action, and Send, "Ask for a change to this PR…", starts a
session on the PR's branch. Once committed, or once that PR merged or closed, it says "Ask for a follow-up…", with New
chat: Send starts a new session from it and opens it. A discarded session task keeps its composer as well, and Send
continues it. A chat ended by End chat reads Ended and keeps the composer of a committed one. No ended chat starts
without a message. End chat is worked out in one place (`lib/end-chat`, `plan/end-chat-part`): the row of `⋯` while the
chat holds nothing and its agent does not work, and the main button as well once the proposal says `end_chat` and no
question is open. A task created by a plan links the session that planned it.

A gate's chat starts with what the run asks (`gate-chat/asked-row.tsx`). Once the agent proposes an answer, the panel
shows it (`gate-chat/gate-answer.tsx`) and the composer's buttons send it (`gate-chat/gate-buttons.tsx`,
`gate-send.ts`), named as on the gate's card (`lib/answer-words.ts`): the card's one button, a choice's two with the
recommended one primary, or Stop the run, which is the run's Stop with the panel's text as its reason. They are off
while the agent works and while its question is open. On a narrow window the Answer tab has them too. The person's edit
of an answer, a gate's or a task's, is kept above the session (`AnswerDrafts`), so it outlives a pause and the new run
that follows. With no proposal there is no panel and no switch. The chat has no Discard and no commit until the agent
drafts a plan or changes `.fact/`. The hints of its run refresh the page too. Once its session ended while the gate
waits, its composer stays, and Send starts a new run with the message; Discard draft is beside it when the session left
something to commit. Once the gate is answered the chat takes no message.

Once it holds a plan it has the plan's panel, Discard and the commit, as every chat. What the commit does names the
gated run's task. When the task goes on, the gate's answer is above the tabs; when it waits, its next run's instructions
are. An edit of either is stored in the proposal, and Commit plan waits for it (`use-stored-answer.ts`, which planning's
answer uses too).
