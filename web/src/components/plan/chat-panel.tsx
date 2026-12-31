import type { ReactNode } from "react";

import type { AnswerPart } from "@/components/plan/answer-part";
import { FileChanges } from "@/components/plan/file-changes";
import { PlanPanel } from "@/components/plan/plan-panel";
import { ProposalTasks } from "@/components/plan/proposal-tasks";
import { Tag } from "@/components/ui/chip";
import { Heading, Section } from "@/components/ui/heading";
import { Segmented } from "@/components/ui/segmented";
import { useNarrowChat } from "@/lib/narrow";
import type { ChatPanelShape, OpenChat, PanelTab } from "@/lib/open-chat";

// A chat's side panel (docs/spec/ui-chats.md, Planning view, An answer): what it changed or proposes, there once it
// holds something. A plan has its tabs, Spec and Tasks, and `.fact/` once the chat changed it; a `.fact/` change alone,
// its files; an answer alone, its text. An answer that goes with a plan is above the tabs. On a narrow window there are
// no tabs: the tasks, the spec files, then those of `.fact/`, one under the other.

export function ChatPanel({
  project,
  runId,
  taskKey,
  chat,
  shape,
  tab: picked,
  onTabChange,
  answer,
  editable,
  live,
  onAsk,
  foot,
}: {
  project: string;
  runId: string;
  /** The task the plan is about, whose fate the commit says. */
  taskKey: string;
  chat: OpenChat;
  shape: ChatPanelShape;
  /** The tab the person chose. */
  tab: PanelTab | undefined;
  onTabChange: (tab: PanelTab) => void;
  answer: AnswerPart | undefined;
  /** The session waits for the person: only then can the proposal change. */
  editable: boolean;
  /** Thinking: the panel changes live; false: up to date; undefined: the session ended. */
  live: boolean | undefined;
  onAsk: (text: string) => void;
  /** An answer's buttons, on a narrow window. */
  foot: ReactNode;
}) {
  const narrow = useNarrowChat();
  if (shape.name === "Answer")
    return (
      <PlanPanel
        label="Answer"
        head={answer && <Heading level="section">{answer.heading}</Heading>}
        live={live}
        foot={foot}
      >
        {answer?.body}
      </PlanPanel>
    );
  const above = answer?.withPlan;
  const fact = <FileChanges label=".fact/ changes" changes={chat.fact} />;
  if (shape.name === "Changes")
    return (
      <PlanPanel
        label="Changes"
        head={
          <span className="flex items-center gap-2">
            <Heading level="section">.fact/ changes</Heading>
            <Tag muted>{chat.fact.length}</Tag>
          </span>
        }
        live={live}
      >
        {above}
        {fact}
      </PlanPanel>
    );
  const shown: Record<PanelTab, ReactNode> = {
    spec: (
      <FileChanges
        label="Spec changes"
        changes={chat.spec}
        subject={chat.proposal?.commit_title ?? undefined}
      />
    ),
    tasks: (
      <ProposalTasks
        project={project}
        runId={runId}
        sessionKey={taskKey}
        proposal={chat.proposal}
        written={chat.written}
        editable={editable}
        onAsk={onAsk}
      />
    ),
    fact,
  };
  if (narrow) {
    const order = { tasks: 0, spec: 1, fact: 2 };
    return (
      <PlanPanel label="Plan" live={live}>
        {above}
        {shape.tabs
          .filter(({ count }) => count > 0)
          .sort((a, b) => order[a.id] - order[b.id])
          .map(({ id, label, count }) => (
            <Section key={id} id={`plan-${id}`} title={label} count={count}>
              {shown[id]}
            </Section>
          ))}
      </PlanPanel>
    );
  }
  const tab = shape.tabs.some(({ id }) => id === picked) && picked ? picked : shape.opens;
  return (
    <PlanPanel
      label="Plan"
      head={<Segmented label="Plan" segments={shape.tabs} value={tab} onChange={onTabChange} />}
      live={live}
    >
      {above}
      {shown[tab]}
    </PlanPanel>
  );
}
