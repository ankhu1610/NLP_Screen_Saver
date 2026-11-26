from typing import Literal

from pydantic import Field

from screener.dsl.models import (
    Add,
    DraftClause,
    Patch,
    Screen,
    SortKey,
    Strict,
    Universe,
)
from screener.dsl.patches import apply
from screener.dsl.validator import Invalid

Intent = Literal[
    "new_screen",
    "refine",
    "explain_match",
    "explain_miss",
    "stock_lookup",
    "define_term",
    "save_screen",
    "create_alert",
    "run_saved",
    "list_saved",
    "advice_request",
    "help",
    "out_of_scope",
]


class Draft(Strict):
    universe: Universe | None = None
    clauses: list[DraftClause] = Field(default_factory=list, max_length=12)
    sort: list[SortKey] | None = None
    limit: int | None = Field(default=None, ge=1, le=200)
    columns: list[str] | None = None


class Unsupported(Strict):
    phrase: str
    reason: Literal["no_data", "not_a_filter"]


class Clarification(Strict):
    question: str
    options: list[str] = Field(min_length=2, max_length=4)


class AlertDraft(Strict):
    kind: Literal["screen_change", "stock_condition", "screen_digest"]
    stock_mention: str | None = None
    condition: DraftClause | None = None
    channels: list[Literal["in_app", "email"]] = Field(default_factory=lambda: ["in_app"])


class ParseResult(Strict):
    intent: Intent
    new_screen: Draft | None = None
    patches: list[Patch] | None = None
    stock_mentions: list[str] | None = None
    metrics: list[str] | None = None
    term: str | None = None
    name: str | None = None
    alert: AlertDraft | None = None
    unsupported: list[Unsupported] = Field(default_factory=list)
    clarification: Clarification | None = None


def proposed(result: ParseResult, current: Screen) -> tuple[Screen, list[str]]:
    if result.clarification:
        return current, []
    if result.intent == "new_screen":
        draft = result.new_screen
        if draft is None:
            if result.unsupported:
                return current, []
            raise Invalid("MISSING_DRAFT", "A new screen needs a filter definition.")
        start = Screen(**draft.model_dump(exclude={"clauses"}, exclude_none=True))
        return apply(start, [Add(op="add_clause", **c.model_dump()) for c in draft.clauses])
    if result.intent == "refine":
        if not result.patches:
            raise Invalid("MISSING_PATCH", "A refinement needs a filter change.")
        return apply(current, result.patches)
    return current, []
