"""Regenerate rendered evidence from the synthetic day-one dataset."""

import json
import tempfile
from pathlib import Path

from screener.config import Settings
from screener.data.etl.snapshot import publish
from screener.data.providers.fixture import fixture
from screener.db.session import Database
from screener.dsl.models import Clause, ConceptRef, Screen
from screener.engine.executor import explain_symbol

SYMBOLS = ("FX01", "FX02", "FX03", "FX06", "FX07", "FX08", "FX10", "FX14", "FX21", "FX40")


def rendered(db: Database, screen: Screen) -> dict[str, list[str]]:
    output = {}
    for symbol in SYMBOLS:
        result = explain_symbol(db, screen, symbol)
        evidence = [ev.text for group in result.groups for ev in group.conditions]
        output[symbol] = [result.summary, *evidence, result.provenance]
    return output


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        db = Database(Settings(local_db=Path(folder) / "market.sqlite3", runtime_mode="local"))
        try:
            db.initialize()
            publish(db, *fixture(), "fixture")
            screen = Screen(
                clauses=[
                    Clause(
                        id=f"c{i}.1",
                        group=f"c{i}",
                        label=name.replace("_", " "),
                        any_of=[ConceptRef(concept=name)],
                    )
                    for i, name in enumerate(("profitable", "low_debt", "revenue_growth"), 1)
                ]
            )
            path = Path(__file__).with_name("explanations.json")
            path.write_text(
                json.dumps(rendered(db, screen), indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        finally:
            db.close()
