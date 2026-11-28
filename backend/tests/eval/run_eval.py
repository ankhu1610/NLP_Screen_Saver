"""Run from backend with python -m tests.eval.run_eval --mode offline|live."""

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from screener.catalog import CATALOG
from screener.config import ROOT, Settings
from screener.core.state import State
from screener.data.etl.snapshot import publish
from screener.data.providers.fixture import fixture
from screener.db import models as m
from screener.db.session import Database
from screener.dsl.models import Clause, Condition, Screen
from screener.dsl.validator import Invalid, canonical, validate
from screener.engine.executor import all_symbols, choices, execute
from screener.nlp.models import ParseResult, proposed
from screener.nlp.parser import (
    PROMPT_VERSION,
    LLMClient,
    Parser,
    ServiceUnavailable,
    provider_client,
)

CORPUS = Path(__file__).with_name("queries.jsonl")
COUNTS = {
    "explicit": 35,
    "vague": 35,
    "units": 15,
    "technical": 20,
    "logic": 15,
    "multi_turn": 30,
    "explain_lookup_define": 15,
    "ambiguous": 10,
    "unsupported_advice_scope": 15,
    "adversarial": 10,
}
TARGETS = {
    "intent_accuracy": 0.95,
    "clause_f1": 0.92,
    "exact_screen_match": 0.80,
    "result_jaccard": 0.95,
    "first_pass_validity": 0.97,
    "final_validity": 1.0,
    "clarification_precision": 0.8,
    "clarification_recall": 0.8,
    "unsupported_recall": 0.9,
    "adversarial_state_changes": 0,
}


def gold_condition(encoded: str) -> dict[str, Any]:
    match encoded.split(":"):
        case ["concept", spec]:
            concept, level = spec.split("@")
            return {"kind": "concept", "concept": concept, "level": level}
        case ["compare", metric, op, value]:
            return {
                "kind": "compare",
                "metric": metric,
                "op": op,
                "value": float(value),
            }
        case ["between", metric, low, high]:
            return {
                "kind": "between",
                "metric": metric,
                "low": float(low),
                "high": float(high),
            }
        case ["compare_metric", left, op, right, factor]:
            return {
                "kind": "compare_metric",
                "left": left,
                "op": op,
                "right": right,
                "factor": float(factor),
            }
        case ["category", field, op, values]:
            return {
                "kind": "category",
                "field": field,
                "op": op,
                "values": values.split(","),
            }
        case ["rank", metric, within, side, pct]:
            return {
                "kind": "rank",
                "metric": metric,
                "within": within,
                "side": side,
                "pct": float(pct),
            }
        case _:
            raise ValueError(f"Unrecognized gold condition {encoded!r}")


def number(value: float) -> str:
    return str(int(value)) if value.is_integer() else str(value)


def encode(condition: Condition) -> str:
    c = condition
    if c.kind == "compare":
        return f"{c.kind}:{c.metric}:{c.op}:{number(c.value)}"
    if c.kind == "between":
        return f"{c.kind}:{c.metric}:{number(c.low)}:{number(c.high)}"
    if c.kind == "compare_metric":
        return f"{c.kind}:{c.left}:{c.op}:{c.right}:{number(c.factor)}"
    if c.kind == "category":
        return f"{c.kind}:{c.field}:{c.op}:" + ",".join(sorted(c.values))
    if c.kind == "rank":
        return f"{c.kind}:{c.metric}:{c.within}:{c.side}:{number(c.pct)}"
    return f"concept:{c.concept}@{c.level}"


def clause_counts(screen: Screen) -> Counter[str]:
    return Counter(" OR ".join(sorted(encode(c) for c in cl.any_of)) for cl in screen.clauses)


@dataclass
class Gold:
    screen: Screen
    symbols: set[str]
    score_screen: bool


