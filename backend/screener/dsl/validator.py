import json
import math
from dataclasses import dataclass, field
from typing import Any

from pydantic import TypeAdapter
from rapidfuzz import process

from screener.catalog import CATALOG
from screener.dsl.models import (
    Between,
    Category,
    Clause,
    Compare,
    CompareMetric,
    ConceptRef,
    Condition,
    Rank,
    Screen,
)

UNITS: dict[str, dict[str, float]] = {
    "inr": {
        "₹": 1,
        "rs": 1,
        "inr": 1,
        "thousand": 1e3,
        "k": 1e3,
        "lakh": 1e5,
        "lac": 1e5,
        "million": 1e6,
        "mn": 1e6,
        "crore": 1e7,
        "cr": 1e7,
        "billion": 1e9,
        "bn": 1e9,
        "lakh crore": 1e12,
        "trillion": 1e12,
    },
    "pct": {"%": 1, "percent": 1, "pct": 1},
    "ratio": {"x": 1, "times": 1},
    "sessions": {"sessions": 1, "days": 1, "weeks": 5, "months": 21},
    "years": {"years": 1, "yrs": 1},
    "count": {"count": 1, "years": 1},
    "inr_per_share": {"inr": 1, "₹": 1, "rs": 1},
    "index": {"points": 1},
}


class Invalid(ValueError):
    def __init__(self, code: str, message: str, path: str = "screen") -> None:
        self.code, self.path, self.message = code, path, message
        super().__init__(message)


@dataclass
class Validated:
    screen: Screen
    warnings: list[dict[str, str]] = field(default_factory=list)


def signature(c: Condition) -> str:
    obj = c.model_dump(exclude_none=True)
    if isinstance(c, Category):
        obj["values"] = sorted(set(c.values))
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def canonical(screen: Screen) -> str:
    obj = {
        "universe": screen.universe.model_dump(),
        "clauses": sorted(sorted(signature(c) for c in cl.any_of) for cl in screen.clauses),
        "limit": screen.limit,
        "columns": sorted(screen.columns),
        "sort": [s.model_dump() for s in screen.sort],
    }
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def metric_info(name: str, path: str) -> Any:
    if name not in CATALOG.metrics:
        raise Invalid("UNKNOWN_METRIC", "Unknown metric '" + name + "'.", path)
    return CATALOG.metrics[name]


def expand(cl: Clause) -> list[Clause]:
    refs = [c for c in cl.any_of if isinstance(c, ConceptRef)]
    if not refs:
        return [cl]
    if len(cl.any_of) != 1:
        raise Invalid("CONCEPT_IN_OR", "A concept must occupy its own filter group.", cl.id)
    ref = refs[0]
    spec = CATALOG.concepts.get(ref.concept)
    if not spec:
        raise Invalid("UNKNOWN_CONCEPT", "Unknown concept '" + ref.concept + "'.", cl.id)
    result = []
    for i, draft in enumerate(spec["levels"][ref.level], 1):
        result.append(
            Clause(
                id=f"{cl.group}.{i}",
                group=cl.group,
                label=cl.label,
                origin=f"concept:{ref.concept}@{ref.level}",
                any_of=[TypeAdapter(Condition).validate_python(draft)],
            )
        )
    if spec["exclude_lenders"]:
        result.append(
            Clause(
                id=f"{cl.group}.{len(result) + 1}",
                group=cl.group,
                label="Lenders excluded",
                origin="caveat:" + ref.concept,
                any_of=[Category(field="sector", op="not_in", values=["Financial Services"])],
            )
        )
    return result


