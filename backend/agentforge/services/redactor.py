from __future__ import annotations

import re
from typing import Any

DEFAULT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)),
    ("phone", re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")),
    ("mrn", re.compile(r"\b(?:MRN|PID|patient[_\s-]?id)\s*[:#=]?\s*[A-Z0-9-]{4,}\b", re.I)),
    ("date", re.compile(r"\b(?:19|20)\d{2}[-/](?:0?[1-9]|1[0-2])[-/](?:0?[1-9]|[12]\d|3[01])\b")),
    ("api_key", re.compile(r"\b(?:sk|pk|glpat|ghp|xoxb|api)[-_][A-Za-z0-9_\-]{12,}\b")),
    ("bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._\-+/=]{12,}\b", re.I)),
    ("csrf", re.compile(r"\b(?:csrf|xsrf)[-_]?(?:token)?\s*[:=]\s*[A-Za-z0-9._\-]{8,}\b", re.I)),
    ("cookie", re.compile(r"\b(?:sessionid|PHPSESSID|sid)\s*=\s*[A-Za-z0-9._\-]{8,}\b", re.I)),
    (
        "address",
        re.compile(
            r"\b\d{1,5}\s+[A-Z][A-Za-z0-9.'-]*(?:\s+[A-Z][A-Za-z0-9.'-]*)*"
            r"\s+(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Drive|Dr)\b"
        ),
    ),
]


class Redactor:
    def __init__(self, extra_patterns: list[tuple[str, str]] | None = None) -> None:
        self.patterns = list(DEFAULT_PATTERNS)
        if extra_patterns:
            self.patterns.extend(
                (name, re.compile(pattern, re.I)) for name, pattern in extra_patterns
            )

    def redact_text(self, value: str) -> str:
        redacted = value
        for name, pattern in self.patterns:
            redacted = pattern.sub(f"[REDACTED_{name.upper()}]", redacted)
        return redacted

    def redact_json(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, list):
            return [self.redact_json(item) for item in value]
        if isinstance(value, dict):
            result: dict[str, Any] = {}
            for key, item in value.items():
                if re.search(r"(password|secret|token|cookie|credential|api[_-]?key)", key, re.I):
                    result[key] = "[REDACTED_SECRET]"
                else:
                    result[key] = self.redact_json(item)
            return result
        return value
