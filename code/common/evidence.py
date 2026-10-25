"""Load evidence files listed in evidence_files.csv as text or SQLite tables."""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .dataset import load_manifest
from .paths import DATASET_DIR


@dataclass(frozen=True)
class EvidenceFile:
    file_id: str
    path: Path
    origin: str
    captured_at: str

    @property
    def kind(self) -> str:
        return self.path.suffix.lstrip(".").lower()

    def visible_at(self, audit_at: str) -> bool:
        """Evidence captured after the audit cutoff must not influence the case."""
        return self.captured_at <= audit_at


@lru_cache(maxsize=None)
def evidence_files() -> tuple[EvidenceFile, ...]:
    return tuple(
        EvidenceFile(row["file_id"], DATASET_DIR / row["file_path"], row["origin"], row["captured_at"])
        for row in load_manifest()
    )


@lru_cache(maxsize=None)
def evidence_by_id() -> dict[str, EvidenceFile]:
    return {item.file_id: item for item in evidence_files()}


@lru_cache(maxsize=None)
def evidence_text(file_id: str) -> str | None:
    """Plain text for text-like evidence and PDFs; None for images."""
    item = evidence_by_id()[file_id]
    if item.kind == "pdf":
        if shutil.which("pdftotext") is None:
            raise RuntimeError("pdftotext (poppler) is required to read PDF evidence")
        result = subprocess.run(
            ["pdftotext", "-layout", str(item.path), "-"], capture_output=True, text=True, check=True
        )
        return result.stdout
    if item.kind in {"png", "jpg", "jpeg"}:
        return None
    return item.path.read_text(encoding="utf-8", errors="replace")


@lru_cache(maxsize=None)
def sql_tables(file_id: str) -> dict[str, list[dict[str, object]]]:
    """Execute a SQL snapshot in memory and return every table as row dicts.

    Each table is a distinct physical store (primary, regional, reporting,
    failover replica); callers must keep that distinction.
    """
    item = evidence_by_id()[file_id]
    if item.kind != "sql":
        raise ValueError(f"{file_id} is not a SQL snapshot")
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript(item.path.read_text(encoding="utf-8"))
        names = [r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {name: [dict(row) for row in connection.execute(f'SELECT * FROM "{name}"')] for name in names}
    finally:
        connection.close()
