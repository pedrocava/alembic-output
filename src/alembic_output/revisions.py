"""Selecting revisions out of a probe run. Pure: dicts in, dicts out."""

from __future__ import annotations

import typing

from . import errors, schema

Revision = dict[str, typing.Any]


def for_head(data: dict[str, typing.Any], head: str | None) -> list[Revision]:
    """The linearized revision list, restricted to one head's ancestry if asked."""
    revs: list[Revision] = data["revisions"]
    heads: list[str] = data["heads"]
    if head is None:
        if len(heads) > 1:
            raise errors.Error(
                "this project has multiple heads, so there is no single end state:\n"
                + "".join(f"  - {h}\n" for h in heads)
                + "  Pick one with --head."
            )
        return revs
    return ancestry(revs, head)


def ancestry(revs: list[Revision], ref: str) -> list[Revision]:
    """A revision reference -> every revision it depends on, in apply order.

    Ancestry, not a slice of the linearized list: sibling branches are interleaved
    arbitrarily-but-validly in that list, so slicing `0002..0003a` would sweep up an unrelated
    `0003b` that isn't on the path at all.
    """
    if ref in ("base", ""):
        return []
    if ref in ("head", "heads"):
        return revs

    matches = [r["rev"] for r in revs if r["rev"] == ref] or [
        r["rev"] for r in revs if r["rev"].startswith(ref)
    ]
    if not matches:
        raise errors.Error(f"unknown revision {ref!r}")
    if len(matches) > 1:
        raise errors.Error(f"ambiguous revision {ref!r} matches {', '.join(matches)}")

    by_id = {r["rev"]: r for r in revs}
    keep: set[str] = set()
    stack = [matches[0]]
    while stack:
        r = stack.pop()
        if r in keep or r not in by_id:
            continue
        keep.add(r)
        stack.extend(by_id[r]["down"])
    return [r for r in revs if r["rev"] in keep]  # keeps topological order


def warnings(data: dict[str, typing.Any], revs: list[Revision]) -> list[dict[str, typing.Any]]:
    """Only the warnings from revisions actually in scope.

    A warning that fires for a revision the user didn't ask about is how people learn to ignore
    warnings.
    """
    in_scope = {r["rev"] for r in revs}
    return [w for w in data["warnings"] if w["rev"] in in_scope]


def snapshot(revs: list[Revision]) -> schema.Snapshot:
    return schema.fold([op for r in revs for op in r["ops"]])