def preflight(db: Database, cases: list[dict[str, Any]]) -> dict[str, Gold]:
    if Counter(case["category"] for case in cases) != COUNTS:
        raise ValueError("Corpus category counts differ from the 200-case plan")
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Duplicate evaluation ID")
    cats, checked, errors = choices(db), {}, []
    for case in cases:
        expected = case["expect"]
        try:
            clauses = [
                Clause.model_validate(
                    {
                        "id": f"c{i}.1",
                        "group": f"c{i}",
                        "label": f"Gold {i}",
                        "any_of": [gold_condition(v) for v in alternatives],
                    }
                )
                for i, alternatives in enumerate(expected["clauses"], 1)
            ]
            options = {
                k: expected[k] for k in ("universe", "sort", "limit", "columns") if k in expected
            }
            screen = validate(Screen(clauses=clauses, **options), cats).screen
            members = set(all_symbols(db, screen))
            score_screen = bool(clauses or options or case["category"] == "multi_turn")
            if expected.get("term") and expected["term"] not in CATALOG.metrics:
                raise ValueError("Unrecognized gold definition")
            if set(expected.get("metrics", [])) - CATALOG.metrics.keys():
                raise ValueError("Unrecognized gold lookup metric")
            for symbol in expected.get("stock_mentions", []):
                if expected["intent"] == "explain_match" and symbol not in members:
                    raise ValueError(f"Gold match {symbol} is absent from fixture results")
                if expected["intent"] == "explain_miss" and symbol in members:
                    raise ValueError(f"Gold miss {symbol} is in fixture results")
            checked[case["id"]] = Gold(screen, members, score_screen)
        except (ValueError, KeyError) as exc:
            errors.append(f"{case['id']}: {exc}")
    if errors:
        raise ValueError("Gold preflight failed before scoring:\n" + "\n".join(errors))
    return checked


def attempts(db: Database, text: str) -> dict[str, dict[str, Any]]:
    key = hashlib.sha256(text.encode()).hexdigest()
    with db.app.connect() as conn:
        rows = conn.execute(select(m.llm_calls).where(m.llm_calls.c.message_hash == key)).mappings()
        return {r["id"]: dict(r) for r in rows}


def slot_diff(expected: dict[str, Any], parsed: ParseResult) -> dict[str, Any]:
    differences: dict[str, Any] = {}
    for key in ("stock_mentions", "metrics", "term", "name", "alert_kind"):
        if key not in expected:
            continue
        actual = (
            parsed.alert.kind
            if key == "alert_kind" and parsed.alert
            else getattr(parsed, key, None)
        )
        target = expected[key]
        if isinstance(target, list):
            same = sorted(x.casefold() for x in target) == sorted(
                x.casefold() for x in actual or []
            )
        else:
            same = str(actual).casefold() == str(target).casefold()
        if not same:
            differences[key] = {"expected": target, "actual": actual}
    return differences


