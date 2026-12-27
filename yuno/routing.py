"""Deterministic, explainable local/cloud routing. No model call decides which model to call."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Route:
    provider: str
    reason: str
    degraded: bool = False


def choose_route(
    *,
    private: bool,
    local_available: bool,
    cloud_available: bool,
    complexity: int,
    cloud_enabled: bool = True,
    context_chars: int = 0,
    local_context_chars: int = 1_000_000,
    local_latency_ms: int | None = None,
    slow_local_ms: int = 60_000,
) -> Route:
    """The first rule that applies wins. `reason` is shown to the user as it stands."""
    if private:
        if local_available:
            return Route("local", "Private message: stays on this device.")
        return Route("local", "Private message, and the local model is unavailable.", True)
    if not cloud_enabled:
        return Route("local", "Cloud is switched off in settings.", not local_available)
    if cloud_available and not local_available:
        return Route("cloud", "The local model is unavailable.", True)
    if cloud_available and complexity >= 2:
        return Route("cloud", "Complex request.")
    if cloud_available and context_chars > local_context_chars:
        return Route("cloud", "This conversation is too long for the local model.")
    if cloud_available and local_latency_ms is not None and local_latency_ms > slow_local_ms:
        return Route("cloud", "The local model has been responding slowly.")
    if local_available:
        return Route("local", "Routine request: local first.")
    return Route("local", "No model is available.", True)


def complexity_score(text: str) -> int:
    folded = text.casefold()
    score = int(len(text) > 450)
    score += any(
        word in folded for word in ("compare", "analyse", "analyze", "debug", "architecture", "reason")
    )
    score += text.count("?") >= 2 or " and " in folded
    return score
