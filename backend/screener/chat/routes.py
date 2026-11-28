import json
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import Field
from rapidfuzz import fuzz, process
from sqlalchemy import func, insert, select, update

from screener.api.v1.types import Conversation
from screener.catalog import CATALOG, read_yaml
from screener.core.auth import get_owned, rate, require
from screener.db import models as m
from screener.db.session import Database, now, owned, uid
from screener.dsl.models import Patch, Screen, Strict
from screener.dsl.patches import apply
from screener.dsl.validator import Invalid
from screener.engine.daily_movers import daily_movers, movers_request, weekly_movers
from screener.engine.executor import Result, execute, explain_symbol
from screener.nlp.models import proposed
from screener.nlp.parser import ServiceUnavailable

router = APIRouter()


class ConversationDraft(Strict):
    screen: Screen = Screen()
    title: str = Field(default="Untitled screen", min_length=1, max_length=100)


class Message(Strict):
    message: str = Field(min_length=1, max_length=500)
    revision: int | None = Field(default=None, ge=0)


class Edit(Strict):
    patches: list[Patch] = Field(default_factory=list, max_length=12)
    undo: bool = False
    revision: int | None = Field(default=None, ge=0)


class Updated(Strict):
    conversation: Conversation
    results: Result
    diff: list[str]


def public(record: dict[str, Any]) -> dict[str, Any]:
    return {k: record[k] for k in Conversation.model_fields}


@router.post("/conversations", response_model=Conversation, status_code=201)
def new(body: ConversationDraft, request: Request) -> Any:
    a = require(request, write=True)
    db = request.app.state.db
    from screener.dsl.validator import validate
    from screener.engine.executor import choices

    screen = validate(body.screen, choices(db)).screen
    row = {
        "id": uid(),
        "user_id": a.id,
        "title": body.title,
        "screen": screen.model_dump(),
        "history": [],
        "messages": [],
        "revision": 0,
        "created_at": now(),
        "updated_at": now(),
    }
    with db.app.begin() as conn:
        conn.execute(insert(m.conversations).values(**row))
    return public(row)


@router.get("/conversations", response_model=list[Conversation])
def list_conversations(request: Request) -> Any:
    a = require(request)
    with request.app.state.db.app.connect() as conn:
        return [
            public(dict(r))
            for r in conn.execute(
                owned(m.conversations, a.id).order_by(m.conversations.c.updated_at.desc()).limit(50)
            ).mappings()
        ]


def fetch(db: Database, user: str, item: str, revision: int | None = None) -> dict[str, Any]:
    with db.app.connect() as conn:
        record = get_owned(conn, m.conversations, user, item)
    if revision is not None and record["revision"] != revision:
        raise HTTPException(409, "The screen changed in another tab. Reload and try again.")
    return record


@router.get("/conversations/{item}", response_model=Conversation)
def get_conversation(item: str, request: Request) -> Any:
    return public(fetch(request.app.state.db, require(request).id, item))


def persist(
    db: Database,
    row: dict[str, Any],
    screen: Screen,
    history: list[Any],
    messages: list[Any],
    title: str,
) -> dict[str, Any]:
    change = {
        "screen": screen.model_dump(),
        "history": history[-30:],
        "messages": messages[-120:],
        "title": title,
        "revision": row["revision"] + 1,
        "updated_at": now(),
    }
    with db.app.begin() as conn:
        written = conn.execute(
            update(m.conversations)
            .where(
                m.conversations.c.id == row["id"],
                m.conversations.c.user_id == row["user_id"],
                m.conversations.c.revision == row["revision"],
            )
            .values(**change)
        )
        if written.rowcount != 1:
            raise HTTPException(409, "The screen changed in another tab. Reload and try again.")
    return public({**row, **change})


@router.post("/conversations/{item}/patch", response_model=Updated)
def patch(item: str, body: Edit, request: Request) -> Any:
    a = require(request, write=True)
    rate(request, "patch:" + a.id, 120, 60)
    db = request.app.state.db
    row = fetch(db, a.id, item, body.revision)
    history = list(row["history"])
    current = Screen.model_validate(row["screen"])
    if body.undo:
        if not history:
            raise HTTPException(409, "There are no changes to undo.")
        next_screen = Screen.model_validate(history.pop())
        diff = ["Undid the last screen change"]
    else:
        if not body.patches:
            raise HTTPException(422, "Provide at least one change.")
        next_screen, diff = apply(current, body.patches)
        history.append(current.model_dump())
    result = execute(db, next_screen)
    turns = row["messages"] + [
        {
            "role": "assistant",
            "intent": "refine",
            "text": f"{result.total} stocks match.",
            "diff": diff,
        }
    ]
    updated = persist(db, row, result.screen, history, turns, row["title"])
    return {"conversation": updated, "results": result, "diff": diff}


