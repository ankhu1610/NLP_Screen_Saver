"""Normalize wording before the offline grammar, retaining units and comparison direction."""

import re

WORDS = {
    "two-hundred": 200,
    "fifty": 50,
    "twenty": 20,
    "twelve": 12,
    "ten": 10,
    "five": 5,
    "six": 6,
    "four": 4,
    "three": 3,
    "two": 2,
    "one": 1,
    "zero": 0,
}
NUM = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)"


def normalize(message: str) -> str:
    text = message.strip().lower().replace("’", "'").replace("−", "-")
    text = re.sub(r"(?<=\d),(?=\d{2,3}(?:\D|$))", "", text)
    text = re.sub(r"\b(?:" + "|".join(WORDS) + r")\b", lambda m: str(WORDS[m[0]]), text)
    text = re.sub(r"(?<=\w)-(?=[a-z])", " ", text)
    text = re.sub(
        r"\b(top|bottom|lowest|highest) (quartile|decile)(?: for| by)?\b",
        lambda m: (
            ("top" if m[1] in {"top", "highest"} else "bottom")
            + (" 25% by" if m[2] == "quartile" else " 10% by")
        ),
        text,
    )
    text = re.sub(
        r"\b(?:floor|ceiling|threshold|lower bound|upper bound)\s+to\s+(?=above|below|over|under|at least|at most)",
        "",
        text,
    )
    text = re.sub(
        r"\b(ceiling|upper bound|floor|lower bound)\s+(?:of|to)\s+(?=\d)",
        lambda m: "at most " if m[1] in {"ceiling", "upper bound"} else "at least ",
        text,
    )
    text = re.sub(r"\b(year on year|consecutive fiscal|in a row)\b", " ", text)
    text = re.sub(
        r"\b(\d+) (month|year)\b(?: (?:share )?price)? (?:gain|return)\b",
        lambda m: m[1] + ("m" if m[2] == "month" else "y") + " return",
        text,
    )
    text = re.sub(r"\b(?:revenue|sales) (?:grew|rose) for\b", "revenue growth streak", text)
    text = re.sub(r"\b(?:earnings|profits) (?:grew|rose) for\b", "profit growth streak", text)
    text = re.sub(r"\bpositive (?:profit|earnings|income) in\b", "profitable years", text)
    text = re.sub(r"\b(\d+) (?:trading )?(?:day|session) (?:moving )?average\b", r"sma \1", text)
    text = re.sub(
        r"\b(?P<value>" + NUM + r"\s*(?:%|x)?)\s+or\s+(?P<dir>more|greater|higher|less|lower)\b",
        lambda m: (
            ("at least " if m["dir"] in {"more", "greater", "higher"} else "at most ") + m["value"]
        ),
        text,
    )
    text = re.sub(r"\b(strict|lenient) definition of\b", r"\1", text)
    text = re.sub(r"\bunder the (strict|lenient) definition\b", r"using the \1 level", text)
    return re.sub(r"\s+", " ", text).strip()


def ambiguity(text: str) -> tuple[str, list[str]] | None:
    if re.search(r"\bhigh returns\b", text):
        return "Which return do you mean?", ["High return on equity", "1-year return above 15%"]
    if re.search(
        r"(?<!net )(?<!operating )(?<!profit )(?<!ebitda )(?<!flow )\bmargins?\s+(?:above|below|over|under)",
        text,
    ):
        return "Which margin should I screen?", ["Operating margin", "Net margin", "EBITDA margin"]
    if re.search(r"\b(?:for|with) growth (?:of|above|over|below)", text):
        return "Which growth measure should I use?", [
            "Revenue growth",
            "Profit growth",
            "EPS growth",
        ]
    if "which period" in text and "return" in text:
        return "Which price-return period should I use?", [
            "1-month return",
            "6-month return",
            "1-year return",
        ]
    if re.search(r"\ba yield (?:above|exceeding|below)", text):
        return "Which yield should I use?", ["Dividend yield", "Earnings yield"]
    if "moving average" in text and not re.search(r"\b(?:50|200)\b", text):
        return "Which moving average should I use?", ["Close above SMA 50", "Close above SMA 200"]
    return None
