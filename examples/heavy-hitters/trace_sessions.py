# SPDX-License-Identifier: Apache-2.0
# Code authors: Vijay and Codex
"""Session token attribution using the released weighted frequent-items sketch."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from llm_sketchkit import (
    SESSION_V1,
    Secret,
    canonicalize_text_v1,
    frequentitems,
    hash64,
)

REVISION = "42610fc7e9449cde53d41a7aaf43660ae7856214"
TRACE_SHA256 = "a9f3345b964f7d9f8b1445f83995fc4b5994f183131b0a108cd21b15cc78f627"
DATASET = "https://huggingface.co/datasets/semianalysisai/cc-traces-weka-061526"
# Public demo key: reproducible aliases, not a privacy boundary.
DEMO_KEY = Secret(b"sketchkit-public-session-evidence-2026-11-30")


def requests(session: dict[str, Any]) -> Iterator[tuple[dict[str, Any], bool]]:
    """Count physical requests, attributing subagents to their parent session."""
    rows = session.get("requests")
    if not isinstance(rows, list):
        raise ValueError("missing request list")
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid request")
        if row.get("type") == "subagent":
            inner = row.get("requests")
            if not isinstance(inner, list):
                raise ValueError("missing subagent requests")
            for child in inner:
                if (
                    not isinstance(child, dict)
                    or "requests" in child
                    or child.get("type") == "subagent"
                ):
                    raise ValueError("invalid nested request")
                yield child, True
        else:
            if "requests" in row:
                raise ValueError("unexpected nested requests")
            yield row, False


def count(row: dict[str, Any], field: str) -> int:
    value = row.get(field)
    if type(value) is not int or not 0 <= value <= (1 << 63) - 1:
        raise ValueError("missing or invalid token count")
    return value


def session_key(session: dict[str, Any], owners: dict[int, bytes]) -> int:
    identity = session.get("id")
    if not isinstance(identity, str) or not identity.strip():
        raise ValueError("missing session identity")
    canonical = canonicalize_text_v1(identity)
    key = hash64(DEMO_KEY, SESSION_V1, canonical)
    if key in owners:
        raise ValueError("duplicate or colliding session identity")
    owners[key] = canonical
    return key


def checked_rows(
    sketch: frequentitems.Sketch, truth: Counter[int]
) -> list[dict[str, Any]]:
    tracked = {item.hash for item in sketch.items()}
    rows = []
    for rank, key in enumerate(sorted(truth, key=lambda k: (-truth[k], k)), 1):
        lower, upper = sketch.lower_bound_hash(key), sketch.upper_bound_hash(key)
        if not lower <= truth[key] <= upper:
            raise ValueError("exact truth outside sketch interval")
        rows.append({
            "session": f"session-{key:016x}", "exact_rank": rank,
            "exact_tokens": truth[key], "tracked": key in tracked,
            "estimate": sketch.estimate_hash(key) if key in tracked else None,
            "lower_bound": lower, "upper_bound": upper,
        })
    return rows


def analyze(
    path: Path, expected_sha256: str, top: int = 20
) -> tuple[dict[str, Any], bytes]:
    if top < 1:
        raise ValueError("top must be positive")
    sketch = frequentitems.Sketch("micro", domain=SESSION_V1)
    truth: Counter[int] = Counter()
    totals: Counter[str] = Counter()
    owners: dict[int, bytes] = {}
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for line in source:
            digest.update(line)
            session = json.loads(line)
            if not isinstance(session, dict):
                raise ValueError("invalid session")
            key = session_key(session, owners)
            truth[key] = 0
            for row, subagent in requests(session):
                input_tokens, output_tokens = count(row, "in"), count(row, "out")
                weight = input_tokens + output_tokens
                sketch.add_hash(key, weight)
                truth[key] += weight
                totals["input_tokens"] += input_tokens
                totals["output_tokens"] += output_tokens
                totals["subagent_requests" if subagent else "main_requests"] += 1
    if digest.hexdigest() != expected_sha256:
        raise ValueError("trace SHA-256 mismatch")
    if not truth:
        raise ValueError("empty trace")
    if sketch.total_weight() != sum(truth.values()):
        raise ValueError("sketch total mismatch")
    encoded = sketch.marshal_binary()
    restored = frequentitems.Sketch.parse(encoded)
    rows = checked_rows(sketch, truth)
    if checked_rows(restored, truth) != rows or restored.marshal_binary() != encoded:
        raise ValueError("sketch roundtrip mismatch")
    by_alias = {row["session"]: row for row in rows}
    ranked = sketch.frequent_items(frequentitems.NO_FALSE_NEGATIVES)
    report = {
        "schema": 1, "dataset": DATASET, "revision": REVISION,
        "trace_sha256": digest.hexdigest(), "license": "Apache-2.0",
        "metric": "trace in + out; in is block-derived, not billed tokens",
        "attribution": "parent session, including each subagent request once",
        "aliasing": "public demo HMAC key; no privacy claim",
        "profile": "micro", "capacity": sketch.map_size(),
        "sessions": len(truth), "tracked_sessions": len(sketch),
        "main_requests": totals["main_requests"],
        "subagent_requests": totals["subagent_requests"],
        "physical_requests": totals["main_requests"] + totals["subagent_requests"],
        "input_tokens": totals["input_tokens"],
        "output_tokens": totals["output_tokens"],
        "total_tokens": sketch.total_weight(), "max_error": sketch.max_error(),
        "sketch_bytes": len(encoded), "bounds_checked": len(rows),
        "top_by_sketch": [by_alias[f"session-{i.hash:016x}"] for i in ranked[:top]],
        "top_by_truth": rows[:top], "all_sessions_by_truth": rows,
        "top_limit": top,
        "query_note": "Query-mode guarantee covers the full query, not a top-k slice.",
    }
    return report, encoded


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    version = importlib.metadata.version("llm-sketchkit")
    if version != "0.4.0":
        parser.error("this evidence run requires released llm-sketchkit 0.4.0")
    report, encoded = analyze(args.trace, TRACE_SHA256)
    environment = {
        "python": platform.python_version(), "system": platform.system(),
        "release": platform.release(), "machine": platform.machine(),
        "processor": platform.processor(), "llm_sketchkit": version,
        "protobuf": importlib.metadata.version("protobuf"),
    }
    files = {
        "REPORT.json": json_bytes(report), "sketch.bin": encoded,
        "ENVIRONMENT.json": json_bytes(environment),
        "trace_sessions.py": Path(__file__).read_bytes(),
        "README.md": Path(__file__).with_name("README.md").read_bytes(),
    }
    args.out.mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        (args.out / name).write_bytes(data)
    manifest = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n"
        for name, data in sorted(files.items())
    )
    (args.out / "SHA256SUMS").write_text(manifest)
    print(
        f"{report['sessions']} sessions; {report['total_tokens']} tokens; "
        f"{report['bounds_checked']} intervals checked; "
        f"max error {report['max_error']}"
    )


if __name__ == "__main__":
    main()
