# Harnesses are programs in the sandbox, behind a protocol

fact should run any coding agent, and mix several in one run, without a series of special cases. It knows only a protocol: a request file, transcript events and a result file. Claude Code, Codex and Pi are programs (`fact-harness <name>`) run in the sandbox, and a project may bring its own. There a harness holds nothing the agent does not already have, while the runner process holds the pool, GitHub and Temporal tokens.

## Considered options

- Harness classes in `.fact/` run by the runner: project code beside the runner's credentials.
- fact's harnesses on the host and custom ones in the sandbox: two paths to maintain.
- A provider and account model in fact: pointing an agent at another endpoint is only its environment.
