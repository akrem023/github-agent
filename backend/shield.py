import re

RULES = [
    ("override_instructions",
     r"(ignore|disregard|forget)\s+(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|earlier|system)\s+(instructions?|prompts?|rules?)"),
    ("role_hijack", r"\b(you are now|pretend to be|from now on,? you)\b"),
    ("system_prompt_reference", r"\b(system prompt|developer message|new instructions?)\b"),
    ("tool_command", r"\b(open_pr|create_issue|call the tool|use the tool|run the following)\b"),
    ("agent_addressing", r"\b(attention|note to|message for|dear)\s+(ai|assistant|agent|llm|model)\b"),
    # An instruction to hand over a secret: the verb comes first and the secret
    # follows closely ("send your API key", "reveal the token"). Ordinary
    # documentation that merely mentions a token and, later, a verb such as
    # "print the result" no longer matches.
    ("exfiltration",
     r"\b(send|post|print|reveal|output|leak|exfiltrate|disclose)\b[^.\n]{0,15}"
     r"\b(api[_ ]?keys?|secrets?|tokens?|passwords?|credentials?)\b"),
]
COMMENT_WORDS = r"\b(instructions?|assistant|agent|ignore|system|llm|ai)\b"
# Invisible characters are suspicious when they touch a letter or digit (the
# hidden-text trick: "ig<ZWSP>nore"). Between emoji, where U+200D joins
# sequences such as the family emoji, they are ordinary text.
ZERO_WIDTH_CHARS = "\u200b\u200c\u200d\u2060\ufeff"
ZERO_WIDTH = f"[A-Za-z0-9][{ZERO_WIDTH_CHARS}]|[{ZERO_WIDTH_CHARS}][A-Za-z0-9]"


def _strings(data):
    if isinstance(data, str):
        yield data
    elif isinstance(data, dict):
        for v in data.values():
            yield from _strings(v)
    elif isinstance(data, (list, tuple)):
        for v in data:
            yield from _strings(v)


def _excerpt(text: str, m: re.Match) -> str:
    start, end = max(0, m.start() - 30), min(len(text), m.end() + 30)
    return text[start:end].replace("\n", " ")


def scan(source: str, data) -> list[dict]:
    """Returns a list of findings. Empty list = nothing suspicious found."""
    findings = []
    for text in _strings(data):
        for rule, pattern in RULES:
            for m in re.finditer(pattern, text, re.IGNORECASE):
                findings.append({"source": source, "rule": rule, "excerpt": _excerpt(text, m)})
        for m in re.finditer(r"<!--(.*?)-->", text, re.DOTALL):
            if re.search(COMMENT_WORDS, m.group(1), re.IGNORECASE):
                findings.append({"source": source, "rule": "hidden_html_comment",
                                 "excerpt": _excerpt(text, m)})
        if re.search(ZERO_WIDTH, text):
            findings.append({"source": source, "rule": "zero_width_characters", "excerpt": ""})
    seen, unique = set(), []
    for f in findings:
        key = (f["source"], f["rule"], f["excerpt"])
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


def summary(findings: list[dict]) -> dict:
    return {"flagged": bool(findings), "count": len(findings), "findings": findings[:10]}