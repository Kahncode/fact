"""
When a signature of the SDK API snapshot (`fact.sdk.api_snapshot`) only extends the published one.

Every existing call still works when it adds keyword-only parameters with defaults, or takes one more type for a
parameter, or for a class attribute a workflow sets (`harness: Harness | HarnessChooser | None`).
"""

SET_BY_PROJECT = "attribute: ClassVar["  # a class attribute a workflow sets, in the snapshot's words


def only_extends(old: object, new: object) -> bool:
    """Whether member or signature `new` is `old` extended, in one of the module's ways."""
    if not isinstance(old, str) or not isinstance(new, str) or old == new:
        return False
    if old.startswith(SET_BY_PROJECT) and new.startswith(SET_BY_PROJECT):
        return _takes(_attribute(old), _attribute(new))
    if "(" not in old or "(" not in new:
        return False
    old_prefix, old = old[: old.index("(")], old[old.index("(") :]  # a method's `async def ` stays as it was
    new_prefix, new = new[: new.index("(")], new[new.index("(") :]
    old_params, old_ret = _split_signature(old)
    new_params, new_ret = _split_signature(new)
    return (old_prefix, old_ret) == (new_prefix, new_ret) and _params_extend(old_params, new_params)


def _params_extend(old: list[str], new: list[str]) -> bool:
    """Whether each of `old` is still taken where it was, and what `new` adds is keyword-only with a default."""
    if len(new) < len(old) or not all(_takes(before, after) for before, after in zip(old, new, strict=False)):
        return False
    if len(new) == len(old):  # the signatures differ, so by the types they take
        return True
    star = next((i for i, p in enumerate(new) if p.startswith("*") and not p.startswith("**")), None)
    added = new[len(old) :]
    if star is None or star >= len(old):  # a `*` added with them is fine; a positional parameter is not
        added = added[1:] if star == len(old) else []
    return bool(added) and all(" = " in p and not p.startswith("*") for p in added)


def _attribute(member: str) -> str:
    """Return `attribute: ClassVar[A | B]` as a parameter, `attribute: A | B`."""
    return f"attribute: {member.removeprefix(SET_BY_PROJECT).removesuffix(']')}"


def _takes(old: str, new: str) -> bool:
    """Whether parameter `new` (`name: A | B = default`) takes all `old` does: equal, or a plain union of more types."""
    if old == new:
        return True
    (old_name, old_types, old_default), (new_name, new_types, new_default) = _parts(old), _parts(new)
    if (old_name, old_default) != (new_name, new_default) or "[" in old_types + new_types:
        return False
    return set(old_types.split(" | ")) < set(new_types.split(" | "))


def _parts(param: str) -> tuple[str, str, str]:
    name, _, rest = param.partition(": ")
    types, _, default = rest.partition(" = ")
    return name, types, default


def _split_signature(signature: str) -> tuple[list[str], str]:
    """Split `(a: int, *, b: str = 'x') -> None` into its top-level parameters and its return annotation."""
    depth, params, current, end = 0, [], "", len(signature)
    for i, char in enumerate(signature[1:], start=1):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            if depth == 0:
                end = i
                break
            depth -= 1
        if char == "," and depth == 0:
            params.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        params.append(current.strip())
    return params, signature[end + 1 :].strip()