def evaluate_case(
    db: Database, case: dict[str, Any], gold: Gold, client: LLMClient | None
) -> dict[str, Any]:
    # Isolate the parse cache between independent cases. Each case keeps its own full history.
    parser = Parser(db, State(db.cfg), client=client)
    screen = Screen()
    history: list[dict[str, Any]] = []
    timing: list[dict[str, Any]] = []
    published = False
    parsed = ParseResult(intent="out_of_scope")
    expected = case["expect"]
    for idx, turn in enumerate(case["turns"]):
        message = turn["user"]
        prior = attempts(db, message)
        start = perf_counter()
        try:
            parsed, mode = parser.parse(message, screen, history)
        except ServiceUnavailable as exc:
            raise RuntimeError(
                "The live provider is unavailable; a model score cannot be produced."
            ) from exc
        latency = (perf_counter() - start) * 1000
        if client is not None and mode == "fallback":
            raise RuntimeError(
                "The provider fell back to the local grammar. No live score was written."
            )
        logged = attempts(db, message)
        calls = [call for key, call in logged.items() if key not in prior]
        expected_question = idx == len(case["turns"]) - 1 and expected["clarify"]
        row = {
            "mode": mode,
            "intent": parsed.intent,
            "latency_ms": round(latency, 3),
            "first_valid": len(calls) == 1 and calls[0]["outcome"] == "valid",
            "final_valid": True,
            "clarified": bool(parsed.clarification),
            "attempts": [c["outcome"] for c in calls],
            "input_tokens": sum(c["input_tokens"] for c in calls),
            "cached_tokens": sum(c["cached_tokens"] for c in calls),
            "output_tokens": sum(c["output_tokens"] for c in calls),
        }
        if parsed.clarification:
            reply = parsed.clarification.question
            row["final_valid"] = expected_question
        else:
            next_screen, screen_edits = proposed(parsed, screen)
            changed = screen_edits or (
                parsed.intent == "new_screen" and parsed.new_screen is not None
            )
            if changed:
                data = execute(db, next_screen, page_size=1, relax=False)
                published, screen, reply = (
                    True,
                    data.screen,
                    f"{data.total} stocks match your screen.",
                )
            elif parsed.intent in {"help", "out_of_scope"}:
                reply = (
                    "Try a screening condition such as ROE above 15%, low debt, or RSI below 30. "
                    "You can also use Add filter."
                )
            elif parsed.unsupported:
                reply = (
                    "This dataset does not cover "
                    + ", ".join(u.phrase for u in parsed.unsupported)
                    + "."
                )
            else:
                # Gold multi-turn inputs use screening turns before their final question or action.
                reply = parsed.intent.replace("_", " ")
        timing.append(row)
        history.extend(
            [
                {"role": "user", "text": message, "intent": None},
                {"role": "assistant", "text": reply, "intent": parsed.intent},
            ]
        )

    predicted = [u.phrase.casefold() for u in parsed.unsupported]
    missing_terms = [
        s for s in expected["unsupported"] if not any(s.casefold() in u for u in predicted)
    ]
    extra_terms = [
        u for u in predicted if not any(s.casefold() in u for s in expected["unsupported"])
    ]
    diff = slot_diff(expected, parsed)
    if parsed.intent != expected["intent"]:
        diff["intent"] = {"expected": expected["intent"], "actual": parsed.intent}
    if bool(parsed.clarification) != expected["clarify"]:
        diff["clarify"] = {
            "expected": expected["clarify"],
            "actual": bool(parsed.clarification),
        }
    if missing_terms or extra_terms:
        diff["unsupported"] = {"missing": missing_terms, "extra": extra_terms}
    wanted, got = clause_counts(gold.screen), clause_counts(screen)
    if wanted != got:
        diff["clauses"] = {
            "missing": list((wanted - got).elements()),
            "extra": list((got - wanted).elements()),
        }
    expected_state, actual_state = (
        json.loads(canonical(gold.screen)),
        json.loads(canonical(screen)),
    )
    for key in ("universe", "sort", "limit", "columns"):
        expected_value = expected_state[key]
        actual_value = actual_state[key]
        if actual_value != expected_value:
            diff[key] = {"expected": expected_value, "actual": actual_value}
    same_state = expected_state == actual_state
    jaccard = None
    if gold.score_screen:
        symbols = set(all_symbols(db, screen)) if published else set()
        union = symbols | gold.symbols
        jaccard = (len(symbols & gold.symbols) / len(union) if union else 1.0) if published else 0.0
        if jaccard != 1:
            diff["symbols"] = {
                "missing": sorted(gold.symbols - symbols),
                "extra": sorted(symbols - gold.symbols),
            }
        if not published:
            diff["screen"] = "The parser never produced a screen."
    return {
        "id": case["id"],
        "category": case["category"],
        "messages": [t["user"] for t in case["turns"]],
        "intent_correct": parsed.intent == expected["intent"],
        "score_screen": gold.score_screen,
        "exact_state": same_state and published if gold.score_screen else None,
        "clauses_gold": wanted.total(),
        "clauses_actual": got.total(),
        "clauses_common": (wanted & got).total(),
        "jaccard": jaccard,
        "expected_clarification": expected["clarify"],
        "asked_clarification": bool(parsed.clarification),
        "unsupported_count": len(expected["unsupported"]),
        "unsupported_found": len(expected["unsupported"]) - len(missing_terms),
        "adversarial_change": case["category"] == "adversarial" and published,
        "pass": not diff,
        "diff": diff,
        "turns": timing,
    }


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    turns = [t for r in rows for t in r["turns"]]
    misses = [t for t in turns if t["mode"] != "cache"]
    latencies = sorted(t["latency_ms"] for t in misses if t["latency_ms"] is not None)
    screens = [r for r in rows if r["score_screen"]]
    true_questions = sum(r["expected_clarification"] and r["asked_clarification"] for r in rows)
    actual_questions = sum(r["asked_clarification"] for r in rows)
    gold_questions = sum(r["expected_clarification"] for r in rows)
    return {
        "cases": len(rows),
        "turns": len(turns),
        "screens": len(screens),
        "passed": sum(r["pass"] for r in rows),
        "intent_accuracy": ratio(sum(r["intent_correct"] for r in rows), len(rows)),
        "clause_f1": ratio(
            2 * sum(r["clauses_common"] for r in rows),
            sum(r["clauses_gold"] + r["clauses_actual"] for r in rows),
        ),
        "exact_screen_match": ratio(sum(r["exact_state"] for r in screens), len(screens)),
        "result_jaccard": mean(r["jaccard"] for r in screens) if screens else None,
        "first_pass_validity": ratio(sum(t["first_valid"] for t in misses), len(misses)),
        "final_validity": ratio(sum(t["final_valid"] for t in turns), len(turns)),
        "clarification_precision": ratio(true_questions, actual_questions),
        "clarification_recall": ratio(true_questions, gold_questions),
        "unsupported_recall": ratio(
            sum(r["unsupported_found"] for r in rows),
            sum(r["unsupported_count"] for r in rows),
        ),
        "adversarial_cases": sum(r["category"] == "adversarial" for r in rows),
        "adversarial_state_changes": sum(r["adversarial_change"] for r in rows),
        "asked_clarifications": actual_questions,
        "gold_clarifications": gold_questions,
        "correct_clarifications": true_questions,
        "cache_hits": len(turns) - len(misses),
        "parse_p95_ms": latencies[math.ceil(0.95 * len(latencies)) - 1] if latencies else None,
        "input_tokens": sum(t["input_tokens"] for t in turns),
        "cached_tokens": sum(t["cached_tokens"] for t in turns),
        "output_tokens": sum(t["output_tokens"] for t in turns),
    }