def resolve(db: Database, mention: str) -> tuple[str | None, list[str]]:
    aliases = read_yaml("stock_aliases.yaml")
    term = aliases.get(mention.lower(), mention).strip().lower()
    with db.ro.connect() as conn:
        if conn.dialect.name == "postgresql":
            exact = conn.scalar(
                select(m.snapshot.c.symbol)
                .where(
                    (func.lower(m.snapshot.c.symbol) == term)
                    | (func.lower(m.snapshot.c.name) == term)
                )
                .order_by(m.snapshot.c.symbol)
                .limit(1)
            )
            if exact:
                return exact, []
            score = func.greatest(
                func.similarity(term, m.snapshot.c.symbol),
                func.word_similarity(term, m.snapshot.c.name),
            )
            candidates = conn.execute(
                select(m.snapshot.c.symbol, score)
                .where(score >= 0.35)
                .order_by(score.desc(), m.snapshot.c.symbol)
                .limit(2)
            ).all()
            if not candidates:
                return None, []
            if len(candidates) > 1 and candidates[0][1] - candidates[1][1] < 0.06:
                return None, [row[0] for row in candidates]
            return candidates[0][0], []
        stocks = conn.execute(select(m.snapshot.c.symbol, m.snapshot.c.name)).all()
    for sym, name in stocks:
        if term in {sym.lower(), name.lower()}:
            return sym, []
    names = {name: sym for sym, name in stocks}
    hits = process.extract(
        term,
        names.keys(),
        scorer=fuzz.WRatio,
        processor=str.lower,
        score_cutoff=55,
        limit=2,
    )
    if not hits:
        return None, []
    if len(hits) > 1 and hits[0][1] - hits[1][1] < 6:
        return None, [names[hit[0]] for hit in hits]
    return names[hits[0][0]], []


def sse(event: str, data: Any) -> str:
    return (
        "event: "
        + event
        + "\ndata: "
        + json.dumps(data, ensure_ascii=False, allow_nan=False)
        + "\n\n"
    )


