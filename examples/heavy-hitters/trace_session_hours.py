# SPDX-License-Identifier: Apache-2.0
# Code authors: Vijay and Codex
"""Session-hour token attribution with released frequent-items bounds."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import trace_sessions as sessions
from llm_sketchkit import SESSION_V1, Secret, frequentitems, hash64

DEMO_KEY = Secret(b"sketchkit-public-session-hour-evidence-2026-11-30")
THRESHOLD_DENOMINATOR = 100


def trace_hour(row: dict[str, Any]) -> int:
    """Floor recorded seconds exactly, without a floating-point boundary round."""
    value = row.get("t")
    if type(value) is int:
        numerator, denominator = value, 1
    elif isinstance(value, Decimal) and value.is_finite():
        numerator, denominator = value.as_integer_ratio()
    else:
        raise ValueError("missing or invalid request time")
    if numerator < 0:
        raise ValueError("negative request time")
    return numerator // (3600 * denominator)


def hour_key(parent: int, hour: int, owners: dict[int, tuple[int, int]]) -> int:
    identity = (parent, hour)
    canonical = json.dumps(
        ["session-hour", f"session-{parent:016x}", hour], separators=(",", ":")
    ).encode()
    key = hash64(DEMO_KEY, SESSION_V1, canonical)
    if key in owners and owners[key] != identity:
        raise ValueError("colliding session-hour identity")
    owners[key] = identity
    return key


def checked_rows(
    sketch: frequentitems.Sketch,
    truth: Counter[int],
    owners: dict[int, tuple[int, int]],
) -> list[dict[str, Any]]:
    total = sketch.total_weight()
    rows = sessions.checked_rows(sketch, truth)
    for row in rows:
        key = int(row.pop("session").removeprefix("session-"), 16)
        parent, hour = owners[key]
        row["session"] = f"session-{parent:016x}"
        row["trace_hour"] = hour
        row["session_hour"] = f"session-{parent:016x}/hour-{hour}"
        row["interval_width"] = row["upper_bound"] - row["lower_bound"]
        if row["interval_width"] * sketch.map_size() > total:
            raise ValueError("interval wider than W/k")
        row["certain_heavy_hitter"] = row["lower_bound"] * THRESHOLD_DENOMINATOR > total
        row["true_heavy_hitter"] = row["exact_tokens"] * THRESHOLD_DENOMINATOR > total
        row["possible_heavy_hitter"] = (
            row["upper_bound"] * THRESHOLD_DENOMINATOR > total
        )
        if row["certain_heavy_hitter"] and not row["true_heavy_hitter"]:
            raise ValueError("false certain heavy hitter")
    return rows


def analyze(path: Path, expected_sha256: str) -> tuple[dict[str, Any], bytes]:
    sketch = frequentitems.Sketch("micro", domain=SESSION_V1)
    truth: Counter[int] = Counter()
    totals: Counter[str] = Counter()
    parents: dict[int, bytes] = {}
    owners: dict[int, tuple[int, int]] = {}
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for line in source:
            digest.update(line)
            session = json.loads(line, parse_float=Decimal)
            if not isinstance(session, dict):
                raise ValueError("invalid session")
            parent = sessions.session_key(session, parents)
            for row, subagent in sessions.requests(session):
                key = hour_key(parent, trace_hour(row), owners)
                input_tokens = sessions.count(row, "in")
                output_tokens = sessions.count(row, "out")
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
    rows = checked_rows(sketch, truth, owners)
    encoded = sketch.marshal_binary()
    restored = frequentitems.Sketch.parse(encoded)
    if (
        checked_rows(restored, truth, owners) != rows
        or restored.marshal_binary() != encoded
    ):
        raise ValueError("sketch roundtrip mismatch")
    total = sketch.total_weight()
    report = {
        "schema": 1,
        "dataset": sessions.DATASET,
        "revision": sessions.REVISION,
        "trace_sha256": digest.hexdigest(),
        "license": "Apache-2.0",
        "metric": "trace in + out; in is block-derived, not billed tokens",
        "key": "(parent session alias, floor(request t / 3600))",
        "time_basis": "recorded trace seconds; not a calendar or UTC hour",
        "attribution": "subagent child timestamps under their parent session",
        "aliasing": "public demo HMAC keys and session:v1; no privacy claim",
        "update_order": (
            "file session order, then request order, expanding each subagent once"
        ),
        "sessions": len(parents),
        "distinct_session_hours": len(truth),
        "main_requests": totals["main_requests"],
        "subagent_requests": totals["subagent_requests"],
        "physical_requests": totals["main_requests"] + totals["subagent_requests"],
        "input_tokens": totals["input_tokens"],
        "output_tokens": totals["output_tokens"],
        "total_tokens": total,
        "profile": "micro",
        "capacity": sketch.map_size(),
        "tracked_session_hours": len(sketch),
        "max_error": sketch.max_error(),
        "bounds_checked": len(rows),
        "interval_violations": 0,
        "max_interval_width": max(r["interval_width"] for r in rows),
        "width_bound": {"numerator": total, "denominator": sketch.map_size()},
        "threshold": {"numerator": total, "denominator": THRESHOLD_DENOMINATOR},
        "threshold_rule": "strictly above 1 percent of total recorded tokens",
        "certain_heavy_hitters": [
            r["session_hour"] for r in rows if r["certain_heavy_hitter"]
        ],
        "true_heavy_hitters": [
            r["session_hour"] for r in rows if r["true_heavy_hitter"]
        ],
        "true_heavy_not_certified": [
            r["session_hour"]
            for r in rows
            if r["true_heavy_hitter"] and not r["certain_heavy_hitter"]
        ],
        "false_certain_heavy_hitters": 0,
        "top_10_exact_share": {
            "numerator": sum(r["exact_tokens"] for r in rows[:10]),
            "denominator": total,
        },
        "sketch_bytes": len(encoded),
        "top_by_truth": rows[:10],
        "all_session_hours_by_truth": rows,
    }
    return report, encoded


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    version = importlib.metadata.version("llm-sketchkit")
    if version != "0.4.0":
        parser.error("this evidence run requires released llm-sketchkit 0.4.0")
    report, encoded = analyze(args.trace, sessions.TRACE_SHA256)
    environment = {
        "python": platform.python_version(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "llm_sketchkit": version,
        "protobuf": importlib.metadata.version("protobuf"),
    }
    files = {
        "REPORT.json": sessions.json_bytes(report),
        "sketch.bin": encoded,
        "ENVIRONMENT.json": sessions.json_bytes(environment),
        "trace_session_hours.py": Path(__file__).read_bytes(),
        "trace_sessions.py": Path(sessions.__file__).read_bytes(),
        "SESSION_HOURS.md": Path(__file__).with_name("SESSION_HOURS.md").read_bytes(),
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
        f"{report['distinct_session_hours']} session-hours; "
        f"{report['bounds_checked']} intervals; zero violations; "
        f"max width {report['max_interval_width']}; "
        f"{len(report['certain_heavy_hitters'])} certain heavy hitters"
    )


if __name__ == "__main__":
    main()
