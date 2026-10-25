"""Typed loaders for the participant-facing CSV files and identity resolution."""

from __future__ import annotations

import csv
import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .paths import DATASET_DIR


def read_csv(name: str, base: Path = DATASET_DIR) -> list[dict[str, str]]:
    with open(base / name, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@dataclass(frozen=True)
class Request:
    case_id: str
    email: str
    requested_at: str
    reported_status: str
    reported_at: str
    audit_at: str
    request_text: str


def load_requests(sample: bool = False) -> list[Request]:
    name = "sample_deletion_requests.csv" if sample else "deletion_requests.csv"
    return [Request(**row) for row in read_csv(name)]


@lru_cache(maxsize=None)
def load_rules() -> tuple[dict[str, str], ...]:
    return tuple(read_csv("deletion_rules.csv"))


@lru_cache(maxsize=None)
def load_activity() -> tuple[dict[str, str], ...]:
    return tuple(read_csv("system_activity.csv"))


@lru_cache(maxsize=None)
def load_manifest() -> tuple[dict[str, str], ...]:
    return tuple(read_csv("evidence_files.csv"))


def email_hash(email: str) -> str:
    """Dataset convention: sha256 of the lower-cased, trimmed email."""
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()


def phone_digits(phone: str) -> str:
    return re.sub(r"\D", "", phone or "")


@dataclass
class Identifier:
    kind: str  # email | phone | email_hash | name | user_id
    value: str  # normalized: lower email, digits-only phone, lower hash
    source: str  # "current" or the audit_id that recorded it
    valid_from: str | None = None
    valid_to: str | None = None


@dataclass
class Identity:
    user_id: str
    name: str
    identifiers: list[Identifier] = field(default_factory=list)

    def values(self, kind: str) -> set[str]:
        return {ident.value for ident in self.identifiers if ident.kind == kind}

    def source_of(self, kind: str, value: str) -> str | None:
        for ident in self.identifiers:
            if ident.kind == kind and ident.value == value:
                return ident.source
        return None


def _normalize(kind: str, value: str) -> str:
    if kind == "phone":
        return phone_digits(value)
    return value.strip().lower()


class IdentityIndex:
    """Current snapshot plus audit history, keyed by every normalized identifier."""

    def __init__(self) -> None:
        self.identities: dict[str, Identity] = {}
        self._lookup: dict[tuple[str, str], set[str]] = defaultdict(set)
        audit_by_user: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in read_csv("user_audit_log.csv"):
            audit_by_user[row["user_id"]].append(row)
        for row in read_csv("user_identities.csv"):
            uid = row["user_id"]
            identity = Identity(uid, row["name"])
            identity.identifiers.append(Identifier("user_id", uid, "current"))
            identity.identifiers.append(Identifier("name", _normalize("name", row["name"]), "current"))
            for kind in ("email", "phone", "email_hash"):
                if row[kind]:
                    identity.identifiers.append(
                        Identifier(kind, _normalize(kind, row[kind]), "current", valid_from=row["updated_at"])
                    )
            for change in sorted(audit_by_user.get(uid, []), key=lambda r: r["event_time"]):
                kind = change["field_name"]
                if change["old_value"]:
                    identity.identifiers.append(
                        Identifier(kind, _normalize(kind, change["old_value"]), change["audit_id"],
                                   valid_to=change["event_time"])
                    )
                if change["new_value"]:
                    identity.identifiers.append(
                        Identifier(kind, _normalize(kind, change["new_value"]), change["audit_id"],
                                   valid_from=change["event_time"])
                    )
            # Historical emails imply historical hashes even when the hash change was not logged.
            for ident in list(identity.identifiers):
                if ident.kind == "email":
                    hashed = email_hash(ident.value)
                    if hashed not in identity.values("email_hash"):
                        identity.identifiers.append(Identifier("email_hash", hashed, ident.source))
            self.identities[uid] = identity
            for ident in identity.identifiers:
                self._lookup[(ident.kind, ident.value)].add(uid)

    def users_for(self, kind: str, value: str) -> set[str]:
        return set(self._lookup.get((kind, _normalize(kind, value)), set()))

    def resolve_email(self, email: str) -> str | None:
        users = self.users_for("email", email)
        return next(iter(users)) if len(users) == 1 else None

    def __getitem__(self, user_id: str) -> Identity:
        return self.identities[user_id]


@lru_cache(maxsize=None)
def identity_index() -> IdentityIndex:
    return IdentityIndex()
