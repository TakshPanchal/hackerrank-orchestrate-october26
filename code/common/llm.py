"""Thin LLM client over the Claude Code CLI in headless mode (`claude -p`).

Why the CLI: it is the provider available on the development machine and it
reports exact per-model token usage and cost for every call. Global settings,
MCP servers, skills and CLAUDE.md files are disabled so each call only carries
the prompt we send.

Every call is appended to a JSONL usage ledger; results can be cached on disk
keyed by the full request so reruns are deterministic and free.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

CLAUDE_BIN = os.environ.get("CLAUDE_BIN", "claude")


@dataclass
class Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    @classmethod
    def from_model_usage(cls, model: str, raw: dict) -> "Usage":
        return cls(
            model=model,
            input_tokens=int(raw.get("inputTokens", 0))
            + int(raw.get("cacheReadInputTokens", 0))
            + int(raw.get("cacheCreationInputTokens", 0)),
            output_tokens=int(raw.get("outputTokens", 0)),
            cost_usd=float(raw.get("costUSD", 0.0)),
        )


@dataclass
class LLMResult:
    text: str
    structured: object | None
    usage: list[Usage] = field(default_factory=list)
    num_turns: int = 0
    cached: bool = False


class LLMError(RuntimeError):
    pass


class ClaudeCLI:
    def __init__(self, ledger: Path, cache_dir: Path | None = None, purpose: str = "") -> None:
        self.ledger = ledger
        self.cache_dir = cache_dir
        self.purpose = purpose
        ledger.parent.mkdir(parents=True, exist_ok=True)
        if cache_dir:
            cache_dir.mkdir(parents=True, exist_ok=True)

    def complete(
        self,
        prompt: str,
        *,
        system: str,
        model: str = "haiku",
        json_schema: dict | None = None,
        tools: list[str] | None = None,
        allowed_tools: list[str] | None = None,
        cwd: Path | None = None,
        add_dirs: list[Path] | None = None,
        max_budget_usd: float | None = None,
        label: str = "",
        timeout: int = 900,
        retries: int = 2,
    ) -> LLMResult:
        request = {
            "prompt": prompt, "system": system, "model": model, "schema": json_schema,
            "tools": tools, "allowed_tools": allowed_tools,
        }
        key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        cache_file = self.cache_dir / f"{key}.json" if self.cache_dir else None
        if cache_file and cache_file.exists():
            stored = json.loads(cache_file.read_text(encoding="utf-8"))
            result = LLMResult(stored["text"], stored["structured"],
                               [Usage(**u) for u in stored["usage"]], stored["num_turns"], cached=True)
            self._record(
                LLMResult(result.text, result.structured, [Usage(model=item.model) for item in result.usage],
                          result.num_turns, cached=True),
                label,
                0.0,
            )
            return result

        command = [
            CLAUDE_BIN, "-p", "--output-format", "json", "--model", model,
            "--system-prompt", system, "--strict-mcp-config", "--setting-sources", "",
            "--disable-slash-commands", "--no-session-persistence",
            "--tools", ",".join(tools) if tools else "",
        ]
        if allowed_tools:
            command += ["--allowedTools", ",".join(allowed_tools)]
        for directory in add_dirs or []:
            command += ["--add-dir", str(directory)]
        if json_schema is not None:
            command += ["--json-schema", json.dumps(json_schema)]
        if max_budget_usd is not None:
            command += ["--max-budget-usd", str(max_budget_usd)]

        last_error = ""
        for attempt in range(retries + 1):
            started = time.monotonic()
            proc = subprocess.run(command, input=prompt, capture_output=True, text=True,
                                  cwd=cwd, timeout=timeout)
            elapsed = time.monotonic() - started
            try:
                payload = json.loads(proc.stdout)
            except json.JSONDecodeError:
                last_error = (proc.stderr or proc.stdout)[-800:]
                continue
            usage = [Usage.from_model_usage(m, raw) for m, raw in sorted(payload.get("modelUsage", {}).items())]
            if payload.get("is_error") or payload.get("subtype") != "success":
                last_error = str(payload.get("result") or payload.get("subtype"))[:800]
                # Failed attempts still cost tokens; record them honestly.
                self._record(LLMResult("", None, usage, payload.get("num_turns", 0)), f"{label} (failed)", elapsed)
                continue
            result = LLMResult(payload.get("result", ""), payload.get("structured_output"),
                               usage, payload.get("num_turns", 0))
            self._record(result, label, elapsed)
            if cache_file:
                cache_file.write_text(json.dumps({
                    "text": result.text, "structured": result.structured,
                    "usage": [u.__dict__ for u in usage], "num_turns": result.num_turns,
                }, ensure_ascii=False, indent=1), encoding="utf-8")
            return result
        raise LLMError(f"claude CLI failed after {retries + 1} attempts: {last_error}")

    def _record(self, result: LLMResult, label: str, elapsed: float) -> None:
        with open(self.ledger, "a", encoding="utf-8") as handle:
            for usage in result.usage or [Usage(model="unknown")]:
                handle.write(json.dumps({
                    "purpose": self.purpose, "label": label, "cached": result.cached,
                    "model": usage.model, "input_tokens": usage.input_tokens,
                    "output_tokens": usage.output_tokens, "cost_usd": usage.cost_usd,
                    "turns": result.num_turns, "seconds": round(elapsed, 2),
                }) + "\n")


def summarize_ledger(ledger: Path, requests: int) -> str:
    """Markdown per-model and overall usage table for usage_report.md.

    Cached rows are marked separately and contribute no newly spent tokens or cost.
    """
    rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    by_model: dict[str, dict[str, float]] = {}
    for row in rows:
        agg = by_model.setdefault(row["model"], {"calls": 0, "cached": 0, "in": 0, "out": 0, "cost": 0.0})
        agg["calls"] += 1
        agg["cached"] += bool(row["cached"])
        agg["in"] += row["input_tokens"]
        agg["out"] += row["output_tokens"]
        agg["cost"] += row["cost_usd"]
    total = {k: sum(m[k] for m in by_model.values()) for k in ("calls", "cached", "in", "out", "cost")}
    lines = [
        "| Model | Calls | Served from cache | Input tokens | Output tokens | Total tokens | Avg tokens / request | Cost (USD) | Cost / request (USD) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, agg in sorted(by_model.items()) + [("**Overall**", total)]:
        tokens = agg["in"] + agg["out"]
        lines.append(
            f"| {name} | {agg['calls']:.0f} | {agg['cached']:.0f} | {agg['in']:,.0f} | {agg['out']:,.0f} | "
            f"{tokens:,.0f} | {tokens / requests:,.1f} | {agg['cost']:.4f} | {agg['cost'] / requests:.5f} |"
        )
    return "\n".join(lines)
