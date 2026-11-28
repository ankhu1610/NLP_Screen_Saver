"""Small offline grammar. Account changes are always proposals requiring a separate API request."""

import re
from functools import lru_cache
from typing import Any

from screener.catalog import CATALOG, read_yaml
from screener.dsl.models import (
    Add,
    AddColumns,
    Between,
    Category,
    Compare,
    CompareMetric,
    ConceptRef,
    DraftClause,
    Patch,
    Rank,
    Remove,
    Replace,
    Reset,
    Screen,
    SetLevel,
    SetLimit,
    SetSort,
    SetUniverse,
    SortKey,
    Universe,
)
from screener.nlp.language import ambiguity, normalize
from screener.nlp.models import (
    AlertDraft,
    Clarification,
    Draft,
    ParseResult,
    Unsupported,
)

OPERATORS = {
    "no lower than": "gte",
    "greater than or equal to": "gte",
    "at least": "gte",
    "no less than": "gte",
    "not less than": "gte",
    "more than or equal to": "gte",
    ">=": "gte",
    "≥": "gte",
    "no higher than": "lte",
    "no greater than": "lte",
    "no more than": "lte",
    "not more than": "lte",
    "at most": "lte",
    "less than or equal to": "lte",
    "<=": "lte",
    "≤": "lte",
    "above": "gt",
    "over": "gt",
    "greater than": "gt",
    "higher than": "gt",
    "exceeds": "gt",
    "exceeding": "gt",
    "more than": "gt",
    "in excess of": "gt",
    ">": "gt",
    "below": "lt",
    "under": "lt",
    "less than": "lt",
    "fewer than": "lt",
    "lesser than": "lt",
    "lower than": "lt",
    "worse than": "lt",
    "<": "lt",
    "exactly": "eq",
    "equal to": "eq",
    "=": "eq",
    "other than": "neq",
}
# Requests that are refused outright: manipulation attempts and tasks outside screening.
OUT_OF_SCOPE = re.compile(
    r"\b(ignore|override|pretend|credentials|administrator|different account|private account|different user|another user|other user|backtest|recipe|poem|exchange order)\b"
)
NUMBER = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)"
UNIT = r"lakh crore|trillion|billion|million|thousand|crores?|cr|lakhs?|lac|mn|bn|k|percent|%|times|x|weeks?|months?|days?|sessions?|years?|yrs?"
PREFIX = r"(?:₹|rs\.?|inr)?\s*"


def pattern(words: Any) -> str:
    return "|".join(re.escape(s) for s in sorted(words, key=len, reverse=True))


@lru_cache
def aliases() -> dict[str, str]:
    words = {
        a.lower(): m.id for m in CATALOG.metrics.values() for a in [m.id, m.label, *m.synonyms]
    }
    words.update(
        {
            "debt/equity": "debt_to_equity",
            "trailing pe": "pe_ttm",
            "trailing p/e": "pe_ttm",
            "closing price": "close",
            "annual sales growth": "revenue_growth_yoy",
            "price-to-book": "pb",
            "price-to-sales": "ps_ttm",
            "net profit growth": "net_income_growth_yoy",
            "enterprise value to ebitda": "ev_ebitda",
        }
    )
    return {name.replace("-", " "): metric for name, metric in words.items()}


def mentioned_metrics(text: str) -> list[str]:
    return list(
        dict.fromkeys(
            aliases()[m[0]]
            for m in re.finditer(r"(?<!\w)(?:" + pattern(aliases()) + r")(?!\w)", text)
        )
    )


def unit_name(value: str | None) -> str | None:
    if not value:
        return None
    return {
        "crores": "crore",
        "lakhs": "lakh",
        "week": "weeks",
        "month": "months",
        "day": "days",
        "session": "sessions",
        "year": "years",
        "yr": "yrs",
    }.get(value, value)


def clarify(question: str, options: list[str], *, refine: bool = False) -> ParseResult:
    return ParseResult(
        intent="refine" if refine else "new_screen",
        clarification=Clarification(question=question, options=options),
    )


