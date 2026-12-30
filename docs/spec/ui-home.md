# Home, projects and New project

The page that spans projects (`/`), a project's own Home, the list of projects, and how a project is created from the UI.

## Home

A factory that works well needs no look at single tasks, so both homes lead with what needs you. They are two different pages: one spans projects, the other is about one project.

### Before the first project

Without a project of your own, Home opens New project (`/new/project`), titled "Start your first project", with what a project is above the repository picker. Home's tabs are not shown. Once the project is created, its onboarding takes over.

While fact reaches no repository the person is an admin of, the page leads with the four steps to a working project, the first one open: give fact access to a repository (**Install the GitHub App**), pick it and name the project, have your coding agent write fact's config and merge it, connect a machine. GitHub sends the person back to this page after the install, and the repositories are read again when the page gets the focus.

Why: a newcomer has not installed the App yet, so the picker would open on an empty list with nothing saying what to do.

Deleting the last project lands there too, with its notice.

### The user home

The user home (`/`) is the Overview of every project: your projects, then what needs you, and nothing else. It has no lists of running or finished work, no numbers or charts across projects, no banner for a paused pool.

Why the projects first: with many projects running, their cards are the best place to see what is going on, and each says how many of its tasks need you.

**Your projects** is a row of cards, one per project, those with tasks needing you first, then by name. Each card is a link as a whole, with an arrow, and shows [what every overview of a project shows](#what-a-project-shows). On a narrow window it is a list, its rows the same as those of [the list of projects](#the-list-of-projects).

The heading is a link to `/projects`, like the other Home sections' headings.

**Needs you** shows the first 5 of what waits on the person across projects, and how many more there are: a row for each project with a [problem to fix](project-problems.md), then the rows of the inbox by priority, and after them the chats whose turn it is, newest first. Rows carry no action buttons.

- Its heading, with its count, opens Home's [Inbox](ui-inbox.md) (`/inbox`), and a row opens its item there; a project problem's row opens the project.
- A chat's row opens the chat, and the line under the list that counts the chats opens Home's [Chats](ui-chats.md).

Why chats here and not in the Inbox: it is the one place that holds everything a [device's notification](notifications.md#on-a-device) counted. The Inbox stays for what blocks runs.

Why a short list and not the inbox itself: with many projects, their cards and a full inbox push each other off the page, and answering several items in a row needs a page of its own. It is also how a project's home shows its inbox.

### Home's Inbox

Home's Inbox (`/inbox`) is the inbox across projects: the same page as a project's [Inbox](ui-inbox.md), its controls in the left sidebar, with the project's name as a square chip on each row. With nothing open, no controls, list or pane show; the empty state's sketch fills the page.

**A project with a problem to fix** has one row, above every item: the project's most severe problem, "Project problem", and "2 more in the project" when it has others. It opens the project, whose banner says all of it and holds the action. Which problems have a row is in [project-problems.md](project-problems.md#project-problems): never a pause, by a person, a usage reserve or the daily budget.

**Nothing is running** is a row for a [starved](glossary.md#tasks) project: active, not paused, writable by you, no run going except those waiting on you, nothing in Next up, and no [project problem](project-problems.md) that holds its runs. The row's subtitle reads "The queue is empty." It opens the project's Queue, whose held groups show what could be released. It is read from state and never stored, so it goes as soon as a task is next up or a run starts. It is a warning: it shows under All and Warnings, which count it, after the open items and above the resolved ones.

Why only starved: every other reason nothing runs is already in front of you. A problem that holds the project's runs has its banner and, unless it is a pause, its own row here, and a task next up starts as soon as the scheduler gets to it, since a pool serves one project and a slot taken means a run of this project is going. The row is only for the one cause nothing else shows: there is no work to start.

The API decides it (`starved` on each project, from indexed reads: an open run, the first ready task, the problems that hold runs); the UI only filters on it.

**Factory** groups the [factory problems](project-problems.md), which appear nowhere else.

### What a project shows

Home's cards, the rows of both lists on a narrow window and the table of `/projects` show the same things of a project:

- its name and its state: Active, Onboarding or Paused;
- how many of its tasks need you;
- its runs going, its paused ones counted apart, and next up;
- the change sets merged in the last 7 days, with a bar per day and when it last merged;
- its cost over the same 7 days.

An onboarding project shows its home repository in place of its numbers, and opens its setup. Any other opens the project.

Why the same everywhere: they differed by page and by window width, so what a person knew of a project depended on where they looked. Only the layout changes: a table where columns are compared and sorted, a card or a row elsewhere.

### A project's home

A project's home is about that project. From top to bottom:

1. The project's [problems](project-problems.md#the-banner), as a banner of one line, when it has any and the viewer may write the project.
2. Its **Inbox** beside its **Queue**. The Inbox shows what asks something of you.
3. Its **last 7 days**, with cost and human actions per day as on its [Insights](ui-insights.md) overview.
4. **Recently finished**.

**Queue** is one card with up to four parts, each shown only when it has something in it. With none, the section says "The queue is empty":

- **Running**: one row per task with what its run does, those waiting on you included.
- **Paused**: one row per task whose run is [paused](runs.md#a-paused-run), with its cause and its end. Not counted in Running.
- **Next up**: numbered in the scheduler's start order. A task that waits only on tasks running or next up joins after them, each of those a link.
- **Held**: a chip per reason with its count, each linking to the Tasks page.

Runner pools, caps and slots are not shown. A run asking for its slot back is running unless it is paused, and a task waiting for a slot is simply next.

Each list shows its first 5 rows and says how many more there are. Its heading, with its count, opens the page that lists them all:

| Section | Opens |
| --- | --- |
| Inbox | The Inbox tab |
| Queue | The Tasks page's Queue |
| Running | The Runs page |
| Paused | The Runs page, on paused runs |
| Recently finished | The Tasks page's Finished view |
| Last 7 days | The Insights tab over the same 7 days |

An Inbox row opens that item in the Inbox, where its Needs you card holds the action. A Running, Paused, Next up or Finished row opens the task's page.

Rows carry no action buttons.

Why: a click on a dense list is risky, and the action belongs where its context is in view.

## Projects and New project

### The list of projects

`/projects` lists every project, under a heading with **New project**, the page's one primary action. Above the table are a search over name and home repository, and filter chips with their counts: All, Active, Onboarding, Paused.

The table is sorted by what needs you. A row shows [what every overview of a project shows](#what-a-project-shows), with the home repository under each name, since the search finds it. On a narrow window the table is a list, without the repository.

### New project

`/new/project` asks for:

1. the home repository, from those the GitHub App reaches, with a link to install the App on another. One that is already a project's home cannot be picked, and links to that project;
2. the project's name;
3. for a home without `.fact/project.yaml`, **Tasks**, under **Set up the project**.

Nothing is asked about merging or agents, because a new project extends the stock configuration ([onboarding.md](onboarding.md)).

A home that already has `.fact/project.yaml` gets a neutral note that fact uses it as it is: the project is live at once, and its setup opens on Connect a runner.

Creating the project opens its setup.

### The setup page

Every page under `/projects/<project>` opens `/projects/<project>/onboarding` until the project is live: there is no Home, Inbox or tab before then.

It is a checklist that ticks itself: the prompt for the person's coding agent and the wait for fact's config on the default branch, then Connect a runner. There is no chat: fact runs nothing before the project has a runner. What it shows at each point is in [onboarding.md](onboarding.md#what-the-page-shows).
