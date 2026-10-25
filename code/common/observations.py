"""Normalized evidence fact shared by the rules engine and LLM extractors.

One Observation = one statement, from one evidence item, about one resource in
one physical store at one point in time. Physical store identity is kept on
purpose: a primary table, a regional/reporting/failover replica, a search
index or a log source can disagree, and a missing row only proves absence for
the store (and snapshot) that was captured.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .dataset import Request

# Record states; flow/backup states describe processes rather than rows.
RECORD_STATES = {"PRESENT", "ABSENT", "REDACTED", "ANONYMIZED"}
PROCESS_STATES = {"ACTIVE", "DISABLED", "BLOCKED", "RESTORABLE"}


@dataclass(frozen=True)
class Observation:
    evidence_id: str  # file_id, activity_id or audit_id that proves the statement
    observed_at: str  # ISO-8601 time the state held (snapshot/log line/event time)
    system_id: str  # logical system used in output steps, e.g. "account_service"
    store: str  # physical store, e.g. "evidence_54:customer_profiles_failover_replica"
    resource_id: str
    state: str  # one of RECORD_STATES | PROCESS_STATES
    category: str | None = None  # deletion_rules.data_category when known
    identifiers: frozenset[tuple[str, str]] = frozenset()  # (kind, normalized value)
    attrs: tuple[tuple[str, str], ...] = field(default_factory=tuple)  # extra facts, e.g. ("retention_until", ...)

    def attr(self, key: str) -> str | None:
        return dict(self.attrs).get(key)


# Pluggable deletion-intent decision: True when request_text authorizes deletion.
IntentClassifier = Callable[[Request], bool]