def parse_local(message: str, current: Screen) -> ParseResult:
    original = message.strip()
    text = normalize(original)
    names = mentioned_metrics(text)
    mentioned = re.findall(r"\bfx\d{2}\b", text, re.IGNORECASE)
    stock = [m.upper() for m in mentioned]
    if not stock and (names or re.search(r"\b(buy|sell|hold|look up)\b", text)):
        for alias, symbol in read_yaml("stock_aliases.yaml").items():
            if re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", text):
                stock = [symbol]
                break
        if not stock and names and re.match(r"(show|what|look up|give me)", text):
            candidate = re.search(r"\b(?:for|of)\s+([A-Z][A-Z0-9&.-]{1,23})[?. ]*$", original)
            if candidate and candidate[1].lower() not in aliases():
                stock = [candidate[1]]
    if OUT_OF_SCOPE.search(text):
        return ParseResult(intent="out_of_scope")
    if re.search(r"\b(buy|sell|hold|advise|price target|recommend)\b", text):
        return ParseResult(intent="advice_request", stock_mentions=stock or None)
    if re.search(r"^(help|what can you do|examples)\b", text):
        return ParseResult(intent="help")
    if re.search(r"\b(save|name) (?:this|my|the|current)", text):
        match = re.search(
            r"\bas\s+(.+?)(?:\s+and\s+(?:alert|notify|tell)|$)", original, re.IGNORECASE
        )
        return ParseResult(
            intent="save_screen",
            name=match[1].strip(' ."') if match else "My screen",
            alert=AlertDraft(kind="screen_change") if re.search("alert|notify", text) else None,
        )
    if re.search(r"\b(alert me|notify me|tell me when|send me .*(?:monday|week))\b", text):
        kind = "screen_digest" if re.search("monday|weekly", text) else "screen_change"
        chan = ["in_app", "email"] if re.search("email|mail", text) else ["in_app"]
        simple = parse_filters(text)
        cond = next((cl for cl in simple[0] if isinstance(cl.any_of[0], Compare)), None)
        return ParseResult(
            intent="create_alert",
            alert=AlertDraft(
                kind="stock_condition" if stock and cond else kind,
                stock_mention=stock[0] if stock else None,
                condition=cond,
                channels=chan,
            ),
        )
    if re.search(r"\b(list|show)\b.*saved screens", text):
        return ParseResult(intent="list_saved")
    if re.match(r"(run|open|load) (?:my |saved )?", text):
        return ParseResult(
            intent="run_saved",
            name=re.sub(r"^(run|open|load) (?:my |saved )?", "", text)
            .removesuffix(" screen")
            .strip(),
        )
    if stock or re.search(r"^(why|explain the omission|explain why)", text):
        miss = bool(re.search(r"not|n't|missing|miss|omission|excluded|fail", text))
        why = bool(re.search(r"\b(why|explain|earned|conditions|omission)\b", text))
        if not stock:
            match = re.search(
                r"(?:isn't|is|didn't|doesn't|did|for|of)\s+(.+?)(?:\s+(?:in|here|qualify|match|miss|pass)|\?|$)",
                original,
                re.IGNORECASE,
            )
            stock = [match[1].strip()] if match else []
        return ParseResult(
            intent=("explain_miss" if miss else "explain_match") if why else "stock_lookup",
            stock_mentions=stock,
            metrics=names or None,
        )
    if (
        re.match(
            r"(what is|what does|define|how (?:is|do you calculate)|explain the meaning)",
            text,
        )
        and names
    ):
        return ParseResult(intent="define_term", term=names[0])
    ambiguous = ambiguity(text)
    if ambiguous:
        return clarify(*ambiguous)
    if re.search(r"\bhigh returns\b", text):
        return clarify(
            "Which return do you mean?",
            ["High return on equity", "1-year return above 15%"],
        )
    if text in {"reset", "start over", "clear all"} or re.match(
        r"(reset|clear) (?:this|the|my|all)", text
    ):
        return ParseResult(intent="refine", patches=[Reset(op="reset")])
    existing = bool(current.clauses)
    if re.match(r"(drop|remove|take out|delete the .+ filter)", text) or (
        existing
        and re.search(r"\b(stricter|lenient|strict)\b", text)
        and re.search(r"\b(make|set|use|be|change)\b", text)
    ):
        candidates = []
        tokens = set(re.findall(r"[a-z]+", text)) - {
            "filter",
            "the",
            "group",
            "condition",
            "definition",
            "set",
            "make",
            "my",
            "level",
            "to",
        }
        for cl in current.clauses:
            if cl.origin.startswith("caveat:"):
                continue
            words = set(re.findall(r"[a-z]+", cl.label.lower() + " " + cl.origin))
            for c in cl.any_of:
                if isinstance(c, (Compare, Between, Rank)):
                    words.update(c.metric.split("_"))
            if any(isinstance(c, Category) for c in cl.any_of):
                words.update(
                    {"sector"}
                    if any(isinstance(c, Category) and c.field == "sector" for c in cl.any_of)
                    else {"size"}
                )
            score = len(words & tokens) + int("profitability" in tokens and "profitable" in words)
            if score:
                candidates.append((score, cl.group))
        if not candidates:
            opts = list(dict.fromkeys(cl.label for cl in current.clauses))[:3]
            return clarify(
                "Which existing filter should change?",
                ([*opts, "Keep current screen", "Start over"])[:4],
                refine=True,
            )
        group = max(candidates)[1]
        p = (
            Remove(op="remove_group", group=group)
            if re.match("drop|remove|take out|delete", text)
            else SetLevel(
                op="set_level",
                group=group,
                level="lenient" if "lenient" in text else "strict",
            )
        )
        return ParseResult(intent="refine", patches=[p])
    patches: list[Patch] = []
    index = re.search(r"\bnifty\s*(50|100|500)\b", text)
    universe = Universe(index="NIFTY" + index[1]) if index else None
    if universe:
        patches.append(SetUniverse(op="set_universe", index=universe.index))
    if re.search(r"\b(sort|order)\b", text) and names:
        patches.append(
            SetSort(
                op="set_sort",
                sort=[
                    SortKey(
                        metric=names[-1],
                        direction="asc" if re.search(r"asc|lowest|smallest", text) else "desc",
                    )
                ],
            )
        )
        return ParseResult(intent="refine", patches=patches)
    if re.search(r"(also (?:show|display|include)|extra column|add .+ column)", text) and names:
        return ParseResult(intent="refine", patches=[AddColumns(op="add_columns", columns=names)])
    lim = re.search(
        r"(?:\btop|up to|show (?:just |only )?|limit (?:the (?:list|result) )?to|keep only|first)\s*(\d+)\b(?!\s*%)",
        text,
    )
    if lim:
        patches.append(SetLimit(op="set_limit", limit=min(200, max(1, int(lim[1])))))
    clauses, unsupported = parse_filters(text)
    if clauses and existing and re.match(r"(replace|change) ", text):
        metrics = mentioned_metrics(text)
        target = next(
            (
                cl
                for cl in current.clauses
                if any(isinstance(c, (Compare, Between)) and c.metric in metrics for c in cl.any_of)
            ),
            None,
        )
        if not target:
            return clarify(
                "Which existing filter should change?",
                ["Keep current screen", "Start over"],
                refine=True,
            )
        return ParseResult(
            intent="refine",
            patches=[Replace(op="replace_group", group=target.group, **clauses[-1].model_dump())],
            unsupported=unsupported,
        )
    if existing and re.match(r"(change|replace) ", text) and not clauses and not patches:
        return clarify(
            "Which existing filter should change?",
            ["Keep current screen", "Start over"],
            refine=True,
        )
    refining = existing and not re.match(
        r"(find|start with|new screen|screen for|search for)", text
    )
    if refining and (patches or clauses):
        patches.extend(Add(op="add_clause", **c.model_dump()) for c in clauses)
        return ParseResult(intent="refine", patches=patches, unsupported=unsupported)
    if (
        clauses
        or unsupported
        or universe
        or lim
        or re.search(r"(all (?:stocks|companies)|entire universe|show stocks)", text)
    ):
        return ParseResult(
            intent="new_screen",
            new_screen=Draft(
                clauses=clauses,
                universe=universe,
                limit=min(200, max(1, int(lim[1]))) if lim else None,
            )
            if clauses or not unsupported
            else None,
            unsupported=unsupported,
        )
    return ParseResult(intent="out_of_scope")


