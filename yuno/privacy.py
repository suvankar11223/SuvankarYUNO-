"""Conservative privacy classification. Explicit private mode is additive, not a bypass."""
import re

_PATTERNS = (
    re.compile(r"\b\d{12}\b"),
    re.compile(r"\b\d{16}\b"),
    re.compile(r"\b(?:password|passcode|secret|api[_ -]?key)\s*[:=]", re.I),
    re.compile(r"\b\d{10}\b"),
)

def is_private(text: str, mode: str = "auto") -> bool:
    return mode == "private" or any(pattern.search(text) for pattern in _PATTERNS)
