# Fill in fact's config for this repository

You are onboarding a repository onto fact, in a fact run workspace at `$workspace`. `WORKSPACE.md` there lists the repository's folder and branch. The repository is a git clone on the onboarding branch, cloned shallow: only its tip is there. Onboarding already committed its `.fact/project.yaml` and `.fact/repo.yaml`. You fill in what they left for the repository to say, from what you read in the repository.

## The onboarding

$context

## The request

The request is the task above.

## What to fill in

1. **`.fact/repo.yaml`**: the repository's commands. Each key is a list of commands, each command an argv list run from the clone's root, one after the other:
   - `setup`: what makes a fresh clone ready to lint, test and build (install the dependencies, such as `[npm, ci]` or `[uv, sync]`).
   - `lint`: the linters and format checks, in check mode (never a command that rewrites files, such as `--fix`).
   - `test`: the tests.
   - `build`: the build, when the repository has one.

   For example, for a repository whose CI runs `npm ci`, then `npm test`:

   ```yaml
   setup:
     - [npm, ci]
   lint: []
   test:
     - [npm, test]
   build: []
   ```

   Leave a key `[]` when the repository has nothing for it. Never wrap a command in a shell (`[sh, -c, ...]`) unless the repository's own CI does.
2. **`.fact/project.yaml`**: keep the person's choices (the repositories, task source and runner pool) as they are. Fill only what onboarding left at a default the repository says otherwise about, such as the home repository's `role`, and keep the `fact` range.

Keep every file and value of `.fact/` that a person wrote; fill only what onboarding wrote or left empty. Leave the workflows, hooks and prompts as they are, and add none.

## A project extending a base

A project extending a base (`extends` in `.fact/project.yaml`: `extends: stock` is fact's own workflows) holds only its own files: onboarding writes `extends: stock`, so this project's workflows, hooks and prompts are fact's own. The base gives its `workflows/`, `hooks/`, `prompts/` and `templates/`, which are not in this repository; fact and its check lay the project's `.fact/` over them. A file of the project's at a base file's path (such as `.fact/prompts/implement.md`) replaces the base's file whole: nothing is merged or appended, and the copy no longer follows the base's updates, so never copy a base file into the project unless the project needs it to differ. `project.yaml`, `repo.yaml`, `schedules/` and `sandboxes/` are always the project's own.

## Where the commands come from, in this order

1. **The CI workflows first** (`.github/workflows/*.yml` and `*.yaml`, or another CI's files such as `.gitlab-ci.yml`, `.circleci/config.yml`, `azure-pipelines.yml`): the commands they run are known to pass there. Take the commands themselves, not the CI's own actions: `actions/setup-node` installs Node, the step after it running `npm ci` is the setup command.
2. **Then the package manifests and task runners** (`package.json` scripts, `pyproject.toml`, `Makefile`, `Cargo.toml`, `go.mod`, `justfile`, ...), for what the CI does not say.
3. **Then the README** and the contributing guide, for what neither says.

When sources disagree, the earlier one wins. Never invent a command no source names: leave the key `[]` and say so in your notes.

## Rules

- **Never run the repository's code.** You read, search and edit files and run git, nothing else: no installs, builds, tests or scripts. Running the commands to check them is not your job; the run's sandbox does it once the project is active.
- Use `git log` and `git show` to read the repository's history when it helps; never push, and never create, switch or touch another branch.
- Commit what you changed on the branch you are on, with a message such as `chore(fact): fill in the repository's commands`. Never rewrite existing commits.
- When the onboarding above has a person's note from `review`, do what it asks, on top of what is committed.

## Final answer

No one can answer questions or approve anything during this session: a tool call that would need approval is refused. Work around a refusal if you can; otherwise stop.

End with the structured answer:

- `status`: `done` when what you filled in is committed; `blocked` when you could not finish.
- `summary`: a few lines: what you filled in.
- `notes`: for the person reviewing the onboarding, a markdown list with one line per command you wrote (and per value of `project.yaml` you changed): the key, the command, and the file it came from with its line or job, such as ``- `test`: `npm test`, from `.github/workflows/ci.yml` (job `test`, step "Run tests")``. Then each key you left empty and why.
- `blocker`: when blocked, what stopped you and what would unblock it.
- `question`: when blocked because you need information or a decision only a person can give: the question to ask them, self-contained. fact asks it and resumes you with the answer. Leave it out for any other blocker.
- `retryable`: when blocked, `true` only if the cause was temporary and outside your control and a later attempt with nothing changed by a person would likely succeed.
