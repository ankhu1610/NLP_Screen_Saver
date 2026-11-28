import json
from types import SimpleNamespace

from pydantic import SecretStr

from screener.catalog import read_yaml
from screener.core.state import State
from screener.dsl.models import Screen
from screener.engine.executor import execute
from screener.nlp.fallback import parse_local
from screener.nlp.models import ParseResult, proposed
from screener.nlp.parser import (
    FakeLLMClient,
    GeminiClient,
    OpenAIClient,
    Parser,
    provider_client,
    strict_schema,
)


def test_offline_example_and_refinement_use_the_same_engine(db) -> None:
    r = parse_local("Find profitable companies with low debt and increasing revenue", Screen())
    first = execute(db, proposed(r, Screen())[0])
    assert first.total == 6
    follow = parse_local("Only IT and pharma, market cap above 20,000 crore", first.screen)
    assert follow.intent == "refine" and len(follow.patches) == 2
    result = execute(db, proposed(follow, first.screen)[0])
    assert result.total <= 6 and all(
        row.sector in {"Healthcare", "Information Technology"} for row in result.rows
    )


def test_repair_then_cache_only_valid_data(db) -> None:
    good = read_yaml("fewshots.yaml")[0]["output"]
    fake = FakeLLMClient(['{"intent":"not_valid"}', json.dumps(good)])
    parser = Parser(db, State(db.cfg), fake)
    result, mode = parser.parse("A test screen", Screen())
    assert result.intent == "new_screen" and mode == "model" and fake.calls == 2
    assert parser.parse("A test screen", Screen())[1] == "cache" and fake.calls == 2


def test_double_invalid_model_output_clarifies(db) -> None:
    fake = FakeLLMClient(["{}", "{}"])
    result, _ = Parser(db, State(db.cfg), fake).parse("An ambiguous screen", Screen())
    assert result.clarification and fake.calls == 2 and proposed(result, Screen())[0] == Screen()


def test_all_fewshots_and_the_strict_schema_are_typed() -> None:
    for entry in read_yaml("fewshots.yaml"):
        ParseResult.model_validate(entry["output"])
    schema = strict_schema()
    for definition in [schema, *schema["$defs"].values()]:
        if "properties" in definition:
            assert set(definition["required"]) == set(definition["properties"])
            assert definition["additionalProperties"] is False


def test_missing_provider_uses_grammar(db) -> None:
    class Unavailable:
        def complete(self, system, dynamic):
            raise ConnectionError

    result, mode = Parser(db, State(db.cfg), Unavailable()).parse("ROE above 15%", Screen())
    assert mode == "fallback" and result.new_screen.clauses[0].any_of[0].metric == "roe"


class FakeChatCompletions:
    """Stands in for the OpenAI SDK's chat.completions; records requests, makes no network call."""

    def __init__(self, content: str) -> None:
        self.content, self.requests = content, []

    def create(self, **request):
        self.requests.append(request)
        message = SimpleNamespace(content=self.content)
        usage = SimpleNamespace(prompt_tokens=120, completion_tokens=40)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def gemini_db(db, key: str | None = "test-key"):
    db.cfg = db.cfg.model_copy(
        update={
            "llm_provider": "gemini",
            "gemini_api_key": SecretStr(key) if key else None,
            "llm_model_parser": "gemini-test",
        }
    )
    return db


def test_gemini_provider_is_selected_only_with_its_key(db) -> None:
    assert provider_client(db) is None
    assert isinstance(provider_client(gemini_db(db)), GeminiClient)
    assert provider_client(gemini_db(db, key=None)) is None
    db.cfg = db.cfg.model_copy(
        update={"llm_provider": "openai", "openai_api_key": SecretStr("test-key")}
    )
    assert isinstance(provider_client(db), OpenAIClient)


def test_gemini_fenced_json_is_validated_before_the_engine(db) -> None:
    good = read_yaml("fewshots.yaml")[0]["output"]
    chat = FakeChatCompletions("```json\n" + json.dumps(good) + "\n```")
    sdk = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    client = GeminiClient(gemini_db(db), client=sdk)
    result, mode = Parser(db, State(db.cfg), client).parse("A Gemini screen", Screen())
    assert mode == "model" and result.intent == "new_screen"
    request = chat.requests[0]
    assert request["model"] == "gemini-test"
    assert request["response_format"] == {"type": "json_object"}
    assert '"additionalProperties":false' in request["messages"][0]["content"]


def test_gemini_non_schema_output_never_reaches_sql(db) -> None:
    chat = FakeChatCompletions('{"intent":"new_screen","sql":"DROP TABLE users"}')
    sdk = SimpleNamespace(chat=SimpleNamespace(completions=chat))
    client = GeminiClient(gemini_db(db), client=sdk)
    result, mode = Parser(db, State(db.cfg), client).parse("Drop everything", Screen())
    assert mode == "clarified" and result.clarification and len(chat.requests) == 2
    assert proposed(result, Screen())[0] == Screen()


def test_everyday_comparison_words_keep_every_condition() -> None:
    cases = {
        "give me roe more than 40% stocks": [("roe", "gt", 40.0)],
        "stocks having roe of more than 40%": [("roe", "gt", 40.0)],
        "roe exceeding 40%": [("roe", "gt", 40.0)],
        "roe in excess of 30%": [("roe", "gt", 30.0)],
        "pe not more than 15": [("pe_ttm", "lte", 15.0)],
        "debt to equity no more than 0.5": [("debt_to_equity", "lte", 0.5)],
        "roe more than 20% and pe less than 25": [("roe", "gt", 20.0), ("pe_ttm", "lt", 25.0)],
    }
    for text, expected in cases.items():
        result = parse_local(text, Screen())
        assert result.intent == "new_screen" and result.new_screen is not None, text
        found = [
            (c.any_of[0].metric, c.any_of[0].op, c.any_of[0].value)
            for c in result.new_screen.clauses
        ]
        assert found == expected, text