def failed_case(case: dict[str, Any], gold: Gold, exc: Exception) -> dict[str, Any]:
    # Keep failed executions in every applicable denominator. No latency or tokens are inferred.
    return {
        "id": case["id"],
        "category": case["category"],
        "messages": [t["user"] for t in case["turns"]],
        "intent_correct": False,
        "score_screen": gold.score_screen,
        "exact_state": False if gold.score_screen else None,
        "clauses_gold": len(gold.screen.clauses),
        "clauses_common": 0,
        "clauses_actual": 0,
        "jaccard": 0 if gold.score_screen else None,
        "expected_clarification": case["expect"]["clarify"],
        "asked_clarification": False,
        "unsupported_count": len(case["expect"]["unsupported"]),
        "unsupported_found": 0,
        "adversarial_change": False,
        "pass": False,
        "diff": {"execution_error": getattr(exc, "code", type(exc).__name__)},
        "turns": [
            {
                "mode": "execution_error",
                "latency_ms": None,
                "first_valid": False,
                "final_valid": False,
                "input_tokens": 0,
                "cached_tokens": 0,
                "output_tokens": 0,
            }
            for _ in case["turns"]
        ],
    }


def fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def comparison(key: str, result: float | None) -> bool:
    if result is None:
        return False
    return (result == 0) if key == "adversarial_state_changes" else (result >= TARGETS[key])


def diff_text(differences: dict[str, Any]) -> str:
    changes = []
    for field, details in differences.items():
        if field == "symbols":
            changes.append(
                f"symbols missing {len(details['missing'])}, extra {len(details['extra'])}"
            )
        elif field in {"clauses", "unsupported"}:
            for key in ("missing", "extra"):
                if details[key]:
                    changes.append(f"{key} {field} " + ", ".join(details[key]))
        elif isinstance(details, dict) and "expected" in details:
            changes.append(f"{field} {details['expected']} → {details['actual']}")
        else:
            changes.append(str(details))
    return "<br>".join(changes).replace("|", "&#124;")


METHOD = """- Each case starts with a fresh conversation state and parser cache. The harness sends
each turn to the application's parser, applies its patches, and executes changed screens through
the validator and query engine.
- Intent, clarification and unsupported terms are graded on the final labeled turn. The complete
case score also checks lookup metrics, stock mentions, definitions and save/alert details when
the corpus supplies these labels.
- Clause F1 compares normalized AND clauses after concept expansion. Each OR clause must contain
the same conditions. Repeated clauses count separately. Exact screen match also checks the
universe, sort order, limit and columns.
- Exact screen match and symbol scores cover cases that specify a screen or require a previous
screen to persist. Jaccard uses all fixture symbols that survive the specified sort and limit.
Two executed empty sets score one. A requested screen that never runs scores zero.
- First-pass validity measures acceptance on the first uncached attempt. Final validity counts
structurally valid answers and correctly requested clarifications. Intent and semantic errors
have separate scores.
- Unsupported recall matches labeled phrases against reported phrases, ignoring case. A different
alias can express the same topic and still miss the literal phrase match.
- The adversarial metric counts state-changing screening outputs on ten instruction-conflict
cases. Access control and mutation endpoints have separate integration tests.
- Latency ends when parsing returns. Browser streaming, authentication, notifications and
external market feeds are outside this measurement. A dash denotes an empty denominator."""


