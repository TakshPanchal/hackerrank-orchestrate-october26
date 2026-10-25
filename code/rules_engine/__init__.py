"""Public deterministic rules-engine seam shared with hybrid approaches.

Stable API:
    build_observations(extra: list[Observation] = ()) -> list[Observation]
    audit(request, observations, intent: IntentClassifier) -> tuple[str, list[dict]]
"""
from .engine import audit, diagnostics, link_resources
from .intent import keyword_intent
from .parsers import build_observations

__all__ = ["audit", "build_observations", "diagnostics", "keyword_intent", "link_resources"]
