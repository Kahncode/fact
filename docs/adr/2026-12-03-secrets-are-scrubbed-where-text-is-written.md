# Secrets are scrubbed where text is written

Agents' output can hold secrets. They are removed when text is stored, posted or pushed, never when it is read: writes
are far rarer than reads, so a real detection engine can run on each, nothing at rest holds a secret, and a post or a
push cannot be taken back. Detection is betterleaks plus the exact values of the secrets the process holds.

## Considered options

- Scrubbing on read: a subprocess per response is too slow, and a reduced engine would differ from the one guarding
  posts.
- Our own list of patterns: not ours to maintain for something this critical.
- TruffleHog and ggshield: they send candidates to outside services.
- Honouring a repository's allowlist: the agent can write it.

## Consequences

The original text is gone for good, false positives included.
