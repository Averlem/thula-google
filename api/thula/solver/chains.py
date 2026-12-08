"""Replacement chains: who filled whose place.

For each post, the people who left it are paired with the people who entered it, in a fixed order
(recruits first, then teachers by priority, then id). When several people leave and enter the same post the
pairing is a presentation choice, not a fact; the order above makes it deterministic and is documented.

A chain starts at a mover nobody replaced (a recruit, or a teacher whose old place stays open) and follows
"X took the place Y left" until it reaches someone who took an open vacancy. Swaps with no start are cycles.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from thula.solver.model import Instance


@dataclass
class Link:
    person_id: str
    kind: str  # recruit | teacher
    from_post: str | None
    to_post: str
    replaces: str | None  # the person whose place this mover took (None = filled an open vacancy)


@dataclass
class Chain:
    id: str
    links: list[Link]
    kind: str  # recruit_chain | open_start | cycle
    meta: dict = field(default_factory=dict)

    @property
    def teachers_released(self) -> int:
        return sum(1 for link in self.links if link.kind == "teacher")

    @property
    def people_placed(self) -> int:
        return len(self.links)


def extract_chains(inst: Instance, assignment: dict[str, str | None], priority: dict[str, int] | None = None) -> list[Chain]:
    priority = priority or {}
    origin: dict[str, str | None] = {t.id: t.post_id for t in inst.teachers}
    origin.update({r.id: None for r in inst.recruits})
    movers = [p for p, dest in assignment.items() if dest is not None and dest != origin.get(p)]
    is_recruit = {r.id for r in inst.recruits}

    leavers: dict[str, list[str]] = {}
    entrants: dict[str, list[str]] = {}
    for p in movers:
        if origin[p] is not None:
            leavers.setdefault(origin[p], []).append(p)
        entrants.setdefault(assignment[p], []).append(p)

    replaces: dict[str, str | None] = {p: None for p in movers}
    replaced_by: dict[str, str] = {}
    for post, ins in entrants.items():
        ins = sorted(ins, key=lambda p: (p not in is_recruit, -priority.get(p, 0), p))
        outs = sorted(leavers.get(post, []), key=lambda p: (-priority.get(p, 0), p))
        for a, b in zip(ins, outs):
            replaces[a] = b
            replaced_by[b] = a

    def link(p: str) -> Link:
        return Link(p, "recruit" if p in is_recruit else "teacher", origin[p], assignment[p], replaces[p])  # type: ignore[arg-type]

    chains: list[Chain] = []
    seen: set[str] = set()
    starts = sorted((p for p in movers if p not in replaced_by), key=lambda p: (p not in is_recruit, p))
    for s in starts:
        path, cur = [], s
        while cur is not None and cur not in seen:
            seen.add(cur)
            path.append(link(cur))
            cur = replaces[cur]
        kind = "recruit_chain" if s in is_recruit else "open_start"
        chains.append(Chain(f"c{len(chains) + 1}", path, kind))
    for p in sorted(movers):  # whatever is left is a swap cycle
        if p in seen:
            continue
        path, cur = [], p
        while cur is not None and cur not in seen:
            seen.add(cur)
            path.append(link(cur))
            cur = replaces[cur]
        chains.append(Chain(f"c{len(chains) + 1}", path, "cycle"))
    return chains