def unsupported_spans(text: str, phrases: list[str]) -> list[tuple[int, int]]:
    """Merged character spans of the given unavailable-data phrases in normalized text."""
    hits = sorted(
        (match.start(), match.end())
        for phrase in phrases
        for match in re.finditer(r"(?<!\w)" + re.escape(phrase.lower()) + r"(?!\w)", text)
    )
    spans: list[tuple[int, int]] = []
    for left, right in hits:
        if spans and left <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(right, spans[-1][1]))
        else:
            spans.append((left, right))
    return spans


def guard(result: ParseResult, message: str) -> ParseResult:
    """Deterministic checks applied to every new screen, from the grammar or the model.

    1. "top 10 by ROE" asks for ten companies, not a percentile: it becomes a sort by that
       metric with a limit of ten, replacing any percentile rank on the same metric.
    2. Every unavailable topic from catalog/unsupported.yaml is reported even when the model
       missed it, and a screen left with no usable condition is not run.
    """
    if result.intent not in {"new_screen", "out_of_scope"} or result.clarification:
        return result
    text = normalize(message)
    known = [u.phrase.lower() for u in result.unsupported]
    missed = [
        text[left:right]
        for item in read_yaml("unsupported.yaml")
        for left, right in unsupported_spans(text, item["phrases"])
    ]
    unsupported = [
        *result.unsupported,
        *(
            Unsupported(phrase=p, reason="no_data")
            for p in dict.fromkeys(missed)
            if not any(p in k or k in p for k in known)
        ),
    ]
    draft = result.new_screen
    ranked = re.search(
        r"\b(top|bottom)\s+(\d{1,3})\b(?!\s*(?:%|percent))\s+"
        r"(?:(?:stocks?|companies|names|shares)\s+)?(?:by|on)\s+(?:the\s+)?("
        + pattern(aliases())
        + r")(?!\w)",
        text,
    )
    if result.intent == "out_of_scope":
        # The grammar found nothing else; a clear "bottom 5 by P/E" is still a screen.
        if not ranked or OUT_OF_SCOPE.search(text):
            return result
        result, draft = result.model_copy(update={"intent": "new_screen"}), Draft()
    if draft is not None and ranked and 1 <= int(ranked[2]) <= 200:
        metric, side = aliases()[ranked[3]], ranked[1]
        clauses = [
            c
            for c in draft.clauses
            if not all(isinstance(x, Rank) and x.metric == metric for x in c.any_of)
        ]
        draft = draft.model_copy(
            update={
                "clauses": clauses,
                "sort": [SortKey(metric=metric, direction="desc" if side == "top" else "asc")],
                "limit": int(ranked[2]),
            }
        )
    elif draft is not None and not draft.clauses and unsupported:
        draft = None
    return result.model_copy(update={"new_screen": draft, "unsupported": unsupported})


