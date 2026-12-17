# Security policy

## Report a vulnerability

Report it privately: open [a private report](https://github.com/Kahncode/fact/security/advisories/new) (the repository's **Security** tab, **Report a vulnerability**). Only you and the maintainers can read it.

Please don't open a public issue, pull request or discussion for a vulnerability: issues here are public, and coding agents read some of them.

Say what an attacker gains, what they need to start from, the steps to reproduce it and the commit you tested. A report without a working exploit is welcome: say what you could not verify.

## What happens next

fact is maintained by a very small team, so replies are best effort. We discuss the report with you there, fix it on `main`, then publish an advisory that credits you unless you prefer otherwise. Please keep the details private until the advisory is out.

## What is covered

fact has no stable release yet: only the latest `main` gets security fixes.

[The security page of the spec](docs/spec/security.md) says whom fact trusts, its threat model and the gaps it accepts. A way past a boundary described there is a vulnerability; an accepted gap is not, but tell us if it is worse than the page says.
