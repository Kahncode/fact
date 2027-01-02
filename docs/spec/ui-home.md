# Home, projects and New project

The page that spans projects (`/`), a project's own Home, the list of projects, and how a project is created from the
UI.

## Home

A factory that works well needs no look at single tasks, so both homes lead with what needs you. They are two different
pages: one spans projects, the other is about one project.

### Before the first project

Without a project of your own, Home opens New project (`/new/project`), titled "Start your first project", with what a
project is above the repository picker. Home's tabs are not shown. Once the project is created, its onboarding takes
over.

While fact reaches no repository the person is an admin of, the page leads with the four steps to a working project, the
first one open: give fact access to a repository (**Install the GitHub App**), pick it and name the project, have your
coding agent write fact's config and merge it, connect a machine. GitHub sends the person back to this page after the
install, and the repositories are read again when the page gets the focus.

Why: a newcomer has not installed the App yet, so the picker would open on an empty list with nothing saying what to do.

Deleting the last project lands there too, with its notice.

### The user home

The user home (`/`) is the Overview of every project: your projects, then what needs you, and nothing else. It has no
lists of running or finished work, no charts, no banner for a paused pool. Numbers across projects have [a tab of their
own](ui-insights.md#insights-across-projects), so the Overview stays about what needs you.

Why the projects first: with many projects running, their cards are the best place to see what is going on, and each
says how many of its tasks need you.

**Your projects** is a row of cards, one per project, those with tasks needing you first, then by name. Each card is a
link as a whole, with an arrow, and shows [what every overview of a project shows](#what-a-project-shows). On a narrow
window it is a list, its rows the same as those of [the list of projects](#the-list-of-projects).

The heading is a link to `/projects`, like the other Home sections' headings.

**Needs you** shows the first 5 of what waits on the person across projects, and how many more there are: a row for each
project with a [problem to fix](project-problems.md), then the rows of the inbox that ask something of the person, by
priority, and after them the chats whose turn it is, newest first. Rows carry no action buttons.

- Its heading, with its count, opens Home's [Inbox](ui-inbox.md) (`/inbox`), and a row opens its item there; a project
  problem's row opens the project.
- A chat's row opens the chat, and the line under the list that counts the chats opens Home's [Chats](ui-chats.md).

News, such as a failed run or what a workflow tells, is only in the Inbox. Why: five rows are for what waits on the
person, and news would take their place.

Why chats here and not in the Inbox: it is the one place that holds everything a [device's
notifications](notifications.md#on-a-device) count. The Inbox stays for what blocks runs.

Why a short list and not the inbox itself: with many projects, their cards and a full inbox push each other off the
page, and answering several items in a row needs a page of its own. It is also how a project's home shows its inbox.

### Home's Inbox

Home's Inbox (`/inbox`) is the inbox across projects: the same page as a project's [Inbox](ui-inbox.md), its controls in
the left sidebar, with the project's name as a square chip on each row. With nothing open, no controls, list or pane
show; the empty state's sketch fills the page.

**A project with a problem to fix** has one row, above every item: the project's most severe problem, "Project problem",
and "2 more in the project" when it has others. It opens the project, whose banner says all of it and holds the action.
Which problems have a row is in [project-problems.md](project-problems.md#project-problems): never a pause, by a person,
a usage reserve or the daily budget.

**A project with nothing to start has no row**, in either Inbox. An empty queue is a normal state, not a problem: not
every project always has work. Its card already shows how many tasks run and are next, and its own Home shows the queue.

**Factory** groups the [factory problems](project-problems.md), which appear nowhere else.

### What a project shows

Home's cards, the rows of both lists on a narrow window and the table of `/projects` show the same things of a project:

- its name and its state: Active, Onboarding or Paused;
- how many of its tasks need you;
- its runs going, its paused ones counted apart, and next up;
- the change sets merged in the last 7 days, with a bar per day, and when it last merged;
- its cost over the same 7 days.

The merges and the cost of the 7 days are [Insights' numbers](ui-insights.md#computed-once-up-to-yesterday): read from
the day summaries, they end yesterday and count a run on the day it was created. When it last merged, its runs and next
up are live.

Why: these overviews can refresh every 30 seconds while they are open, and adding up every project's runs each time is a
large read for two numbers that move slowly. A merge of today shows at once in when it last merged, and in the bars
tomorrow.

An onboarding project shows its home repository in place of its numbers, and opens its setup. Any other opens the
project.

Why the same everywhere: they differed by page and by window width, so what a person knew of a project depended on where
they looked. Only the layout changes: a table where columns are compared and sorted, a card or a row elsewhere.

### A project's home

A project's home is about that project. From top to bottom:

1. The project's [problems](project-problems.md#the-banner), as a banner of one line, when it has any and the viewer may
   write the project.
2. Its **Inbox** beside its **Queue**. The Inbox shows what asks something of you, by priority.
3. Its **last 7 days**, with cost and human actions per day as on its [Insights](ui-insights.md) overview.
4. **Recently finished**.

**Queue** is one card of 5 rows, shared by up to three parts in this order. What runs comes first, so a later part shows
only where the ones before it leave room. With nothing in any, the section says "The queue is empty":

- **Running**: one row per task with what its run does.
- **Paused**: one row per task whose run is [paused](runs.md#a-paused-run), with its cause and its end. Not counted in
  Running.
- **Next up**: numbered in the scheduler's start order. A task that waits only on tasks running or next up joins after
  them, each of those a link.

A task that waits on you is in neither Running nor Paused, nor in their counts. Why: the Inbox beside the Queue already
shows it.

Each part's heading counts all it has, and one line under them says how many more tasks the queue holds. Held tasks are
not here: an empty queue then shows as one, and the Tasks page lists them by reason.

Why: with 5 rows for each part, the Queue grew to three times the Inbox beside it and left the Inbox's card mostly
empty.

Runner pools, caps and slots are not shown. A run asking for its slot back is running unless it is paused, and a task
waiting for a slot is simply next.

The Inbox and Recently finished show their first 5 rows too. A section's heading, with its count, opens the page that
lists them all:

| Section | Opens |
| --- | --- |
| Inbox | The Inbox tab |
| Queue | The Tasks page's Queue |
| Recently finished | The Tasks page's Finished view |
| Last 7 days | The Insights tab over the same 7 days, which end [yesterday](ui-insights.md#computed-once-up-to-yesterday) |

An Inbox row opens that item in the Inbox, where its Needs you card holds the action. A Running, Paused, Next up or
Finished row opens the task's page.

Rows carry no action buttons.

Why: a click on a dense list is risky, and the action belongs where its context is in view.

## Projects and New project

### The list of projects

`/projects` lists every project, under a heading with **New project**, the page's one primary action. Above the table
are a search over name and home repository, and filter chips with their counts: All, Active, Onboarding, Paused.

The table is sorted by what needs you. A row shows [what every overview of a project shows](#what-a-project-shows), with
the home repository under each name, since the search finds it. On a narrow window the table is a list, without the
repository.

### New project

`/new/project` asks for:

1. the home repository, from those the GitHub App reaches, with a link to install the App on another. One that is
   already a project's home cannot be picked, and links to that project;
2. the project's name;
3. for a home without `.fact/project.yaml`, **Tasks**, under **Set up the project**.

Nothing is asked about merging or agents, because a new project extends the stock configuration
([onboarding.md](onboarding.md)).

A home that already has `.fact/project.yaml` gets a neutral note that fact uses it as it is: the project is live at
once, and its setup opens on Connect a runner.

Creating the project opens its setup.

### The setup page

Every page under `/projects/<project>` opens `/projects/<project>/onboarding` until the project is live: there is no
Home, Inbox or tab before then.

It is a checklist that ticks itself: the prompt for the person's coding agent and the wait for fact's config on the
default branch, then Connect a runner. There is no chat: fact runs nothing before the project has a runner. What it
shows at each point is in [onboarding.md](onboarding.md#what-the-page-shows).
