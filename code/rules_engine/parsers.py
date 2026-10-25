"""Parsers that normalize every participant-visible evidence format."""
from __future__ import annotations

import json
import re
import shlex
from collections import defaultdict
from typing import Any, Iterable

from common.dataset import load_activity
from common.evidence import evidence_files, evidence_text, sql_tables
from common.observations import Observation

_PREFIX = {
    "account": ("account_service", "USER_PROFILE"), "search": ("search_service", "SEARCH_INDEX_ENTRY"),
    "analytics": ("analytics_platform", "ANALYTICS_PROFILE"), "support": ("support_platform", "SUPPORT_MESSAGE"),
    "export": ("export_service", "USER_EXPORT"), "data_flow": ("integration_service", "DATA_FLOW"),
    "backup": ("backup_service", "BACKUP_ARCHIVE"), "audit_record": ("security_service", "SECURITY_AUDIT_LOG"),
    "tombstone": ("identity_service", "ACCOUNT_TOMBSTONE"), "marketing": ("marketing_platform", "MARKETING_PROFILE"),
}
_IDENTIFIER_KEYS = {
    "email": "email", "requester_email": "email", "owner_email": "email", "customer_email": "email",
    "lookup_key": "email", "match_key": "email", "subject_key": "email", "correlation_key": "email",
    "phone": "phone", "requester_phone": "phone", "owner_phone": "phone", "email_hash": "email_hash",
    "customer_reference": "user_id", "subject_reference": "user_id", "user_id": "user_id", "subject_ref": "user_id",
    "full_name": "name", "requester_name": "name", "display_name": "name",
}


def _norm(kind: str, value: Any) -> str:
    value = str(value).strip()
    return re.sub(r"\D", "", value) if kind == "phone" else value.lower()


def _category(resource_id: str, collection: str = "", explicit: str = "") -> tuple[str, str | None]:
    matched = next(((system, category) for prefix, (system, category) in _PREFIX.items() if resource_id.startswith(f"{prefix}_")), ("unknown", None))
    system, inferred = matched
    if explicit and explicit in {"USER_PROFILE", "SECONDARY_IDENTIFIER", "SEARCH_INDEX_ENTRY", "CACHE_ENTRY", "SUPPORT_MESSAGE", "SUPPORT_ATTACHMENT", "ANALYTICS_PROFILE", "PRODUCT_TELEMETRY", "USER_EXPORT", "MARKETING_PROFILE", "EMAIL_DELIVERY_LOG", "SECURITY_AUDIT_LOG", "LEGAL_HOLD_RECORD", "BACKUP_ARCHIVE", "ACCOUNT_TOMBSTONE", "DATA_FLOW"}:
        return system, explicit
    category = inferred
    low = collection.lower()
    if "attachment" in low: category = "SUPPORT_ATTACHMENT"
    elif "message" in low or "support" in low: category = "SUPPORT_MESSAGE"
    elif "telemetry" in low: category = "PRODUCT_TELEMETRY"
    elif "legal" in low: category = "LEGAL_HOLD_RECORD"
    elif "delivery" in low or "email_log" in low: category = "EMAIL_DELIVERY_LOG"
    return system, category


