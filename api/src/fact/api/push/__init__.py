"""
The one notification each of a person's devices holds (`docs/spec/notifications.md`, On a device), sent by Web Push.

- `waiting`: what waits on a person, one function over the state.
- `checks`: when to look at it again (`push_checks`), written in the transaction of what happened.
- `decision`: what a device is sent, from what waits and what it was last sent.
- `delivery`: the checks due, done: each device's decision recorded, then sent.
- `web_push`: the protocol: the key pair, the encryption, the push service's answer.
"""