def validate(screen: Screen, categories: dict[str, set[str]]) -> Validated:
    warnings = []

    def warn(code: str, message: str) -> None:
        item = {"code": code, "message": message}
        if item not in warnings:
            warnings.append(item)

    for key in [s.metric for s in screen.sort] + screen.columns:
        metric_info(key, "columns/sort")
    clauses = [c for original in screen.clauses for c in expand(original)]
    if len(clauses) > 12:
        raise Invalid("TOO_MANY_CLAUSES", "Use at most 12 expanded clauses.")
    if sum(len(c.any_of) for c in clauses) > 24:
        raise Invalid("TOO_MANY_CONDITIONS", "Use at most 24 conditions.")
    if len({c.id for c in clauses}) != len(clauses):
        raise Invalid("DUPLICATE_ID", "Each clause needs a unique id.")
    bounds: dict[str, list[tuple[str, float]]] = {}
    result = []
    seen_groups: set[tuple[str, ...]] = set()
    for cl in clauses:
        conditions: dict[str, Condition] = {}
        for idx, c in enumerate(cl.any_of):
            path = f"clauses.{cl.id}.any_of.{idx}"
            if isinstance(c, Category):
                allowed = categories[c.field]
                unknown = set(c.values) - allowed
                if unknown:
                    name = min(unknown)
                    choices = [s for s, _, _ in process.extract(name, sorted(allowed), limit=3)]
                    raise Invalid(
                        "UNKNOWN_VALUE",
                        "Unknown " + c.field + " '" + name + "'. Available: " + ", ".join(choices),
                        path,
                    )
                c = c.model_copy(update={"values": sorted(set(c.values))})
                if c.field == "market_cap_bucket":
                    warn(
                        "APPROXIMATE_BUCKET",
                        "Size uses AMFI classifications when available and universe market-cap rank otherwise.",
                    )
            elif isinstance(c, CompareMetric):
                a, b = metric_info(c.left, path), metric_info(c.right, path)
                if a.unit != b.unit:
                    raise Invalid(
                        "UNIT_INCOMPATIBLE",
                        "Compared metrics must have compatible units.",
                        path,
                    )
                if c.op in {"eq", "neq"} and a.unit not in {
                    "count",
                    "years",
                    "sessions",
                }:
                    raise Invalid("OP_NOT_ALLOWED", "Use a range for continuous values.", path)
            elif isinstance(c, (Compare, Between, Rank)):
                info = metric_info(c.metric, path)
                if isinstance(c, (Compare, Between)):
                    if (
                        isinstance(c, Compare)
                        and c.op in {"eq", "neq"}
                        and info.unit not in {"count", "years", "sessions"}
                    ):
                        raise Invalid("OP_NOT_ALLOWED", "Use a range for continuous values.", path)
                    unit = (c.unit or "").strip().lower()
                    factor = UNITS.get(info.unit, {}).get(
                        unit, 1 if not unit or unit == info.unit else None
                    )
                    if factor is None:
                        raise Invalid(
                            "UNIT_INCOMPATIBLE",
                            f"{unit} is incompatible with {info.label}.",
                            path,
                        )
                    values = (
                        [c.value * factor]
                        if isinstance(c, Compare)
                        else [c.low * factor, c.high * factor]
                    )
                    lo, hi = info.valid_range
                    if any(
                        not math.isfinite(v)
                        or (lo is not None and v < lo)
                        or (hi is not None and v > hi)
                        for v in values
                    ):
                        raise Invalid(
                            "VALUE_OUT_OF_RANGE",
                            f"Value outside the range for {info.label}.",
                            path,
                        )
                    if info.unit == "pct" and not unit and any(0 < v < 1 for v in values):
                        warn(
                            "PCT_SCALE_SUSPECT",
                            "Fractional percentages are interpreted as percentage points.",
                        )
                    if unit in {"days", "weeks", "months"}:
                        warn("TRADING_SESSIONS", "Time filters use trading sessions.")
                    if isinstance(c, Compare):
                        c = c.model_copy(update={"value": values[0], "unit": None})
                    else:
                        if values[0] > values[1]:
                            warn(
                                "BETWEEN_INVERTED",
                                "The lower and upper bounds were swapped.",
                            )
                        c = c.model_copy(
                            update={
                                "low": min(values),
                                "high": max(values),
                                "unit": None,
                            }
                        )
            ident = signature(c)
            if ident in conditions:
                warn("DUPLICATE", "Duplicate conditions were merged.")
            conditions[ident] = c
        clause_key = tuple(sorted(conditions))
        # Preserve identical clauses that belong to distinct concept groups and can be edited independently.
        if cl.origin == "user" and clause_key in seen_groups:
            warn("DUPLICATE", "Duplicate filters were merged.")
            continue
        seen_groups.add(clause_key)
        norm = cl.model_copy(update={"any_of": list(conditions.values())})
        result.append(norm)
        if len(norm.any_of) == 1:
            single = norm.any_of[0]
            if isinstance(single, Compare):
                bounds.setdefault(single.metric, []).append((single.op, single.value))
            if isinstance(single, Between):
                bounds.setdefault(single.metric, []).extend(
                    [("gte", single.low), ("lte", single.high)]
                )
    for metric, ops in bounds.items():
        lower = max(
            ((v, op == "gt") for op, v in ops if op in {"gt", "gte", "eq"}),
            default=(-float("inf"), False),
        )
        upper = min(
            ((v, op != "lt") for op, v in ops if op in {"lt", "lte", "eq"}),
            default=(float("inf"), True),
        )
        if lower[0] > upper[0] or (
            lower[0] == upper[0] and (lower[1] or not upper[1] or ("neq", lower[0]) in ops)
        ):
            raise Invalid(
                "CONTRADICTION",
                "The bounds for " + CATALOG.metrics[metric].label + " cannot both hold.",
            )
    if any(
        cl.origin == "user"
        and any(
            isinstance(c, (Compare, Between)) and c.metric == "debt_to_equity" for c in cl.any_of
        )
        for cl in result
    ):
        if not any(
            any(
                isinstance(c, Category)
                and c.field == "sector"
                and (
                    (c.op == "not_in" and "Financial Services" in c.values)
                    or (c.op == "in" and "Financial Services" not in c.values)
                )
                for c in cl.any_of
            )
            and len(cl.any_of) == 1
            for cl in result
        ):
            warn("LENDER_CAVEAT", "Debt / equity has a different meaning for lenders.")
    return Validated(screen.model_copy(update={"clauses": result}), warnings)