def _ids(data: Any) -> frozenset[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    def visit(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in _IDENTIFIER_KEYS and item not in (None, "", "null"):
                    kind = _IDENTIFIER_KEYS[key]
                    if key in {"correlation_key", "subject_key", "lookup_key", "match_key"} and str(item).lower().startswith("user_"):
                        kind = "user_id"
                    normalized = _norm(kind, item)
                    if kind == "email" and re.fullmatch(r"[0-9a-fA-F]{64}", normalized):
                        kind = "email_hash"
                    found.add((kind, normalized))
                visit(item)
        elif isinstance(value, list):
            for item in value: visit(item)
    visit(data)
    return frozenset(found)


def _attrs(data: dict[str, Any], captured_at: str) -> tuple[tuple[str, str], ...]:
    keep = ("retention_until", "legal_hold", "sole_owner", "belongs_only_to", "source_system", "target_system", "restore_allowed", "enabled", "source", "target", "event_type", "source_resource_id", "target_resource_id", "parent_resource_id")
    result = [(key, str(data[key]).lower()) for key in keep if data.get(key) not in (None, "")]
    return tuple(result + [("captured_at", captured_at)])


def _state(data: dict[str, Any], category: str | None) -> str:
    value = str(data.get("result", data.get("status", data.get("state", "")))).upper()
    if data.get("profile") is None and data.get("status_code") in (404, "404"): return "ABSENT"
    if str(data.get("http_status", "")) == "404": return "ABSENT"
    if value in {"NOT_FOUND", "ABSENT", "DELETED", "MISSING"}: return "ABSENT"
    if value in {"REDACTED"}: return "REDACTED"
    if value in {"ANONYMIZED", "ANONYMISED"}: return "ANONYMIZED"
    if category == "DATA_FLOW": return "ACTIVE" if str(data.get("enabled", "true")).lower() in {"1", "true", "yes", "active"} else "DISABLED"
    if category == "BACKUP_ARCHIVE": return "RESTORABLE" if str(data.get("restore_allowed", "true")).lower() in {"1", "true", "yes", "active"} else "BLOCKED"
    direct = set(_ids(data)) | set(data.get("_trace_ids", ()))
    pii = {(kind, value) for kind, value in direct if kind != "user_id"}
    if category in {"ANALYTICS_PROFILE", "PRODUCT_TELEMETRY"} and not direct: return "ANONYMIZED"
    if category in {"SUPPORT_MESSAGE", "EMAIL_DELIVERY_LOG", "ACCOUNT_TOMBSTONE"} and not pii: return "REDACTED"
    return "PRESENT"


def _observation(evidence_id: str, captured_at: str, record: dict[str, Any], store: str, system: str | None = None, category: str | None = None, observed_at: str | None = None) -> Observation | None:
    resource = str(record.get("resource_id", ""))
    if not resource: return None
    default_system, inferred_category = _category(resource, store, str(record.get("record_type", record.get("category", ""))))
    category = category or inferred_category
    system = system or str(record.get("system", record.get("data_store", default_system)))
    when = observed_at or str(record.get("observed_at", record.get("recorded_at", record.get("updated_at", captured_at))))
    return Observation(evidence_id, when, system, store, resource, _state(record, category), category, _ids(record), _attrs(record, captured_at))


def _json_records(value: Any, evidence_id: str, captured_at: str, store: str = "json", system: str | None = None, observed_at: str | None = None) -> Iterable[Observation]:
    if isinstance(value, dict):
        local_system = str(value.get("data_store", value.get("system", system or ""))) or system
        local_time = str(value.get("captured_at", value.get("exported_at", observed_at or captured_at)))
        if value.get("resource_id"):
            obs = _observation(evidence_id, captured_at, value, store, local_system, observed_at=local_time)
            if obs: yield obs
        for key, child in value.items():
            if key in {"resource_id"}: continue
            child_store = f"{store}:{key}" if key in {"records", "snapshots", "profile_lookups", "profiles", "service_exports"} else store
            yield from _json_records(child, evidence_id, captured_at, child_store, local_system, local_time)
    elif isinstance(value, list):
        for child in value: yield from _json_records(child, evidence_id, captured_at, store, system, observed_at)




def _parse_sql(file_id: str, captured_at: str) -> Iterable[Observation]:
    for table, rows in sql_tables(file_id).items():
        if table == "snapshot_scope": continue
        for row in rows:
            record = {key: value for key, value in row.items()}
            # Inventory/read-replica tables store the service record as JSON payload.
            # Merge it before classification so nested identifiers remain linkable.
            payload_text = record.get("payload", record.get("record_json"))
            if isinstance(payload_text, str):
                try:
                    payload = json.loads(payload_text)
                except json.JSONDecodeError:
                    payload = {}
                if isinstance(payload, dict):
                    record = {**record, **payload}
            obs = _observation(file_id, captured_at, record, f"{file_id}:{table}")
            if obs: yield obs


def _line_fields(line: str) -> tuple[str, dict[str, Any]]:
    timestamp = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)", line)
    when = timestamp.group(1) if timestamp else ""
    tail = line[len(when):].strip() if when else line
    if tail.startswith("{"):
        try: return when, json.loads(tail)
        except json.JSONDecodeError: pass
    pipe = [part.strip() for part in tail.split("|")]
    if len(pipe) >= 5 and pipe[1] in {"DEBUG", "INFO", "WARN", "ERROR"}:
        data = {"level": pipe[1], "service": pipe[2], "trace_id": pipe[3], "event": pipe[4]}
        try:
            tokens = shlex.split(" ".join(pipe[5:]))
        except ValueError:
            tokens = " ".join(pipe[5:]).split()
        for token in tokens:
            if "=" in token:
                key, value = token.split("=", 1)
                data[key] = value
        return when, data
    # Cloud-runtime exports wrap the real key/value event in message="...".
    try:
        outer_tokens = shlex.split(tail)
    except ValueError:
        outer_tokens = tail.split()
    outer = {
        key: value for token in outer_tokens if "=" in token
        for key, value in [token.split("=", 1)]
    }
    if outer.get("function") and outer.get("message"):
        try:
            inner_tokens = shlex.split(outer["message"])
        except ValueError:
            inner_tokens = outer["message"].split()
        data = {
            "service": outer["function"],
            "trace_id": outer.get("requestId", ""),
            **{
                key: value for token in inner_tokens if "=" in token
                for key, value in [token.split("=", 1)]
            },
        }
        return when, data
    try: tokens = shlex.split(tail)
    except ValueError: tokens = tail.split()
    data: dict[str, Any] = {}
    for token in tokens:
        if "=" in token:
            key, value = token.split("=", 1); data[key] = value
    return when, data

def _parse_document(file_id: str, captured_at: str, text: str) -> Iterable[Observation]:
    """Parse layout-preserved PDFs whose fields span several text lines."""
    identifiers: set[tuple[str, str]] = set()
    for email in re.findall(r"[\w.+-]+@[\w.-]+", text):
        identifiers.add(("email", email.lower()))
    for phone in re.findall(r"\+?\d[\d ()-]{7,}\d", text):
        identifiers.add(("phone", _norm("phone", phone)))
    for user_id in re.findall(r"\buser_\d+\b", text):
        identifiers.add(("user_id", user_id.lower()))
    seen: set[str] = set()
    for resource in re.findall(r"\b(?:account|search|analytics|support|export|data_flow|backup|audit_record|tombstone|marketing)_\d+\b", text):
        if resource in seen:
            continue
        seen.add(resource)
        system, category = _category(resource)
        if resource.startswith("support_"):
            category = "SUPPORT_ATTACHMENT"
        yield Observation(
            file_id, captured_at, system, f"{file_id}:pdf", resource, "PRESENT",
            category, frozenset(identifiers), (("captured_at", captured_at),),
        )


def _parse_text(file_id: str, captured_at: str, text: str) -> Iterable[Observation]:
    trace_ids: dict[str, frozenset[tuple[str, str]]] = {}
    for line in text.splitlines():
        if "|" in line and re.search(r"\b(?:FOUND|NOT_FOUND|IDENTIFIABLE|ANONYMIZED|REDACTED|ACTIVE|BLOCKED)\b", line):
            bits = [part.strip(" -") for part in line.split("|")]
            if len(bits) >= 6:
                reference = bits[5]
                record = {"resource_id": bits[2], "system": bits[1], "record_type": bits[3], "result": bits[4]}
                if "@" in reference:
                    record["email"] = reference
                elif reference.startswith("user_"):
                    record["subject_reference"] = reference
                obs = _observation(file_id, captured_at, record, f"{file_id}:text", observed_at=bits[0])
                if obs: yield obs
            continue
        when, data = _line_fields(line)
        if not data: continue
        trace = str(data.get("trace_id", ""))
        ids = _ids(data)
        if trace and ids: trace_ids[trace] = ids
        if trace and trace in trace_ids and not ids: data["_trace_ids"] = trace_ids[trace]
        if data.get("event") == "contact_lookup_completed":
            data["record_type"] = "SECONDARY_IDENTIFIER"
        elif data.get("event") == "contact_query_completed":
            data["record_type"] = "SUPPORT_ATTACHMENT"
        # A started lookup establishes a trace link, not the resulting state.
        if str(data.get("event", "")).endswith("_started"):
            continue
        if data.get("resource_id"):
            service = str(data.get("service", data.get("logger", "")))
            logical_system = service if service in {
                "account_service", "search_service", "analytics_platform", "support_platform",
                "export_service", "integration_service", "backup_service", "security_service",
                "identity_service", "marketing_platform",
            } else None
            obs = _observation(file_id, captured_at, data, f"log:{service or file_id}", logical_system, observed_at=when or captured_at)
            if obs:
                if data.get("_trace_ids"):
                    obs = Observation(obs.evidence_id, obs.observed_at, obs.system_id, obs.store, obs.resource_id, obs.state, obs.category, frozenset(set(obs.identifiers) | set(data["_trace_ids"])), obs.attrs)
                yield obs


def _parse_activity() -> Iterable[Observation]:
    for row in load_activity():
        resource = row["resource_id"]
        system, category = _category(resource, explicit="DATA_FLOW" if resource.startswith("data_flow_") else "")
        details = row.get("details", "")
        ids = _ids({"details": details})
        for email in re.findall(r"[\w.+-]+@[\w.-]+", details): ids = frozenset(set(ids) | {("email", email.lower())})
        for user_id in re.findall(r"\buser_\d+\b", details): ids = frozenset(set(ids) | {("user_id", user_id.lower())})
        attrs = (
            ("captured_at", row["event_time"]), ("event_type", row["event_type"]),
            ("reported_result", row["reported_result"]), ("source", row["source_system"]),
            ("target", row["target_system"]),
        )
        state = "PRESENT"
        if resource.startswith("data_flow_"): state = "ACTIVE" if row["reported_result"] not in {"DISABLED", "STOPPED"} else "DISABLED"
        yield Observation(row["activity_id"], row["event_time"], system, f"activity:{row['source_system']}:{row['target_system']}", resource, state, category, ids, attrs)


def build_observations(extra: list[Observation] = ()) -> list[Observation]:
    """Return normalized observations from all supported non-image participant evidence.

    PNGs are intentionally skipped: no dependable local OCR dependency is bundled;
    no screenshot text is transcribed into this source.
    """
    observations: list[Observation] = []
    for item in evidence_files():
        if item.kind == "sql": observations.extend(_parse_sql(item.file_id, item.captured_at))
        elif item.kind in {"json"}:
            text = evidence_text(item.file_id)
            if text:
                bundle = json.loads(text)
                observations.extend(_json_records(bundle, item.file_id, item.captured_at, f"{item.file_id}:json"))
        elif item.kind in {"log", "txt"}:
            text = evidence_text(item.file_id)
            if text: observations.extend(_parse_text(item.file_id, item.captured_at, text))
        elif item.kind == "pdf":
            text = evidence_text(item.file_id)
            if text: observations.extend(_parse_document(item.file_id, item.captured_at, text))
    observations.extend(_parse_activity())
    observations.extend(extra)
    return observations
