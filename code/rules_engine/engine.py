"""Identity linking, physical-store state reconstruction, and policy decisions."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from dataclasses import dataclass
from typing import Iterable

from common.dataset import Request, identity_index, load_requests
from common.observations import IntentClassifier, Observation
from common.steps import Step, order_steps

_DIAGNOSTICS: dict[str, dict[str, object]] = {}
_PRIMARY_ACCOUNT_CACHE: dict[tuple[int, int], dict[str, tuple[str | None, tuple[str, ...]]]] = {}


def _primary_account_assignments(observations: list[Observation]) -> dict[str, tuple[str | None, tuple[str, ...]]]:
    """Resolve account-worker targets without assigning ambiguous batch members."""
    key = (id(observations), len(observations))
    if cached := _PRIMARY_ACCOUNT_CACHE.get(key):
        return cached
    index = identity_index()
    owners: dict[str, set[str]] = defaultdict(set)
    activities: list[Observation] = []
    for observation in observations:
        if observation.resource_id.startswith("account_"):
            if observation.store.startswith("activity:"):
                if observation.attr("source") == "deletion_worker" and observation.attr("event_type") == "DELETE_RECORD":
                    activities.append(observation)
            else:
                for identifier in observation.identifiers:
                    owners[observation.resource_id].update(index.users_for(*identifier))
    result_by_resource = {
        activity.resource_id: activity.attr("reported_result") for activity in activities
    }
    expected_result = {
        "COMPLETE": "SUCCESS",
        "PARTIALLY_COMPLETE": "PARTIAL",
        "NOT_STARTED": "FAILED",
    }
    requests = [*load_requests(sample=True), *load_requests(sample=False)]
    request_users = {request.case_id: index.resolve_email(request.email) for request in requests}
    candidates: dict[str, set[str]] = {}
    for request in requests:
        user_id = request_users[request.case_id]
        reported = datetime.fromisoformat(request.reported_at.replace("Z", "+00:00"))
        requested = datetime.fromisoformat(request.requested_at.replace("Z", "+00:00"))
        candidates[request.case_id] = {
            activity.resource_id for activity in activities
            if requested <= datetime.fromisoformat(activity.observed_at.replace("Z", "+00:00")) <= reported
            and (reported - datetime.fromisoformat(activity.observed_at.replace("Z", "+00:00"))) <= timedelta(minutes=90)
            and (not owners[activity.resource_id] or user_id in owners[activity.resource_id])
        }
        matching_result = {
            resource for resource in candidates[request.case_id]
            if result_by_resource.get(resource) == expected_result.get(request.reported_status)
        }
        # A mismatch is not disproof; narrow only when the workflow provides
        # at least one candidate with the participant-visible status result.
        if matching_result:
            candidates[request.case_id] = matching_result
    # Evidence-proven ownership is stronger than activity timing.  Once an
    # account is uniquely assigned, remove it from all competing workflows.
    changed = True
    while changed:
        changed = False
        resolved = {
            next(iter(values)) for values in candidates.values()
            if len(values) == 1
        }
        for case_id, values in candidates.items():
            if len(values) == 1:
                continue
            remaining = values - {
                resource for resource in resolved
                if any(other != case_id and candidates[other] == {resource} for other in candidates)
            }
            if remaining != values:
                candidates[case_id] = remaining
                changed = True
    result = {
        case_id: (next(iter(values)) if len(values) == 1 else None, tuple(sorted(values)))
        for case_id, values in candidates.items()
    }
    _PRIMARY_ACCOUNT_CACHE[key] = result
    return result
_ACTION = {
    "USER_PROFILE": "DELETE", "SECONDARY_IDENTIFIER": "DELETE", "SEARCH_INDEX_ENTRY": "DELETE", "CACHE_ENTRY": "DELETE",
    "SUPPORT_ATTACHMENT": "DELETE", "USER_EXPORT": "DELETE", "MARKETING_PROFILE": "DELETE",
    "SUPPORT_MESSAGE": "REDACT", "EMAIL_DELIVERY_LOG": "REDACT", "ACCOUNT_TOMBSTONE": "REDACT",
    "ANALYTICS_PROFILE": "ANONYMIZE", "PRODUCT_TELEMETRY": "ANONYMIZE",
    "SECURITY_AUDIT_LOG": "RETAIN", "LEGAL_HOLD_RECORD": "RETAIN", "BACKUP_ARCHIVE": "RETAIN",
}


@dataclass(frozen=True)
class ResourceState:
    observation: Observation
    state: str
    conflicting_stores: tuple[str, ...]


def _belongs(observation: Observation, identifiers: set[tuple[str, str]]) -> bool:
    return bool(set(observation.identifiers) & identifiers)


def link_resources(request: Request, observations: Iterable[Observation]) -> list[Observation]:
    """Link evidence to a request using every current and historical identifier."""
    index = identity_index()
    user_id = index.resolve_email(request.email)
    if not user_id: return []
    identity = index[user_id]
    identifiers = {(item.kind, item.value) for item in identity.identifiers}
    all_observations = list(observations)
    candidates = [obs for obs in all_observations if _belongs(obs, identifiers)]
    reported = datetime.fromisoformat(request.reported_at.replace("Z", "+00:00"))
    # Operational bursts are a deterministic catalog link when a privacy
    # worker acts immediately around the case report. The activity result
    # remains a claim; only separately parsed evidence can establish state.
    workflow_events = {
        "DELETE_RECORD", "REDACT_RECORD", "ANONYMIZE_RECORD",
        "BLOCK_RESTORE", "CHECK_DATA_FLOW", "RETAIN_RECORD",
    }
    nearby = [
        obs for obs in all_observations
        if obs.attr("source") == "deletion_worker"
        and obs.attr("event_type") in workflow_events
        and abs((datetime.fromisoformat(obs.observed_at.replace("Z", "+00:00")) - reported).total_seconds()) <= 900
    ]
    if not candidates:
        candidates = nearby
    resource_ids = {obs.resource_id for obs in candidates}
    # Catalog events and traces may link a resource through a prior direct event.
    changed = True
    while changed:
        changed = False
        for obs in all_observations:
            if obs.resource_id in resource_ids or _belongs(obs, identifiers):
                related = {
                    obs.attr(key) for key in ("source_resource_id", "target_resource_id", "parent_resource_id")
                } - {None}
                for resource_id in related | {obs.resource_id}:
                    if resource_id not in resource_ids:
                        resource_ids.add(resource_id)
                        changed = True
    return [obs for obs in all_observations if obs.resource_id in resource_ids]


def _state_at(observations: Iterable[Observation], audit_at: str) -> list[ResourceState]:
    """Keep newest state per physical store, never let a primary erase a replica."""
    by_resource_store: dict[tuple[str, str], Observation] = {}
    for obs in observations:
        # Activity rows can establish a catalog link but reported outcomes are
        # claims, never a substitute for a physical-state observation.
        if obs.store.startswith("activity:"):
            continue
        if obs.observed_at > audit_at or (obs.attr("captured_at") or obs.observed_at) > audit_at:
            continue
        key = (obs.resource_id, obs.store)
        previous = by_resource_store.get(key)
        if previous is None or previous.observed_at < obs.observed_at:
            if obs.category == "SUPPORT_MESSAGE" and previous and previous.category == "SUPPORT_ATTACHMENT":
                obs = Observation(obs.evidence_id, obs.observed_at, obs.system_id, obs.store, obs.resource_id,
                                  obs.state, previous.category, obs.identifiers, obs.attrs)
            by_resource_store[key] = obs
    per_resource: dict[str, list[Observation]] = defaultdict(list)
    for obs in by_resource_store.values(): per_resource[obs.resource_id].append(obs)
    result: list[ResourceState] = []
    priority = {"PRESENT": 6, "ACTIVE": 6, "RESTORABLE": 6, "REDACTED": 4, "ANONYMIZED": 4, "ABSENT": 3, "DISABLED": 3, "BLOCKED": 3}
    for values in per_resource.values():
        selected = max(values, key=lambda obs: (priority.get(obs.state, 0), obs.observed_at, obs.evidence_id))
        if selected.category == "SUPPORT_MESSAGE":
            attachment = next((obs for obs in values if obs.category == "SUPPORT_ATTACHMENT"), None)
            if attachment:
                selected = Observation(selected.evidence_id, selected.observed_at, selected.system_id, selected.store,
                                       selected.resource_id, selected.state, attachment.category,
                                       selected.identifiers, selected.attrs)
        conflict = tuple(sorted({obs.store for obs in values if obs.state != selected.state}))
        result.append(ResourceState(selected, selected.state, conflict))
    return result


def _operations(resource: ResourceState) -> tuple[str | None, str | None, str | None]:
    """Return (finding, remediation, verification) for the policy state."""
    obs, state = resource.observation, resource.state
    category = obs.category
    if category == "DATA_FLOW":
        return ("REPORT_ACTIVE_DATA_FLOW", "DISABLE_DATA_FLOW", "VERIFY_DATA_FLOW_DISABLED") if state == "ACTIVE" else (None, None, "VERIFY_DATA_FLOW_DISABLED")
    if category == "BACKUP_ARCHIVE":
        return ("REPORT_RESTORE_RISK", "BLOCK_RESTORE", "VERIFY_RESTORE_BLOCKED") if state == "RESTORABLE" else (None, None, "VERIFY_RESTORE_BLOCKED")
    action = _ACTION.get(category or "")
    if action == "DELETE":
        return (("REPORT_REMAINING_RECORD", "DELETE_RECORD", "VERIFY_RECORD_ABSENT") if state != "ABSENT" else (None, None, "VERIFY_RECORD_ABSENT"))
    if action == "REDACT":
        return (("REPORT_EXPOSED_PII", "REDACT_RECORD", "VERIFY_RECORD_REDACTED") if state != "REDACTED" else (None, None, "VERIFY_RECORD_REDACTED"))
    if action == "ANONYMIZE":
        return (("REPORT_EXPOSED_PII", "ANONYMIZE_RECORD", "VERIFY_RECORD_ANONYMIZED") if state != "ANONYMIZED" else (None, None, "VERIFY_RECORD_ANONYMIZED"))
    if action == "RETAIN":
        return (("REPORT_REMAINING_RECORD", "DELETE_RECORD", "VERIFY_RECORD_ABSENT") if state == "ABSENT" else (None, None, "VERIFY_RECORD_PRESENT"))
    return (None, None, None)


def diagnostics(case_id: str) -> dict[str, object]:
    """Return immutable-style diagnostic facts from the latest audit for a case."""
    return dict(_DIAGNOSTICS.get(case_id, {}))



def _covered_absences(linked: list[Observation], all_observations: list[Observation], audit_at: str) -> list[Observation]:
    """Materialize a scoped SQL absence only for a workflow-linked account target."""
    result: list[Observation] = []
    for target in linked:
        if not target.resource_id.startswith("account_"):
            continue
        if any(obs.resource_id == target.resource_id and not obs.store.startswith("activity:") for obs in linked):
            continue
        coverage = [
            obs for obs in all_observations
            if obs.system_id == "account_service"
            and "customer_profiles" in obs.store
            and (obs.attr("captured_at") or obs.observed_at) <= audit_at
        ]
        if coverage:
            proof = max(coverage, key=lambda obs: (obs.observed_at, obs.evidence_id))
            result.append(Observation(
                proof.evidence_id, proof.observed_at, "account_service", proof.store,
                target.resource_id, "ABSENT", "USER_PROFILE", target.identifiers,
                proof.attrs,
            ))
    return result


def _unlinked_coverage_absence(request: Request, observations: list[Observation]) -> list[Observation]:
    """Use the account-id convention only when a covered SQL snapshot is available."""
    user_id = identity_index().resolve_email(request.email)
    if not user_id or not user_id.rsplit("_", 1)[-1].isdigit():
        return []
    coverage = [
        obs for obs in observations
        if obs.system_id == "account_service"
        and "customer_profiles" in obs.store
        and (obs.attr("captured_at") or obs.observed_at) <= request.audit_at
    ]
    if not coverage:
        return []
    proof = max(coverage, key=lambda obs: (obs.observed_at, obs.evidence_id))
    resource = f"account_{int(user_id.rsplit('_', 1)[-1]):03d}"
    return [Observation(proof.evidence_id, proof.observed_at, "account_service", proof.store,
                        resource, "ABSENT", "USER_PROFILE", frozenset({("user_id", user_id)}), proof.attrs)]


def audit(request: Request, observations: list[Observation], intent: IntentClassifier) -> tuple[str, list[dict]]:
    """Audit one request and return the status plus canonically ordered output steps."""
    if not intent(request):
        _DIAGNOSTICS[request.case_id] = {"authorized": False, "unresolved_links": [], "conflicting_stores": {}}
        return "NOT_APPLICABLE", []
    primary_account, primary_candidates = _primary_account_assignments(observations).get(
        request.case_id, (None, ())
    )
    linked = link_resources(request, observations)
    if primary_account:
        linked.extend(
            observation for observation in observations
            if observation.resource_id == primary_account and observation not in linked
        )
    if not linked:
        linked.extend(_unlinked_coverage_absence(request, observations))
    linked.extend(_covered_absences(linked, observations, request.audit_at))
    if not linked:
        _DIAGNOSTICS[request.case_id] = {
            "authorized": True, "linked_resources": [], "unresolved_links": [request.email],
            "conflicting_stores": {},
        }
        return "NOT_APPLICABLE", []
    resources = _state_at(linked, request.audit_at)
    # Lookup exports are snapshots of one logical primary profile.  A newer
    # lookup supersedes a stale probe for a different account resource.
    profile_resources = [resource for resource in resources if resource.observation.category == "USER_PROFILE"]
    if len({resource.observation.resource_id for resource in profile_resources}) > 1:
        current_profile = max(profile_resources, key=lambda resource: (
            resource.observation.observed_at, resource.observation.evidence_id,
        )).observation.resource_id
        resources = [
            resource for resource in resources
            if resource.observation.category != "USER_PROFILE"
            or resource.observation.resource_id == current_profile
        ]
    if not resources and linked:
        # Keep an unresolved activity link visible rather than emitting an
        # invalid empty authorized audit. Its uncertainty remains diagnostic.
        base = max(linked, key=lambda obs: (obs.observed_at, obs.evidence_id))
        inferred = "ACTIVE" if base.category == "DATA_FLOW" else "RESTORABLE" if base.category == "BACKUP_ARCHIVE" else "PRESENT"
        fallback = Observation(base.evidence_id, base.observed_at, base.system_id, base.store,
                               base.resource_id, inferred, base.category, base.identifiers, base.attrs)
        resources = [ResourceState(fallback, inferred, ())]
    findings: list[Step] = []
    remediation: list[Step] = []
    verification: list[Step] = []
    conflicts: dict[str, tuple[str, ...]] = {}
    for resource in resources:
        finding, repair, verify = _operations(resource)
        obs = resource.observation
        if resource.conflicting_stores: conflicts[obs.resource_id] = resource.conflicting_stores
        if finding: findings.append(Step(obs.system_id, obs.resource_id, finding, obs.evidence_id))
        if repair: remediation.append(Step(obs.system_id, obs.resource_id, repair))
        if verify: verification.append(Step(obs.system_id, obs.resource_id, verify, obs.evidence_id))
    incomplete = bool(findings)
    if incomplete and primary_account and not any(
        resource.observation.resource_id == primary_account for resource in resources
    ):
        verification.append(Step("account_service", primary_account, "VERIFY_RECORD_ABSENT"))
    status = "INCOMPLETE" if incomplete else "COMPLETE"
    if incomplete:
        # Verification describes future work for the entire incomplete case.
        verification = [Step(step.system_id, step.resource_id, step.operation) for step in verification]
        steps = order_steps(findings + remediation + verification)
    else:
        # A compliant final state must cite the observation proving it.
        steps = order_steps(verification)
    _DIAGNOSTICS[request.case_id] = {
        "authorized": True,
        "linked_resources": sorted({obs.resource_id for obs in linked}),
        "unresolved_links": [] if linked else [request.email],
        "unresolved_primary_account": list(primary_candidates) if primary_candidates and not primary_account else [],
        "resolved_primary_account": primary_account,
        "conflicting_stores": conflicts,
    }
    return status, steps
