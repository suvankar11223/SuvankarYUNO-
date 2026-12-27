"""Conservative privacy classification. Explicit private mode is additive, not a bypass.

Patterns catch obvious identifiers and credentials only. They are a safety net for a user who
forgot the private switch, not data-loss prevention: names, health, money and secrets described in
ordinary words pass straight through.
"""

import re

_PATTERNS = (
    re.compile(r"(?<!\d)\d(?:[ -]?\d){9,18}(?!\d)"),  # phone, Aadhaar, account and card numbers
    re.compile(r"\+\d[\d ()-]{7,}\d"),
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),  # Indian PAN
    re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}\b"),  # IBAN
    re.compile(
        r"\b(?:password|passcode|passphrase|secret|pin|otp|cvv|api[_ -]?key|token)\s*(?:[:=]|is\b)",
        re.I,
    ),
    re.compile(r"\b(?:sk|pk|ghp|gho|xox[bap]|AKIA)[-_]?[A-Za-z0-9_-]{12,}"),
    re.compile(r"\b(?:confidential|between us|don'?t (?:share|tell)|keep (?:this|it) private)\b", re.I),
)


def is_private(text: str, mode: str = "auto") -> bool:
    return mode == "private" or any(pattern.search(text) for pattern in _PATTERNS)
