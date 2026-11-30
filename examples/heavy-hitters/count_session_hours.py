# SPDX-License-Identifier: Apache-2.0
# Code authors: Vijay and Codex
"""Independent, stdlib-only exact session-hour audit of the pinned trace."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
from collections import Counter, deque
from collections.abc import Iterable
from fractions import Fraction
from pathlib import Path
from typing import Any, cast

REVISION = "42610fc7e9449cde53d41a7aaf43660ae7856214"
TRACE_SHA256 = "a9f3345b964f7d9f8b1445f83995fc4b5994f183131b0a108cd21b15cc78f627"
DEMO_KEY = b"sketchkit-public-session-evidence-2026-11-30"


def session_alias(identity: Any) -> str:
    """Implement text_v1 and HMAC for the trace's ASCII identity subset.

    Reject other text rather than silently approximating Unicode stream-safe NFC.
    The demo key is public, so aliases provide no privacy guarantee.
    """
    if not isinstance(identity, str) or not identity.isascii():
        raise ValueError("session identity must be ASCII text")
    canonical = identity.replace("\r\n", "\n").replace("\r", "\n")
    encoded = canonical.strip("\t\n\v\f\r ").encode("ascii")
    if not encoded:
        raise ValueError("empty session identity")
    digest = hmac.digest(DEMO_KEY, b"session:v1\x00" + encoded, "sha256")
    return "session-" + digest[:8].hex()


def hour_index(timestamp: Any) -> int:
    """Floor the represented numeric timestamp without float division."""
    if type(timestamp) is int:
        if timestamp >= 0:
            return timestamp // 3600
    elif type(timestamp) is float:
        if math.isfinite(timestamp) and timestamp >= 0:
            numerator, denominator = timestamp.as_integer_ratio()
            return numerator // (denominator * 3600)
    elif isinstance(timestamp, Fraction) and timestamp >= 0:
        return timestamp // 3600
    raise ValueError("timestamp must be a finite nonnegative number, not bool")


def count_trace(
    lines: Iterable[bytes], expected_sha256: str = TRACE_SHA256
) -> dict[str, Any]:
    """Hash physical bytes and independently accumulate all request weights."""
    digest = hashlib.sha256()
    weights: Counter[tuple[str, int]] = Counter()
    totals: Counter[str] = Counter()
    aliases: set[str] = set()
    timestamp_types: Counter[str] = Counter()
    for line in lines:
        digest.update(line)
        session = json.loads(line, parse_float=Fraction)
        if not isinstance(session, dict):
            raise ValueError("session must be an object")
        alias = session_alias(session.get("id"))
        if alias in aliases:
            raise ValueError("duplicate or colliding session identity")
        aliases.add(alias)
        if not isinstance(session.get("requests"), list):
            raise ValueError("session requests must be a list")
        pending = deque((row, False) for row in session["requests"])
        while pending:
            row, child = pending.popleft()
            if not isinstance(row, dict):
                raise ValueError("request must be an object")
            if row.get("type") == "subagent":
                if child or not isinstance(row.get("requests"), list):
                    raise ValueError("invalid subagent container")
                pending.extend((item, True) for item in row["requests"])
                totals["subagent_containers"] += 1
                continue
            if "requests" in row:
                raise ValueError("unexpected request container")
            hour = hour_index(row.get("t"))
            timestamp_types[type(row["t"]).__name__] += 1
            values = [row.get(field) for field in ("in", "out")]
            if any(type(n) is not int or not 0 <= n < 2**63 for n in values):
                raise ValueError("token counts must be nonnegative signed-64 integers")
            counts = cast(list[int], values)
            weight = sum(counts)
            weights[alias, hour] += weight
            totals["input_tokens"] += counts[0]
            totals["output_tokens"] += counts[1]
            totals["subagent_requests" if child else "main_requests"] += 1
            totals["zero_weight_requests"] += weight == 0
    if digest.hexdigest() != expected_sha256:
        raise ValueError("trace SHA-256 mismatch")
    if not weights:
        raise ValueError("trace contains no physical requests")
    total = totals["input_tokens"] + totals["output_tokens"]
    if sum(weights.values()) != total:
        raise ValueError("exact accounting mismatch")
    ranked = sorted(weights, key=lambda key: (-weights[key], key))
    rows: list[dict[str, Any]] = [
        {"session": key[0], "hour": key[1], "exact_tokens": weights[key]}
        for key in ranked
    ]
    # Integer cross multiplication fixes the 1% rule without rounding.
    heavy = [row for row in rows if row["exact_tokens"] * 100 > total]
    return {
        "schema": 1,
        "revision": REVISION,
        "trace_sha256": digest.hexdigest(),
        "implementation": "independent stdlib exact counter; no sketch imports",
        "metric": "recorded in + out, not billed tokens",
        "key": "(parent session alias, floor(physical request t / 3600))",
        "alias_scope": "ASCII identities, independently canonicalized and HMACed",
        "comparison_runtime": "llm-sketchkit 0.4.0 micro",
        "sessions": len(aliases),
        "session_hours": len(weights),
        "main_requests": totals["main_requests"],
        "subagent_requests": totals["subagent_requests"],
        "physical_requests": totals["main_requests"] + totals["subagent_requests"],
        "subagent_containers": totals["subagent_containers"],
        "zero_weight_requests": totals["zero_weight_requests"],
        "zero_weight_keys": sum(n == 0 for n in weights.values()),
        "timestamp_types": dict(timestamp_types),
        "input_tokens": totals["input_tokens"],
        "output_tokens": totals["output_tokens"],
        "total_tokens": total,
        "threshold_rule": "strictly above 1 percent of total recorded tokens",
        "threshold": {"numerator": total, "denominator": 100},
        "true_heavy_hitters": len(heavy),
        "heavy_hitters": heavy,
        "top10": rows[:10],
        "all_session_hours_by_truth": rows,
    }


def compare_report(exact: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    """Compare report data only, never importing the sketch implementation."""
    for field in (
        "revision",
        "trace_sha256",
        "sessions",
        "main_requests",
        "subagent_requests",
        "physical_requests",
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "threshold",
        "threshold_rule",
    ):
        if report.get(field) != exact[field]:
            raise ValueError(f"report mismatch: {field}")
    if report.get("profile") != "micro" or report.get("capacity") != 256:
        raise ValueError("report mismatch: micro profile")
    if report.get("distinct_session_hours") != exact["session_hours"]:
        raise ValueError("report mismatch: distinct_session_hours")
    rows = report.get("all_session_hours_by_truth")
    if not isinstance(rows, list) or len(rows) != exact["session_hours"]:
        raise ValueError("report mismatch: per-key row count")
    expected = {
        (row["session"], row["hour"]): row["exact_tokens"]
        for row in exact["all_session_hours_by_truth"]
    }
    actual = {}
    certain = []
    true = []
    max_width = 0
    for row in rows:
        key = (row["session"], row["trace_hour"])
        if type(key[1]) is not int or key in actual:
            raise ValueError("report mismatch: duplicate or invalid hour key")
        label = f"{key[0]}/hour-{key[1]}"
        if row.get("session_hour") != label:
            raise ValueError("report mismatch: session-hour label")
        value = row["exact_tokens"]
        if type(value) is not int or expected.get(key) != value:
            raise ValueError("report mismatch: per-key exact_tokens")
        actual[key] = value
        lower, upper = row["lower_bound"], row["upper_bound"]
        if (
            type(lower) is not int
            or type(upper) is not int
            or not 0 <= lower <= value <= upper
        ):
            raise ValueError("report mismatch: exact truth outside bounds")
        width = upper - lower
        if row.get("interval_width") != width:
            raise ValueError("report mismatch: interval_width")
        max_width = max(max_width, width)
        is_true = value * 100 > exact["total_tokens"]
        is_certain = lower * 100 > exact["total_tokens"]
        if (
            row.get("true_heavy_hitter") is not is_true
            or row.get("certain_heavy_hitter") is not is_certain
        ):
            raise ValueError("report mismatch: threshold classification")
        if is_true:
            true.append(label)
        if is_certain:
            certain.append(label)
    if actual != expected:
        raise ValueError("report mismatch: per-key totals")
    top = [
        {
            "session": row["session"],
            "hour": row["trace_hour"],
            "exact_tokens": row["exact_tokens"],
        }
        for row in report.get("top_by_truth", [])[:10]
    ]
    if top != exact["top10"]:
        raise ValueError("report mismatch: top10")
    for field, values in (
        ("true_heavy_hitters", true),
        ("certain_heavy_hitters", certain),
    ):
        if sorted(report.get(field, [])) != sorted(values):
            raise ValueError(f"report mismatch: {field}")
    if report.get("max_interval_width") != max_width:
        raise ValueError("report mismatch: max_interval_width")
    if max_width * 256 > exact["total_tokens"] or report.get("width_bound") != {
        "numerator": exact["total_tokens"],
        "denominator": 256,
    }:
        raise ValueError("report mismatch: W/k bound")
    if report.get("top_10_exact_share") != {
        "numerator": sum(row["exact_tokens"] for row in exact["top10"]),
        "denominator": exact["total_tokens"],
    }:
        raise ValueError("report mismatch: top10 share")
    return {
        "match": True,
        "per_key_totals_checked": len(actual),
        "top10_match": True,
        "threshold_match": True,
        "childcounts_match": True,
        "bounds_checked": len(actual),
        "max_interval_width": max_width,
        "true_heavy_hitters": sorted(true),
        "certain_heavy_hitters": sorted(certain),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--expected-sha256", default=TRACE_SHA256)
    parser.add_argument("--report", action="append", type=Path, default=[])
    args = parser.parse_args()
    with args.trace.open("rb") as source:
        report = count_trace(source, args.expected_sha256)
    if args.report:
        comparisons = []
        for path in args.report:
            raw = path.read_bytes()
            comparison = compare_report(report, json.loads(raw))
            comparison["report_sha256"] = hashlib.sha256(raw).hexdigest()
            comparisons.append(comparison)
        report["comparisons"] = comparisons
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(
        json.dumps(
            {
                key: report[key]
                for key in (
                    "trace_sha256",
                    "sessions",
                    "session_hours",
                    "physical_requests",
                    "input_tokens",
                    "output_tokens",
                    "total_tokens",
                    "true_heavy_hitters",
                )
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
