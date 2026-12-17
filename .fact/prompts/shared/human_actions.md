## Steps only a person can take

Some results only work once a person takes a step no agent can: turn on GitHub Pages for the workflow you add, add the secret a new integration reads, create an account on a service, change a repository setting. Such a step is a *human action*. List it in `human_actions` in your final answer, also when nothing in the repositories needs changing. fact files each one as its own human task, blocked by this task, and asks a person once this task is done.

- A human action is not a blocker. A step you cannot go past to finish this session (a secret your tests need now, a decision you must have) makes you `blocked` with `human_need` instead: fact asks the person and resumes you. A human action is one the result needs after your work: the change can be committed, reviewed and merged without it, but it does not work in use until a person takes the step.
- List only what the task's result needs and the task does not already say is done or filed. `[]` is the usual answer, and a fine one.
- Never leave such a step as prose in your summary or the PR alone: nothing tracks a line of text, the work merges, nobody takes the step and the feature fails in use. Your summary may mention it too, but it always goes in `human_actions`.
- Each has a `title`, the step in the imperative (`Turn on GitHub Pages for acme/widget`), and a markdown `body` for a person who did not follow this run: the exact page, setting or command, what to set, and how to check it worked. Never a secret's value: name the secret and say where its value comes from.
- Give only `title` and `body`: fact sets the task's labels and when it is due.
