"""
The notifications a person's devices hold (`docs/spec/notifications.md`, On a device), sent by Web Push.

A device holds two at most: one for the chats, one for everything else.

- `waiting`: what waits on a person, one function over the state; `waiting_chats` is its chats.
- `decision`: what a device is sent, from what waits and what it was last sent.
- `delivery`: the checks due, done: each device's decision recorded, then sent.
- `web_push`: the protocol: the key pair, the encryption, the push service's answer.

When to look at what waits again is `fact.api.push_checks`, outside this package: every session writes those rows.
"""
