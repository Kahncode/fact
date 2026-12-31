import { useContext, useState, type ReactNode, type RefObject } from "react";

import type { Schemas } from "@/api/client";
import { useChatCommands } from "@/api/command-queries";
import { AttachedFiles } from "@/components/plan/attached-files";
import { CommandMenu } from "@/components/plan/command-menu";
import { ComposerBar, type ComposerActions } from "@/components/plan/composer-bar";
import { QuestionCard } from "@/components/plan/question-card";
import { AllowAllOn, AllowAllSwitch } from "@/components/plan/allow-all";
import { RequestCard } from "@/components/plan/request-card";
import type { Attachments } from "@/components/plan/use-attachments";
import { useCommandMenu } from "@/components/plan/use-command-menu";
import { useDictation } from "@/components/plan/use-dictation";
import { useQuestions, type Asking } from "@/components/plan/use-questions";
import { Writes } from "@/components/read-only";
import { HeightHandle } from "@/components/ui/height-handle";
import { Field } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useReadOnly } from "@/lib/access";
import { enterSubmits } from "@/lib/enter-submits";
import { droppedFiles, pastedFiles } from "@/lib/given-files";
import { ToEndContext } from "@/lib/follow-end";
import type { QuestionAnswer } from "@/lib/chat-questions";
import { overLimit } from "@/lib/limits";
import { useNarrowChat } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// The planning view's docked composer (docs/spec/ui-chats.md, The composer; DESIGN.md, Components: `Composer`): what
// the person can do now: what the agent needs allowed (`RequestCard`), else what it asks (`QuestionCard`), the message field, then every action on one bar
// (`ComposerBar`). While a question shows, Send answers it, or with an empty field shows the
// next open one; files alone answer the last. An error that stops a message shows under the bar, and why a file was not attached. Files are picked, pasted or dropped, and show above the
// field (`AttachedFiles`); a message may be files alone. While an action runs, the field and Send are off (`disabled`). Enter sends,
// but on a touch screen (`enterSubmits`), and Shift+Enter starts a new line, which no hint says. The field grows with its text up to 40% of the window, then scrolls. Docked at
// the bottom, it is resized from its top edge and top right corner (`HeightHandle`), up to 45% of the window, so the bar under it stays in view.
// Dictate (`useDictation`) writes into the field, read-only while it listens.
// On a narrow window the field starts as one row, in 16 px so that iOS does not zoom into it, and has no handle.
// In a planning chat, `/` at the start of the message opens the menu of the repository's commands above the field
// (`CommandMenu`), with the keyboard of `useCommandMenu`.

const MIN_PX = 60; // two rows
const MAX_SHARE = 0.45;
const NO_ASKS: readonly Schemas["ChatRequestOut"][] = [];
const NO_COMMANDS: ReturnType<typeof useChatCommands> = []; // an answer is no command
/** What the agent of a chat's run asks to be allowed. */
export interface Acting {
  runId: string;
  requests: Schemas["ChatRequests"] | undefined;
  /** The chat goes on with this run, or resumes it: Allow all actions is offered. */
  switches: boolean;
}

const OWN_WORDS = "Or answer in your own words…";

