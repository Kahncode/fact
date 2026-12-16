# Secrets come from the runner; fact stores none

A harness names the secrets it needs (`secret("NAME")`), and the runner fills them from its own environment: a `.env` file on a person's machine, Actions secrets on GitHub. fact has no secret store, since every place a runner lives already has one and a store would only add liability. Anthropic's terms also do not let a product collect or store people's Claude subscription credentials, so a subscription token stays on its owner's runner.

## Considered options

A sign-in in the UI that stores the Claude credential: against those terms, with users carrying the risk.
