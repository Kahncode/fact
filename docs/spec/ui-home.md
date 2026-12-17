# Home, projects and New project

The page that spans projects (`/`), a project's own Home, the list of projects, and how a project is created from the UI.

## Home

A factory that works well needs no look at single tasks, so both homes lead with what needs you. They are two different pages: one spans projects, the other is about one project.

### Before the first project

Without a project of your own (the factory project does not count), Home opens New project (`/new/project`), titled "Start your first project", with what a project is above the repository picker. Home's tabs are not shown. Once the project is created, its onboarding takes over.

While fact reaches no repository the person is an admin of, the page leads with the four steps to a working project, the first one open: give fact access to a repository (**Install the GitHub App**), pick it and name the project, connect a machine, merge the setup PR. GitHub sends the person back to this page after the install, and the repositories are read again when the page gets the focus.

Why: a newcomer has not installed the App yet, so the picker would open on an empty list with nothing saying what to do.

Deleting the last project lands there too, with its notice.

### The user home

The user home (`/`) is your inbox with your projects above it, and nothing else: no lists of running or finished work, no numbers or charts across projects, no banner for a paused pool.

**Your projects** is a row of cards, one per active project, those with tasks needing you first, then by name. Each card is a link as a whole, with an arrow, and shows:

- the project's name, and that it is paused when it is;
- how many of its tasks need you;
- its runs going and next up;
- the change sets merged in the last 7 days, with a 7-day line and when it last merged.

The factory project has no card: it is in the project switcher and on All projects. The heading's **All projects** opens `/projects`.

**Inbox** is the inbox across projects: the same list and pane as a project's [Inbox](ui-inbox.md), with the project's name as a square chip on each row. With nothing open, no controls, list or pane show; the empty state's sketch fills the page.

**Nothing is running** is a row for a project that is active, not paused and writable while no run is going except those waiting on you. It opens the project's Queue to show why. It is read from state and never stored, so it goes as soon as a run starts.

**Factory** groups the [factory problems](project-problems.md), which appear nowhere else.

### A project's home

A project's home is about that project. From top to bottom:

1. The project's most severe [problem](project-problems.md), as a banner, when it has one.
2. Its **Inbox** beside its **Queue**. The Inbox shows what asks something of you.
3. Its **last 7 days**, with cost and human actions per day as on its [Insights](ui-insights.md) overview.
4. **Recently finished**.

**Queue** is one card with three parts:

- **Running**: one row per task with what its run does, those waiting on you included.
- **Next up**: numbered in the scheduler's start order. A task that waits only on tasks running or next up joins after them, each of those a link.
- **Held**: a chip per reason with its count, each linking to the Tasks page.

Runner pools, caps and slots are not shown. A run asking for its slot back is running, and a task waiting for a slot is simply next.

Each list shows its first 5 rows and says how many more there are. Its heading, with its count, opens the page that lists them all:

| Section | Opens |
| --- | --- |
| Inbox | The Inbox tab |
| Queue | The Tasks page's Queue |
| Running | The Runs page |
| Recently finished | The Tasks page's Finished view |
| Last 7 days | The Insights tab over the same 7 days |

An Inbox row opens that item in the Inbox, where its Needs you card holds the action. A Running, Next up or Finished row opens the task's page.

Rows carry no action buttons.

Why: a click on a dense list is risky, and the action belongs where its context is in view.

## Projects and New project

### The list of projects

`/projects` lists every project, under a heading with **New project**, the page's one primary action. Above the table are a search over name and home repository, and filter chips with their counts: All, Active, Onboarding, Paused.

The table is sorted by what needs you. A row shows:

- the project's name over its home repository;
- its state: Active, Onboarding or Paused;
- how many of its tasks need you, its runs going and next up;
- over the last 7 days: change sets merged (the line, the count, the last merge), failed runs and cost.

An onboarding project's row says its onboarding step and what waits there instead of its numbers; its cost is the factory's. The row opens the onboarding view, any other row the project.

The factory project is listed too, with its runs, tasks and cost. Its state is Built in, and it is described by what it does. Its settings are read-only.

### New project

`/new/project` asks for:

1. the home repository, from those the GitHub App reaches, with a link to install the App on another. One that is already a project's home cannot be picked, and links to that project;
2. the project's name;
3. for a home without `.fact/project.yaml`, **Tasks**, under **Set up the project**.

Where its tasks run is not asked: the form says that a runner, the person's computer or a cloud server, is connected while fact sets the project up.

Nothing is asked about merging or agents, because a new project extends the stock configuration ([onboarding.md](onboarding.md)).

A home that already has `.fact/project.yaml` gets a neutral note that fact checks the file and uses it as it is.

Creating the project starts its onboarding and opens its onboarding view.

### The onboarding view

Every page under `/projects/<project>` opens `/projects/<project>/onboarding` until the project is active: there is no Home, Inbox or tab before then.

The view is the onboarding run laid out as a wizard:

- Its stages are steps down the side: done, current, to come.
- The current stage fills the main pane: an agent's output live, folded as [step output](ui-runs.md) is, and a gate as a form, answered in place rather than in the Inbox.
- The run's cost is marked as the factory's.
- Links lead to the run's page under the factory project and, once it is open, to the onboarding PR.

The PR is reviewed and merged on GitHub; the view builds nothing for it.

Leaving and coming back finds the run where it is. **Stop** shows while the run goes, **Restart** and **Abandon** once it ended. What onboarding does is in [onboarding.md](onboarding.md).