export function Composer({
  value,
  attached,
  max,
  onChange,
  onSend,
  canSend,
  sending,
  sendPrimary,
  placeholder,
  error,
  fieldRef,
  commandsOf,
  asking,
  acting,
  disabled = false,
  ...actions
}: ComposerActions & {
  value: string;
  /** The files that go with the message, which may be files alone. */
  attached: Attachments;
  /** The API's longest message here (`LIMITS`): Send waits past it. */
  max: number;
  onChange: (text: string) => void;
  onSend: (text: string) => void;
  /** The session takes a message now (it waits for the person). */
  canSend: boolean;
  sending: boolean;
  /** Send is the bar's main action, unless the commit (Commit plan, Open PR) is. */
  sendPrimary: boolean;
  placeholder: string;
  /** Why the last message was not sent, or what the composer says of it (it replaced the one queued). */
  error?: ReactNode;
  fieldRef?: RefObject<HTMLTextAreaElement | null>;
  /** The project whose home repository's commands make the menu; none in a chat that offers none. */
  commandsOf?: string | undefined;
  /** What the agent asks, until it is answered. */
  asking?: Asking | undefined;
  /** What its agent asks to do in fact, which shows before any question. */
  acting?: Acting | undefined;
  /** An action runs: the field and Send are off until it ends. */
  disabled?: boolean;
}) {
  const readOnlyPage = useReadOnly();
  const narrow = useNarrowChat();
  const [dragged, setHeight] = useState<number>(); // its text's own until it is dragged
  const height = narrow ? undefined : dragged;
  const toEnd = useContext(ToEndContext);
  const answering = asking && {
    ...asking,
    onAnswer: (answers: QuestionAnswer[]) => {
      toEnd();
      asking.onAnswer(answers);
    },
  };
  const asks = acting?.requests?.asks ?? NO_ASKS;
  const walk = useQuestions(answering, value, onChange);
  const questions = asks.length > 0 ? undefined : walk; // a request goes first, and the field then holds a message
  const commands = useChatCommands(commandsOf);
  const menu = useCommandMenu(questions ? NO_COMMANDS : commands, value, onChange);
  const dictation = useDictation({ value, onText: onChange, off: readOnlyPage || disabled });
  const unread = asking?.reading === true && asking.questions.length === 0;
  const filed = attached.files.length > 0;
  // while the agent asks, Send with an empty field shows the next open question, or sends files with the last answer
  const hasMessage =
    Boolean(value.trim()) || (questions ? questions.moves || (filed && questions.last) : filed);
  const open = canSend && !unread && !disabled && !dictation.listening;
  const sendable = open && hasMessage && attached.ready && !overLimit(value, max);
  const send = () => {
    if (!sendable) return;
    dictation.cancel(); // no late words in the field once sent
    if (questions) questions.submit(filed);
    else {
      toEnd();
      onSend(value);
    }
  };
  return (
    <form
      aria-label="Message the agent"
      className={cn("flex flex-col gap-2", !narrow && "border-t pt-3")}
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
      onDragOver={(event) => {
        if (event.dataTransfer.types.includes("Files")) event.preventDefault(); // takes the drop
      }}
      onDrop={(event) => {
        const files = droppedFiles(event.dataTransfer);
        if (!files) return;
        event.preventDefault(); // the browser would open the file in the page's place
        if (!readOnlyPage && !disabled) attached.add(files);
      }}
    >
      <RequestCard asks={asks} />
      {/* an option picked may send the answers, which wait for the files as Send does */}
      {questions && (
        <QuestionCard questions={questions} disabled={disabled || !canSend || !attached.ready} />
      )}
      <AttachedFiles attached={attached} disabled={disabled} />
      <div className="relative">
        <Field label="Message" hideLabel limit={{ value, max }}>
          <Writes className="flex w-full flex-col">
            {(readOnly) => (
              <Textarea
                ref={fieldRef}
                rows={narrow ? 1 : 2}
                aria-autocomplete={menu.open ? "list" : undefined}
                aria-expanded={menu.open || undefined}
                aria-controls={menu.open ? menu.id : undefined}
                aria-activedescendant={menu.open ? `${menu.id}-${String(menu.active)}` : undefined}
                value={value}
                disabled={readOnly || disabled}
                readOnly={dictation.listening}
                placeholder={questions ? OWN_WORDS : placeholder}
                style={height === undefined ? undefined : { height }}
                className={cn(
                  "resize-none max-lg:min-h-11 max-lg:py-2.5 max-lg:text-base",
                  narrow ? "min-h-9" : "min-h-[3.75rem]",
                  height === undefined
                    ? "field-sizing-content max-h-[calc(var(--popup-height,100vh)*0.4)] max-lg:max-h-[calc(var(--fill)*0.4)]"
                    : "max-h-[45vh]",
                )}
                onChange={(event) => {
                  menu.onChange(event.target.value);
                  onChange(event.target.value);
                }}
                onPaste={(event) => {
                  const files = pastedFiles(event.clipboardData);
                  if (files.length === 0) return;
                  event.preventDefault();
                  attached.add(files);
                }}
                onKeyDown={(event) => {
                  if (menu.onKeyDown(event)) return;
                  if (enterSubmits(event)) {
                    event.preventDefault();
                    send();
                  }
                }}
              />
            )}
          </Writes>
        </Field>
        {menu.open && (
          <CommandMenu
            id={menu.id}
            commands={menu.options}
            active={menu.active}
            onHover={menu.setActive}
            onChoose={menu.choose}
          />
        )}
        {/* outside the field's label, which would take its name for the message's */}
        {!readOnlyPage && !narrow && (
          <HeightHandle
            name="message"
            min={MIN_PX}
            max={window.innerHeight * MAX_SHARE}
            onResize={setHeight}
          />
        )}
      </div>
      <ComposerBar
        {...actions}
        allow={
          acting?.switches &&
          acting.requests && <AllowAllSwitch runId={acting.runId} on={acting.requests.allow_all} />
        }
        sendable={sendable}
        sending={sending}
        sendPrimary={sendPrimary}
        onAttach={attached.add}
        dictation={dictation}
        disabled={disabled}
      />
      {acting?.requests?.allow_all && <AllowAllOn runId={acting.runId} />}
      {attached.refused.map((why, index) => (
        <p key={index} role="alert" className="text-sm wrap-anywhere text-status-failed">
          {why}
        </p>
      ))}
      {dictation.error && (
        <p role="alert" className="text-sm text-status-failed">
          {dictation.error}
        </p>
      )}
      {error}
    </form>
  );
}