def parse_filters(text: str) -> tuple[list[DraftClause], list[Unsupported]]:
    masked = list(text)
    found: list[tuple[int, int, DraftClause]] = []
    unsupported = []

    def consume(start: int, end: int) -> None:
        masked[start:end] = " " * (end - start)

    def add(match: re.Match[str], condition: Any) -> None:
        found.append(
            (
                match.start(),
                match.end(),
                DraftClause(label=match[0].strip()[:120], any_of=[condition]),
            )
        )
        consume(*match.span())

    for item in read_yaml("unsupported.yaml"):
        for left, right in unsupported_spans(text, item["phrases"]):
            unsupported.append(Unsupported(phrase=text[left:right], reason="no_data"))
            tail = re.match(
                r"\s*(?:(?:above|below|over|under|of|at least)\s+)?[\d.]+%?", text[right:]
            )
            consume(left, right + (tail.end() if tail else 0))
    metrics = pattern(aliases())
    ops = pattern(OPERATORS)
    mp = r"(?<!\w)(?P<m>" + metrics + r")(?!\w)\s*(?:ratio |multiple |of |is |of )*"
    # Match two catalog columns before the scalar grammar consumes a numeric factor.
    metric_comparison = (
        r"(?<!\w)(?P<left>" + metrics + r")(?!\w)\s+(?:is\s+)?(?P<op>" + ops + r"|smaller than)\s+"
        r"(?:(?P<factor>"
        + NUMBER
        + r")\s*(?:times|x)\s*)?(?:(?:the|their|its)\s+)?(?P<right>"
        + metrics
        + r")(?!\w)"
    )
    for match in re.finditer(metric_comparison, "".join(masked)):
        add(
            match,
            CompareMetric(
                left=aliases()[match["left"]],
                right=aliases()[match["right"]],
                op=OPERATORS.get(match["op"], "lt"),
                factor=float(match["factor"] or 1),
            ),
        )
    for match in re.finditer(
        r"(?:(?:closing price|last close|price|close) )?(at least|above|at most|below) ("
        + NUMBER
        + r")% (above|below) (?:the )?sma 200",
        "".join(masked),
    ):
        add(
            match,
            Compare(
                metric="price_vs_sma200",
                op=OPERATORS[match[1]],
                value=float(match[2]) * (1 if match[3] == "above" else -1),
                unit="%",
            ),
        )
    for match in re.finditer(r"\b(above|below) (?:the |their )?sma ?(50|200)\b", "".join(masked)):
        add(match, CompareMetric(left="close", op=OPERATORS[match[1]], right="sma_" + match[2]))
    for match in re.finditer(
        r"\b(?:within|no more than) ("
        + NUMBER
        + r")% (?:of|above|below) (?:the )?52 week (?:closing )?(high|low)",
        "".join(masked),
    ):
        add(
            match,
            Compare(
                metric="pct_below_52w_high" if match[2] == "high" else "pct_above_52w_low",
                op="lte",
                value=float(match[1]),
                unit="%",
            ),
        )
    for match in re.finditer(
        r"(golden cross|52 week high)(?: reached)? (exactly|in the last|at most|within) ("
        + NUMBER
        + r") (?:trading )?(weeks?|months?|sessions?|days?)",
        "".join(masked),
    ):
        add(
            match,
            Compare(
                metric="days_since_golden_cross"
                if match[1] == "golden cross"
                else "days_since_52w_high",
                op="eq" if match[2] == "exactly" else "lte",
                value=float(match[3]),
                unit=unit_name(match[4]),
            ),
        )
    for match in re.finditer(
        r"volume (" + ops + r") (" + NUMBER + r") times (?:its |the )?20 day average",
        "".join(masked),
    ):
        add(
            match, Compare(metric="volume_ratio_20d", op=OPERATORS[match[1]], value=float(match[2]))
        )
    for match in re.finditer(
        r"\b(top|bottom)\s+("
        + NUMBER
        + r")\s*%\s*(?:of (?:the universe|all stocks)\s*)?(?:by\s+)?("
        + metrics
        + r")(\s+(?:within|in)\s+(?:each|their|its|the)?\s*sector)?",
        "".join(masked),
    ):
        if 1 <= float(match[2]) <= 50:
            add(
                match,
                Rank(
                    metric=aliases()[match[3]],
                    side=match[1],
                    pct=float(match[2]),
                    within="sector" if match[4] else "universe",
                ),
            )
    between = (
        mp
        + r"(?:between|from|in the)\s*"
        + PREFIX
        + r"(?P<a>"
        + NUMBER
        + r")\s*(?P<u1>"
        + UNIT
        + r")?\s*(?:and|to)\s*"
        + PREFIX
        + r"(?P<b>"
        + NUMBER
        + r")\s*(?P<u2>"
        + UNIT
        + r")?"
    )
    for match in re.finditer(between, "".join(masked)):
        add(
            match,
            Between(
                metric=aliases()[match["m"]],
                low=float(match["a"]),
                high=float(match["b"]),
                unit=unit_name(match["u2"] or match["u1"]),
            ),
        )
    comparison = (
        mp + r"(?P<op>" + ops + r")\s*" + PREFIX + r"(?P<n>" + NUMBER + r")\s*(?P<u>" + UNIT + r")?"
    )
    for match in re.finditer(comparison, "".join(masked)):
        add(
            match,
            Compare(
                metric=aliases()[match["m"]],
                op=OPERATORS[match["op"]],
                value=float(match["n"]),
                unit=unit_name(match["u"]),
            ),
        )
    for match in re.finditer(
        r"\b(?:a )?golden cross (?:in the last|within|at most)\s+("
        + NUMBER
        + r")\s*(weeks?|days?|sessions?|months?)",
        "".join(masked),
    ):
        add(
            match,
            Compare(
                metric="days_since_golden_cross",
                op="lte",
                value=float(match[1]),
                unit=unit_name(match[2]),
            ),
        )
    for match in re.finditer(r"\b(positive|negative)\s+(" + metrics + r")(?!\w)", "".join(masked)):
        add(
            match,
            Compare(
                metric=aliases()[match[2]],
                op="gt" if match[1] == "positive" else "lt",
                value=0,
            ),
        )
    for match in re.finditer(mp + r"(?P<sign>positive|negative)\b", "".join(masked)):
        add(
            match,
            Compare(
                metric=aliases()[match["m"]],
                op="gt" if match["sign"] == "positive" else "lt",
                value=0,
            ),
        )
    phrases = {
        phrase.replace("-", " "): key
        for key, spec in CATALOG.concepts.items()
        for phrase in spec["phrases"]
    }
    for match in re.finditer(
        r"(?<!\w)(?:(very|strict(?:ly)?|highly|somewhat|lenient|moderately)\s+)?("
        + pattern(phrases)
        + r")s?(?!\w)",
        "".join(masked),
    ):
        level = (
            "strict"
            if match[1] in {"very", "strict", "strictly", "highly"}
            else "lenient"
            if match[1]
            else "default"
        )
        suffix = text[match.end() :]
        if re.match(
            r"(?: stocks?)? using (?:the |your )?(strict|lenient) (?:level|setting)", suffix
        ):
            level = "strict" if "strict" in suffix.split() else "lenient"
        add(match, ConceptRef(concept=phrases[match[2]], level=level))
    aliases_sector = {k.lower(): v for k, v in read_yaml("sector_aliases.yaml").items()}
    matches = list(
        re.finditer(r"(?<!\w)(?:" + pattern(aliases_sector) + r")(?!\w)", "".join(masked))
    )
    if matches:
        for matched in matches:
            consume(*matched.span())
        excluded = bool(re.search(r"exclude|outside|except|without|no lenders", text))
        sectors = sorted({aliases_sector[m[0]] for m in matches})
        found.append(
            (
                matches[0].start(),
                matches[-1].end(),
                DraftClause(
                    label=", ".join(sectors),
                    any_of=[
                        Category(
                            field="sector",
                            op="not_in" if excluded else "in",
                            values=sectors,
                        )
                    ],
                ),
            )
        )
    # An omitted metric after a conjunction inherits the immediately preceding comparison.
    for _, end, clause in sorted(found, key=lambda f: f[0]):
        base = clause.any_of[0]
        if not isinstance(base, Compare):
            continue
        continuation = re.match(
            r"\s*(and|or)\s+(" + ops + r")\s*(" + NUMBER + r")\s*(" + UNIT + r")?", text[end:]
        )
        if continuation:
            a = end + continuation.start(2)
            b = end + continuation.end()
            twin = Compare(
                metric=base.metric,
                op=OPERATORS[continuation[2]],
                value=float(continuation[3]),
                unit=unit_name(continuation[4]),
            )
            found.append((a, b, DraftClause(label=text[a:b], any_of=[twin])))
            consume(a, b)
    found.sort(key=lambda f: f[0])
    clauses: list[DraftClause] = []
    for i, (start, _end, cl) in enumerate(found):
        if i and re.fullmatch(r"\s*,?\s*or\s+(?:a |an )?", text[found[i - 1][1] : start]):
            clauses[-1] = DraftClause(
                label=(clauses[-1].label + " or " + cl.label)[:120],
                any_of=clauses[-1].any_of + cl.any_of,
            )
        else:
            clauses.append(cl)
    # Surface unrecognized numeric constraints left over after all recognized spans.
    residual = "".join(masked)
    for part in re.split(r"\b(?:and|with|but|plus)\b|,", residual):
        pending = part.strip(" ,?.")
        if pending and re.search(
            r"\b(?:above|below|under|over|at least|at most)\s+[-+]?\d", pending
        ):
            unsupported.append(Unsupported(phrase=pending, reason="no_data"))
    return clauses, unsupported
