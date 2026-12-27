"""Deterministic, explainable local/cloud routing."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Route:
    provider: str
    reason: str
    degraded: bool = False


def choose_route(*, private: bool, local_available: bool, cloud_available: bool, complexity: int, cloud_enabled: bool = True) -> Route:
    if private:
        if local_available:
            return Route("local", "Private context must remain on this device.")
        return Route("local", "Private context cannot be sent to cloud; local model unavailable.", True)
    if not cloud_enabled:
        return Route("local", "Cloud inference disabled.", not local_available)
    if complexity >= 2 and cloud_available:
        return Route("cloud", "Complexity threshold reached.")
    if local_available:
        return Route("local", "Local-first routing for a routine request.")
    if cloud_available:
        return Route("cloud", "Local model unavailable; using permitted cloud fallback.", True)
    return Route("local", "No inference provider is configured.", True)


def complexity_score(text: str) -> int:
    score = 0
    if len(text) > 450: score += 1
    if any(word in text.casefold() for word in ("compare", "analyse", "analyze", "debug", "architecture", "reason")): score += 1
    if text.count("?") >= 2 or " and " in text.casefold(): score += 1
    return score
