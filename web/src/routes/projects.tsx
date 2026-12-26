import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { FilterChips, FiltersSheet, FilterSelect } from "@/components/filters";
import { ProjectsTable } from "@/components/projects/projects-table";
import {
  projectState,
  sortProjects,
  useProjectSummaries,
  type ProjectSummary,
} from "@/components/projects/summary";
import { Page } from "@/components/page";
import { Empty, ErrorState, Loading, NoMatch } from "@/components/states";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { projectsFiltersOn } from "@/lib/filters-on";
import { useNarrow } from "@/lib/narrow";
import {
  PROJECT_SORT_LABELS,
  PROJECT_SORTS,
  PROJECT_STATE_LABELS,
  PROJECT_STATES,
  type ProjectsSearch,
} from "@/lib/projects-search";

// `/projects` (docs/spec/ui-home.md, Projects and New project): every project, found by a search over
// its name and home repository and filtered by state, in one table sorted by what needs you, with its last 7 days. New
// project, the page's one primary action, sits at the right of the title.

type StateFilter = NonNullable<ProjectsSearch["state"]>;

/** Whether the project is in the state, or in any. */
function inState(row: ProjectSummary, state: StateFilter | undefined) {
  return state === undefined || projectState(row.project) === PROJECT_STATE_LABELS[state];
}

function matches(row: ProjectSummary, text: string) {
  const wanted = text.trim().toLowerCase();
  return (
    !wanted ||
    row.project.name.toLowerCase().includes(wanted) ||
    row.project.home_repo.toLowerCase().includes(wanted)
  );
}

function SearchInput({
  text,
  onText,
  className,
}: {
  text: string;
  onText: (text: string) => void;
  className: string;
}) {
  return (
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
      className={className}
    />
  );
}

interface ToolbarProps {
  rows: readonly ProjectSummary[];
  text: string;
  onText: (text: string) => void;
  search: ProjectsSearch;
  onSearchChange: (search: ProjectsSearch) => void;
}

/** On a narrow window: the state and the order behind the Filters button, beside the title. */
function NarrowToolbar({ rows, text, onText, search, onSearchChange }: ToolbarProps) {
  const on = projectsFiltersOn(search);
  const searched = rows.filter((row) => matches(row, text));
  const names = Object.fromEntries(
    PROJECT_STATES.map((id) => [
      id,
      `${PROJECT_STATE_LABELS[id]} (${String(searched.filter((row) => inState(row, id)).length)})`,
    ]),
  );
  return (
    <div className="flex flex-col gap-3">
      <FiltersSheet
        count={on.length}
        onClear={() => {
          onSearchChange({ sort: search.sort });
        }}
      >
        <FilterSelect
          label="State"
          any={`All (${String(searched.length)})`}
          value={search.state}
          options={PROJECT_STATES}
          names={names}
          onChange={(state) => {
            onSearchChange({ ...search, state });
          }}
        />
        <FilterSelect
          label="Order"
          any={PROJECT_SORT_LABELS.needs}
          value={search.sort}
          options={PROJECT_SORTS}
          names={PROJECT_SORT_LABELS}
          onChange={(sort) => {
            onSearchChange({ ...search, sort });
          }}
        />
      </FiltersSheet>
      <SearchInput text={text} onText={onText} className="w-full" />
      <FilterChips
        filters={on}
        order={search.sort && `Order: ${PROJECT_SORT_LABELS[search.sort]}`}
        onChange={onSearchChange}
      />
    </div>
  );
}

function Toolbar(props: ToolbarProps) {
  const { rows, text, onText, search, onSearchChange } = props;
  if (useNarrow()) return <NarrowToolbar {...props} />;
  const searched = rows.filter((row) => matches(row, text));
  const segments = (["all", ...PROJECT_STATES] as const).map((id) => ({
    id,
    label: id === "all" ? "All" : PROJECT_STATE_LABELS[id],
    count: searched.filter((row) => inState(row, id === "all" ? undefined : id)).length,
  }));
  return (
    <div className="flex flex-wrap items-center gap-3">
      <SearchInput text={text} onText={onText} className="w-72 max-w-full" />
      <Segmented
        label="State"
        segments={segments}
        value={search.state ?? "all"}
        onChange={(id) => {
          onSearchChange({ ...search, state: id === "all" ? undefined : id });
        }}
      />
    </div>
  );
}

/** `/projects`; its state filter and its order live in the URL. */
export function ProjectsPage({
  search,
  onSearchChange,
}: {
  search: ProjectsSearch;
  onSearchChange: (search: ProjectsSearch) => void;
}) {
  const { projects, summaries } = useProjectSummaries();
  const [text, setText] = useState("");
  const shown = sortProjects(
    summaries.filter((row) => matches(row, text) && inState(row, search.state)),
    search.sort,
  );
  return (
    <Page
      title="Projects"
      actions={
        <Button asChild>
          <Link to="/new/project">
            <Icon name="add" />
            New project
          </Link>
        </Button>
      }
    >
      <p className="-mt-3 text-sm text-muted-foreground">
        Every project the factory works on, with its last 7 days.
      </p>
      {projects.isPending && <Loading label="Loading the projects…" />}
      {projects.isError && (
        <ErrorState
          message="Could not load the projects"
          error={projects.error}
          onRetry={() => void projects.refetch()}
        />
      )}
      {projects.data?.length === 0 && (
        <Empty title="No projects yet" sketch="seedling" size="page">
          Plant the first one.
        </Empty>
      )}
      {summaries.length > 0 && (
        <>
          <Toolbar
            rows={summaries}
            text={text}
            onText={setText}
            search={search}
            onSearchChange={onSearchChange}
          />
          {shown.length > 0 ? (
            <ProjectsTable rows={shown} />
          ) : (
            <NoMatch
              title="No project matches."
              onClear={() => {
                setText("");
                onSearchChange({ sort: search.sort });
              }}
            />
          )}
        </>
      )}
    </Page>
  );
}