@router.post("/conversations/{item}/messages", response_class=StreamingResponse)
def message(item: str, body: Message, request: Request) -> StreamingResponse:
    a = require(request, write=True)
    db = request.app.state.db
    rate(request, "language:" + a.id, 20, 60)
    rate(request, "language-day:" + a.id, db.cfg.llm_daily_cap_per_user, 86400)
    row = fetch(db, a.id, item, body.revision)

    def stream() -> Iterator[str]:
        try:
            yield sse("status", {"stage": "parsing"})
            current = Screen.model_validate(row["screen"])
            movers = movers_request(body.message)
            if movers:
                # Answered by fixed rules over published prices; the current screen is kept.
                yield sse("status", {"stage": "running"})
                period, top = movers
                report = (weekly_movers if period == "week" else daily_movers)(db, top)
                text = report.summary()
                kind = period.replace("day", "daily").replace("week", "weekly") + "_movers"
                turns = row["messages"] + [
                    {"role": "user", "intent": None, "text": body.message},
                    {"role": "assistant", "intent": kind, "text": text, "diff": []},
                ]
                updated = persist(db, row, current, list(row["history"]), turns, row["title"])
                yield sse(kind, report.model_dump())
                yield sse("message", {"text": text, "unsupported": []})
                yield sse("done", {"message_id": uid(), "conversation": updated})
                return
            result, mode = request.app.state.parser.parse(body.message, current, row["messages"])
            intent = result.intent
            yield sse("status", {"stage": "validating"})
            next_screen, diff = proposed(result, current)
            history = list(row["history"])
            changes = bool(diff) or (
                intent == "new_screen"
                and result.new_screen is not None
                and not result.clarification
            )
            text = ""
            extra: list[tuple[str, Any]] = []
            words = [u.phrase for u in result.unsupported]
            if result.clarification:
                text = result.clarification.question
                extra.append(("clarification", result.clarification.model_dump()))
            elif intent in {
                "explain_match",
                "explain_miss",
                "stock_lookup",
                "advice_request",
            }:
                mentions = result.stock_mentions or []
                symbol, options = resolve(db, mentions[0]) if mentions else (None, [])
                if options:
                    text = "Which stock did you mean?"
                    extra.append(
                        (
                            "clarification",
                            {
                                "question": text,
                                "options": ["Why is " + s + " here?" for s in options],
                            },
                        )
                    )
                elif symbol:
                    evidence = explain_symbol(db, current, symbol)
                    text = evidence.summary
                    with db.ro.connect() as conn:
                        stock = (
                            conn.execute(select(m.snapshot).where(m.snapshot.c.symbol == symbol))
                            .mappings()
                            .one()
                        )
                    from screener.engine.explain import display

                    if intent in {"stock_lookup", "advice_request"}:
                        entries = [
                            CATALOG.metrics[k].label + " " + display(stock[k], k)
                            for k in (result.metrics or ["close", "pe_ttm", "roe"])
                        ]
                        text += " " + " · ".join(entries) + "."
                    extra.append(("explanation", evidence.model_dump()))
                else:
                    text = "That stock is unavailable in this dataset."
                if intent == "advice_request":
                    text = (
                        "I can show financial metrics and how a stock meets your criteria. " + text
                    )
            elif intent == "define_term":
                term = CATALOG.metrics.get(result.term or "")
                text = (
                    term.label + " — " + term.formula + "."
                    if term
                    else CATALOG.concepts.get(result.term, {}).get("label", "Unknown term")
                )
            elif intent in {"save_screen", "create_alert"}:
                text = "Review the details to confirm."
                payload = {
                    "name": result.name or row["title"],
                    "screen": current.model_dump(),
                    "alert": result.alert.model_dump() if result.alert else None,
                }
                if result.alert and result.alert.kind == "stock_condition":
                    symbol, options = resolve(db, result.alert.stock_mention or "")
                    if not symbol:
                        text = "Select an available stock for this alert."
                        extra.append(
                            (
                                "clarification",
                                {
                                    "question": text,
                                    "options": options
                                    or ["Show all stocks", "Keep current screen"],
                                },
                            )
                        )
                    else:
                        payload["symbol"] = symbol
                if not extra:
                    extra.append(("confirm", {"action": intent, "payload": payload}))
            elif intent in {"list_saved", "run_saved"}:
                with db.app.connect() as conn:
                    library = list(conn.execute(owned(m.saved, a.id)).mappings())
                if intent == "list_saved":
                    text = (
                        "Saved screens: "
                        + (", ".join(s["name"] for s in library) or "none yet")
                        + "."
                    )
                else:
                    hits = process.extract(
                        result.name or "",
                        [s["name"] for s in library],
                        scorer=fuzz.WRatio,
                        processor=str.lower,
                        limit=2,
                        score_cutoff=55,
                    )
                    if hits and (len(hits) == 1 or hits[0][1] - hits[1][1] >= 6):
                        entry = next(s for s in library if s["name"] == hits[0][0])
                        next_screen = Screen.model_validate(entry["screen"])
                        changes = True
                        diff = ["Opened " + entry["name"]]
                    else:
                        text = (
                            "Choose a saved screen."
                            if hits
                            else "No saved screen matched that name."
                        )
                        if hits:
                            extra.append(
                                (
                                    "clarification",
                                    {
                                        "question": text,
                                        "options": ["Run " + h[0] for h in hits],
                                    },
                                )
                            )
            elif intent in {"help", "out_of_scope"}:
                text = "Try a screening condition such as ROE above 15%, low debt, or RSI below 30. You can also use Add filter."
            elif words and not changes:
                text = "This dataset does not cover " + ", ".join(words) + "."
            if changes and not result.clarification:
                yield sse("status", {"stage": "running"})
                data = execute(db, next_screen)
                next_screen = data.screen
                history.append(row["screen"])
                text = f"{data.total} stocks match your screen."
                yield sse("status", {"stage": "explaining"})
                extra = [
                    (
                        "interpretation",
                        {
                            "intent": intent,
                            "screen": next_screen.model_dump(),
                            "diff": diff,
                            "warnings": data.warnings,
                            "unsupported": words,
                            "parser": mode,
                        },
                    ),
                    ("results", data.model_dump()),
                    *extra,
                ]
            messages = row["messages"] + [
                {"role": "user", "intent": None, "text": body.message},
                {
                    "role": "assistant",
                    "intent": intent,
                    "text": text,
                    "diff": diff,
                    "unsupported": words,
                },
            ]
            updated = persist(
                db,
                row,
                next_screen,
                history,
                messages,
                body.message[:80]
                if row["title"] == "Untitled screen" and changes
                else row["title"],
            )
            for event, data in extra:
                yield sse(event, data)
            yield sse("message", {"text": text, "unsupported": words})
            if changes:
                suggestions = (
                    ["Only large caps", "Sort by ROE", "Why isn't FX07 here?"]
                    if db.cfg.data_source == "fixture"
                    else ["Only large caps", "Sort by ROE", "Save this screen"]
                )
                yield sse("suggestions", {"items": suggestions})
            yield sse("done", {"message_id": uid(), "conversation": updated})
        except (Invalid, HTTPException, ServiceUnavailable) as exc:
            yield sse(
                "error",
                {
                    "code": getattr(exc, "code", "CONVERSATION_ERROR"),
                    "detail": str(exc),
                },
            )

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
