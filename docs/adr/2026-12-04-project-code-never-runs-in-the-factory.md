# A project's code never runs in a factory process

Temporal's workflow sandbox enforces determinism, not security, and the static check on `.fact/` catches mistakes, not an attacker. A project's workflow code in a factory process would reach the GitHub App key, the service token and every project's runs. So each project has its own Temporal namespace, and its workflows, control activities and workspace steps all run on its own runners, with credentials minted per run. The control worker runs only the factory's own work.

## Consequences

A project runs only while one of its runners is connected. Compute that fact hosts must serve one project and hold no secret of fact's.
