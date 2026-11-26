from typing import Any

from screener.dsl.models import (
    Add,
    AddColumns,
    Clause,
    ConceptRef,
    DraftClause,
    Patch,
    Remove,
    RemoveCaveat,
    Replace,
    Reset,
    Screen,
    SetLevel,
    SetLimit,
    SetSort,
    SetUniverse,
    Universe,
)
from screener.dsl.validator import Invalid


def group_ids(screen: Screen) -> list[str]:
    return list(dict.fromkeys(c.group for c in screen.clauses))


def apply(screen: Screen, patches: list[Patch]) -> tuple[Screen, list[str]]:
    state = screen
    diff = []
    for p in patches:
        clauses = list(state.clauses)
        change: dict[str, Any] = {}
        if isinstance(p, Add):
            group = "c" + str(1 + max((int(c.group[1:]) for c in clauses), default=0))
            clauses.append(Clause(id=group + ".1", group=group, label=p.label, any_of=p.any_of))
            diff.append("Added " + p.label)
        elif isinstance(p, (Replace, Remove, SetLevel, RemoveCaveat)):
            members = [c for c in clauses if c.group == p.group]
            if not members:
                raise Invalid("UNKNOWN_GROUP", "Choose an existing filter to change.")
            first = members[0]
            rest = [c for c in clauses if c.group != p.group]
            if isinstance(p, RemoveCaveat):
                clauses = [
                    c for c in clauses if c.group != p.group or not c.origin.startswith("caveat:")
                ]
                diff.append("Included lenders")
            elif isinstance(p, Remove):
                clauses = rest
                diff.append("Removed " + first.label)
            else:
                if isinstance(p, SetLevel):
                    if first.origin.startswith("concept:"):
                        name = first.origin.split(":")[1].split("@")[0]
                    elif isinstance(first.any_of[0], ConceptRef):
                        name = first.any_of[0].concept
                    else:
                        raise Invalid("UNKNOWN_CONCEPT", "This filter has an explicit threshold.")
                    replacement = DraftClause(
                        label=first.label,
                        any_of=[ConceptRef(concept=name, level=p.level)],
                    )
                    diff.append(first.label + " → " + p.level)
                else:
                    replacement = DraftClause(label=p.label, any_of=p.any_of)
                    diff.append("Updated " + p.label)
                pos = clauses.index(first)
                clauses = [
                    *rest[:pos],
                    Clause(id=p.group + ".1", group=p.group, **replacement.model_dump()),
                    *rest[pos:],
                ]
        elif isinstance(p, SetUniverse):
            change["universe"] = Universe(index=p.index)
            diff.append("Universe → " + p.index)
        elif isinstance(p, SetSort):
            change["sort"] = p.sort
            diff.append("Updated sort")
        elif isinstance(p, SetLimit):
            change["limit"] = p.limit
            diff.append(f"Limit → {p.limit}")
        elif isinstance(p, AddColumns):
            change["columns"] = list(dict.fromkeys(state.columns + p.columns))
            diff.append("Updated columns")
        elif isinstance(p, Reset):
            state = Screen()
            diff.append("Cleared filters")
            continue
        if len(clauses) > 12:
            raise Invalid("TOO_MANY_CLAUSES", "Use at most 12 clauses.")
        if len(change.get("columns", [])) > 10:
            raise Invalid("TOO_MANY_COLUMNS", "Use at most 10 extra columns.")
        state = Screen.model_validate(
            state.model_copy(update={**change, "clauses": clauses}).model_dump()
        )
    return state, diff
