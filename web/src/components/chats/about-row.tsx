import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { chatAboutQuery } from "@/api/chat-queries";
import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { SubjectLink } from "@/components/results-chat/subject-link";
import { Button } from "@/components/ui/button";
import type { IconName } from "@/lib/icons";
import type { AboutRef } from "@/lib/page-about";

// What a chat opened over a page is about (docs/design/components-product.md, ChatPopup): a row over its conversation, in
// the popup and on its page alike. Its first message sets it: until then × removes it, and from then on it is a link.

type About = Schemas["ChatAbout"];

const ICONS: Record<AboutRef["subject"], IconName> = {
  task: "tasks",
  run: "runs",
  step: "runs",
  comparison: "compare",
  experiment: "improve",
  benchmark: "benchmark",
};

function Row({ subject, children }: { subject: AboutRef["subject"]; children: ReactNode }) {
  return (
    <div className="flex min-h-9 shrink-0 items-center gap-2 border-b px-3 py-1 text-xs text-ink-muted">
      <Icon name={ICONS[subject]} className="shrink-0" />
      {children}
    </div>
  );
}

/** What a new chat is about; `onDrop` removes it (none while the first message is sent). */
export function NewAboutRow({
  project,
  about,
  onDrop,
}: {
  project: string;
  about: AboutRef;
  onDrop: (() => void) | undefined;
}) {
  const named = useQuery(chatAboutQuery(project, about));
  // one the project does not have shows by its reference, for × to remove
  const name = named.data?.name ?? (named.isError ? about.ref : "…");
  return (
    <Row subject={about.subject}>
      <span className="min-w-0 truncate">
        About <b className="font-medium text-ink">{name}</b>
      </span>
      {onDrop && (
        <Button
          variant="ghost"
          size="icon-xs"
          className="ml-auto"
          aria-label="Do not tell the agent about this page"
          onClick={onDrop}
        >
          <Icon name="close" />
        </Button>
      )}
    </Row>
  );
}

const LINK = "text-sage-ink hover:underline";

function AboutLink({ project, about }: { project: string; about: About }) {
  const { subject, ref, name, run_id: runId } = about;
  switch (subject) {
    case "task":
      return (
        <Link to="/projects/$project/tasks/$key" params={{ project, key: ref }} className={LINK}>
          {name}
        </Link>
      );
    case "run":
      return (
        <Link to="/projects/$project/runs/$runId" params={{ project, runId: ref }} className={LINK}>
          {name}
        </Link>
      );
    case "step":
      return (
        <Link
          to="/projects/$project/runs/$runId"
          params={{ project, runId: runId ?? "" }}
          search={{ step: ref }}
          className={LINK}
        >
          {name}
        </Link>
      );
    case "comparison":
    case "experiment":
    case "benchmark":
      return (
        <SubjectLink project={project} about={{ subject, name: ref.split("/").at(-1) ?? ref }}>
          {name}
        </SubjectLink>
      );
  }
}

/** What a chat that started is about. */
export function AboutRow({ project, about }: { project: string; about: About }) {
  return (
    <Row subject={about.subject}>
      <span className="min-w-0 truncate">
        About <AboutLink project={project} about={about} />
      </span>
    </Row>
  );
}