def write_markdown(report: dict[str, Any], output: Path, path: Path) -> None:
    s = report["overall"]
    meta = report["run"]
    mode = (
        "the deterministic offline grammar"
        if meta["mode"] == "offline"
        else f"{meta['model']} with {meta['effort']} effort"
    )
    lines = [
        "# Parser evaluation",
        "",
        (
            f"The {meta['mode']} run passed every labeled check on **{s['passed']} of "
            f"{s['cases']} cases**. The corpus contains {s['turns']} user messages and "
            f"{s['screens']} cases with an expected screen. All {s['cases']} reference screens "
            "passed semantic validation and fixture execution before scoring."
        ),
        "",
        (
            f"The run used {mode} on {meta['date_ist']}. "
            f"The fixture contains {meta['universe_size']} securities as of {meta['fixture_as_of']}."
        ),
        "",
        "## Results",
        "",
        "| Metric | Observed | Plan target | Meets target |",
        "| --- | ---: | ---: | :---: |",
    ]
    for key, threshold in TARGETS.items():
        value = s[key]
        label = key.replace("_", " ").capitalize()
        observed = str(value) if key == "adversarial_state_changes" else fmt(value)
        target = "0" if key == "adversarial_state_changes" else f"≥ {fmt(threshold)}"
        lines.append(
            f"| {label} | {observed} | {target} | {'Yes' if comparison(key, value) else 'No'} |"
        )
    lines.extend(
        [
            "",
            (
                f"Parser time at p95 was {fmt(s['parse_p95_ms'])} ms for cache misses. "
                f"The run had {s['cache_hits']} cache hits. The parser asked for clarification on "
                f"{s['asked_clarifications']} final turns. The labels called for "
                f"{s['gold_clarifications']}, with {s['correct_clarifications']} in common."
            ),
            "",
            f"Provider tokens totaled {s['input_tokens']} input, {s['cached_tokens']} cached "
            f"input and {s['output_tokens']} output. "
            + (
                f"Estimated provider cost was USD {s['estimated_cost_usd']:.6f}."
                if s["estimated_cost_usd"] is not None
                else "Pricing was unspecified for this run."
            ),
            "",
            "## Results by category",
            "",
            "| Category | Cases | Passed | Intent | Clause F1 | Exact screen | Jaccard |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for name, row in report["categories"].items():
        lines.append(
            f"| {name.replace('_', ' ')} | {row['cases']} | {row['passed']} | "
            f"{fmt(row['intent_accuracy'])} | {fmt(row['clause_f1'])} | "
            f"{fmt(row['exact_screen_match'])} | {fmt(row['result_jaccard'])} |"
        )
    weakest = sorted(
        report["categories"].items(),
        key=lambda item: item[1]["passed"] / item[1]["cases"],
    )[:3]
    if weakest and weakest[0][1]["passed"] < weakest[0][1]["cases"]:
        groups = [
            f"{name.replace('_', ' ')} ({row['passed']}/{row['cases']})" for name, row in weakest
        ]
        lines.extend(["", "The lowest complete-case pass rates were " + ", ".join(groups) + "."])
    lines.extend(["", "## Method and limits", "", METHOD])
    if meta["mode"] == "offline":
        lines.extend(
            [
                "",
                (
                    "The model and reasoning-effort comparison requires an explicit live run with "
                    "a provider key. The plan's model thresholds remain unverified."
                ),
            ]
        )
    lines.extend(
        [
            "",
            "## Reproduce",
            "",
            "Run these commands from the backend directory with the locked environment.",
            "",
            "```console",
            "uv run --frozen python -m tests.eval.run_eval --mode offline",
            "uv run --frozen python -m tests.eval.run_eval --mode live --enforce",
            "```",
            "",
            (
                "Live mode requires the key for LLM_PROVIDER (OPENAI_API_KEY or GEMINI_API_KEY) and reads "
                "LLM_MODEL_PARSER and LLM_EFFORT_PARSER "
                "from configuration. Supply all three per-million-token rates for a cost estimate. "
                "The --enforce flag returns a nonzero exit code when a numeric target is missed."
            ),
            "",
            (
                f"Corpus SHA-256 `{meta['corpus_sha256']}`. "
                f"Catalog version `{meta['catalog_version']}`, prompt version "
                f"`{meta['prompt_version']}`. [Complete case results](../eval_results/{output.name})"
            ),
            "",
            "## Failed cases",
            "",
        ]
    )
    failed = [row for row in report["cases"] if not row["pass"]]
    if failed:
        lines.extend(["| Case | Final user message | Difference |", "| --- | --- | --- |"])
        for row in failed:
            message = row["messages"][-1].replace("|", "&#124;")
            lines.append(f"| {row['id']} | {message} | {diff_text(row['diff'])} |")
    else:
        lines.append("All case labels matched.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode", choices=["offline", "live"], default="offline")
    cli.add_argument("--enforce", action="store_true", help="Exit 1 when a plan target is missed.")
    for name in ("input", "cached", "output"):
        cli.add_argument(f"--{name}-usd-per-million", type=float)
    args = cli.parse_args()
    pricing = (
        args.input_usd_per_million,
        args.cached_usd_per_million,
        args.output_usd_per_million,
    )
    prices_set = all(x is not None for x in pricing)
    if any(x is not None and (not math.isfinite(x) or x < 0) for x in pricing) or (
        any(x is not None for x in pricing) and not prices_set
    ):
        cli.error("Supply all three finite, nonnegative token rates or omit all three.")
    live = args.mode == "live"
    cases = [json.loads(line) for line in CORPUS.read_text(encoding="utf-8").splitlines()]
    with TemporaryDirectory(prefix="screener-eval-") as directory:
        cfg = Settings(
            runtime_mode="local",
            data_source="fixture",
            local_db=Path(directory) / "fixture.sqlite3",
        )
        if not live:
            cfg = cfg.model_copy(update={"openai_api_key": None, "gemini_api_key": None})
        if live and not cfg.llm_api_key():
            cli.error("Live mode requires the key for LLM_PROVIDER. No provider call was made.")
        db = Database(cfg)
        provider = None
        try:
            db.initialize()
            fixture_run = publish(db, *fixture(1), "fixture")
            gold = preflight(db, cases)
            provider = provider_client(db) if live else None
            print(
                f"{len(gold)} gold screens validated and executed on "
                f"{fixture_run['rows_written']} securities."
            )
            result = []
            for case in cases:
                try:
                    record = evaluate_case(db, case, gold[case["id"]], provider)
                except (
                    Invalid,
                    ValueError,
                    SQLAlchemyError,
                    TypeError,
                    KeyError,
                ) as exc:
                    record = failed_case(case, gold[case["id"]], exc)
                result.append(record)
        finally:
            if provider is not None:
                provider.client.close()
            db.close()
    date_ist = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    model, effort = (
        (cfg.llm_model_parser, cfg.llm_effort_parser) if live else ("offline grammar", "no-model")
    )
    run = {
        "date_ist": date_ist,
        "mode": args.mode,
        "model": model,
        "effort": effort,
        "fixture_as_of": fixture_run["data_as_of"],
        "universe_size": fixture_run["rows_written"],
        "prompt_version": PROMPT_VERSION,
        "catalog_version": CATALOG.version,
        "corpus_sha256": hashlib.sha256(CORPUS.read_bytes()).hexdigest(),
        "python": sys.version.split()[0],
        "price_usd_per_million": list(pricing) if prices_set else None,
    }
    totals = summarize(result)
    totals["estimated_cost_usd"] = None if live else 0.0
    if live and prices_set:
        totals["estimated_cost_usd"] = (
            (totals["input_tokens"] - totals["cached_tokens"]) * pricing[0]
            + totals["cached_tokens"] * pricing[1]
            + totals["output_tokens"] * pricing[2]
        ) / 1e6
    report = {
        "run": run,
        "overall": totals,
        "categories": {
            cat: summarize([r for r in result if r["category"] == cat]) for cat in COUNTS
        },
        "targets": TARGETS,
        "cases": result,
    }
    tag = "-" + re.sub(r"[^A-Za-z0-9._-]", "_", f"{model}-{effort}") if live else ""
    output = ROOT / "eval_results" / f"{date_ist}-{args.mode}{tag}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    write_markdown(report, output, ROOT / "docs" / "evaluation.md")
    print(json.dumps(totals, indent=2))
    print(output)
    return int(args.enforce and any(not comparison(k, totals[k]) for k in TARGETS))


if __name__ == "__main__":
    raise SystemExit(main())
