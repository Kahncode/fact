import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { ProjectsTable } from "@/components/projects/projects-table";
import {
  projectState,
  useProjectSummaries,
  type ProjectSummary,
} from "@/components/projects/summary";
import { Page } from "@/components/page";
import { Empty, ErrorState, Loading, NoMatch } from "@/components/states";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";

// `/projects` (docs/spec/11-ui-and-notifications.md, Projects and New project): every project, found by a search over
// its name and home repository and filtered by state, in one table sorted by what needs you, with its last 7 days. New
// project, the page's one primary action, sits at the right of the title.

type StateFilter = "all" | "active" | "onboarding" | "paused";

const STATES: Record<StateFilter, { label: string; keep: (row: ProjectSummary) => boolean }> = {
  all: { label: "All", keep: () => true },
  active: { label: "Active", keep: (row) => projectState(row.project) === "Active" },
  onboarding: { label: "Onboarding", keep: (row) => projectState(row.project) === "Onboarding" },
  paused: { label: "Paused", keep: (row) => projectState(row.project) === "Paused" },
};

function matches(row: ProjectSummary, text: string) {
  const wanted = text.trim().toLowerCase();
  return (
    !wanted ||
    row.project.name.toLowerCase().includes(wanted) ||
    row.project.home_repo.toLowerCase().includes(wanted)
  );
}

function Toolbar({
  rows,
  text,
  onText,
  state,
  onState,
}: {
  rows: readonly ProjectSummary[];
  text: string;
  onText: (text: string) => void;
  state: StateFilter;
  onState: (state: StateFilter) => void;
}) {
  const searched = rows.filter((row) => matches(row, text));
  const segments = (Object.keys(STATES) as StateFilter[]).map((id) => ({
    id,
    label: STATES[id].label,
    count: searched.filter(STATES[id].keep).length,
  }));
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Input
        type="search"
        size="sm"
        icon={<Icon name="search" />}
        aria-label="Search projects"
        placeholder="Search by name or repository"
        value={text}
        onChange={(event) => {
          onText(event.target.value);
        }}
        className="w-72 max-w-full"
      />
      <Segmented label="State" segments={segments} value={state} onChange={onState} />
    </div>
  );
}

export function ProjectsPage() {
  const { projects, summaries } = useProjectSummaries();
  const [text, setText] = useState("");
  const [state, setState] = useState<StateFilter>("all");
  const shown = summaries.filter((row) => matches(row, text) && STATES[state].keep(row));
  return (
    <Page
      title="Projects"
      actions={
        <Button asChild>
          <Link to="/new/project">New project</Link>
        </Button>
      }
    >
      <p className="-mt-3 text-sm text-muted-foreground">
        Every project the factory works on, with its last 7 days.
      </p>
      {projects.isPending && <Loading label="Loading the projects…" />}
      {projects.isError && (
        <ErrorState
          message="Could not load the projects."
          onRetry={() => void projects.refetch()}
        />
      )}
      {projects.data?.length === 0 && (
        <Empty title="No projects yet" sketch="seedling" size="page">
          Add the first one with New project.
        </Empty>
      )}
      {summaries.length > 0 && (
        <>
          <Toolbar rows={summaries} text={text} onText={setText} state={state} onState={setState} />
          {shown.length > 0 ? (
            <ProjectsTable rows={shown} />
          ) : (
            <NoMatch
              title="No project matches."
              onClear={() => {
                setText("");
                setState("all");
              }}
            />
          )}
        </>
      )}
    </Page>
  );
}
