# SPDX-License-Identifier: Apache-2.0
# Code authors: Vijay and Codex
"""Synthetic tests for the independent exact counter; no filesystem fixtures."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import math
import unittest
from pathlib import Path
from typing import Any, cast

_PATH = (
    Path(__file__).resolve().parents[1]
    / "examples/heavy-hitters/count_session_hours.py"
)
_SPEC = importlib.util.spec_from_file_location("independent_hours", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
counter = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(counter)


def request(t: Any = 0, incoming: Any = 1, outgoing: Any = 0) -> dict[str, Any]:
    return {"t": t, "in": incoming, "out": outgoing}


def audit(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    data = b"".join((json.dumps(s) + "\n").encode() for s in sessions)
    return cast(
        dict[str, Any],
        counter.count_trace(
            data.splitlines(keepends=True), hashlib.sha256(data).hexdigest()
        ),
    )


class CountSessionHoursTests(unittest.TestCase):
    def comparison_fixture(self) -> tuple[dict[str, Any], dict[str, Any]]:
        exact = audit(
            [
                {
                    "id": "synthetic",
                    "requests": [
                        request(0, 1),
                        {"type": "subagent", "requests": [request(3600, 99)]},
                    ],
                }
            ]
        )
        report = {
            field: exact[field]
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
            )
        }
        rows = []
        for item in exact["all_session_hours_by_truth"]:
            label = f"{item['session']}/hour-{item['hour']}"
            n = item["exact_tokens"]
            rows.append(
                {
                    "session": item["session"],
                    "trace_hour": item["hour"],
                    "session_hour": label,
                    "exact_tokens": n,
                    "lower_bound": n,
                    "upper_bound": n,
                    "interval_width": 0,
                    "true_heavy_hitter": n * 100 > exact["total_tokens"],
                    "certain_heavy_hitter": n * 100 > exact["total_tokens"],
                }
            )
        heavy = [r["session_hour"] for r in rows if r["true_heavy_hitter"]]
        report.update(
            profile="micro",
            capacity=256,
            distinct_session_hours=exact["session_hours"],
            all_session_hours_by_truth=rows,
            top_by_truth=rows,
            true_heavy_hitters=heavy,
            certain_heavy_hitters=heavy,
            max_interval_width=0,
            width_bound={"numerator": exact["total_tokens"], "denominator": 256},
            top_10_exact_share={
                "numerator": sum(r["exact_tokens"] for r in rows[:10]),
                "denominator": exact["total_tokens"],
            },
        )
        return exact, report

    def test_report_comparison(self) -> None:
        exact, report = self.comparison_fixture()
        result = counter.compare_report(exact, report)
        self.assertTrue(result["match"])
        self.assertEqual(result["per_key_totals_checked"], 2)
        self.assertTrue(result["childcounts_match"])
        self.assertEqual(result, counter.compare_report(exact, report))

    def test_report_comparison_rejects_metadata_and_rank_mutations(self) -> None:
        exact, report = self.comparison_fixture()
        for field, value in (
            ("trace_sha256", "0" * 64),
            ("total_tokens", 101),
            ("subagent_requests", 0),
            ("main_requests", 2),
            ("threshold", {"numerator": 100, "denominator": 99}),
            ("distinct_session_hours", 3),
            ("profile", "small"),
            ("top_by_truth", list(reversed(report["top_by_truth"]))),
            ("true_heavy_hitters", []),
            ("max_interval_width", 1),
            ("width_bound", {"numerator": 100, "denominator": 255}),
            ("top_10_exact_share", {"numerator": 99, "denominator": 100}),
        ):
            changed = copy.deepcopy(report)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                counter.compare_report(exact, changed)

    def test_decimal_source_boundary_is_not_rounded_to_float(self) -> None:
        raw = (
            b'{"id":"s","requests":[{"t":3599.999999999999999999999999,'
            b'"in":1,"out":0},{"t":3600.000000000000000000000001,'
            b'"in":2,"out":0}]}\n'
        )
        result = counter.count_trace([raw], hashlib.sha256(raw).hexdigest())
        self.assertEqual(result["session_hours"], 2)
        self.assertEqual(
            {
                r["hour"]: r["exact_tokens"]
                for r in result["all_session_hours_by_truth"]
            },
            {0: 1, 1: 2},
        )

    def test_report_comparison_rejects_key_mutations(self) -> None:
        exact, report = self.comparison_fixture()
        for field, value in (
            ("exact_tokens", 98),
            ("trace_hour", True),
            ("trace_hour", 2),
            ("session_hour", "incorrect"),
            ("lower_bound", 100),
            ("interval_width", 1),
            ("true_heavy_hitter", False),
        ):
            changed = copy.deepcopy(report)
            changed["all_session_hours_by_truth"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                counter.compare_report(exact, changed)
        changed = copy.deepcopy(report)
        changed["all_session_hours_by_truth"][1] = changed[
            "all_session_hours_by_truth"
        ][0]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            counter.compare_report(exact, changed)

    def test_invalid_timestamps(self) -> None:
        for t in (-1, -0.1, math.nan, math.inf, -math.inf, True, False, None, "0"):
            with self.subTest(t=t), self.assertRaises(ValueError):
                audit([{"id": "synthetic", "requests": [request(t)]}])

    def test_hour_boundaries(self) -> None:
        for t, hour in (
            (0, 0),
            (3599, 0),
            (math.nextafter(3600.0, 0), 0),
            (3600, 1),
            (3600.0, 1),
            (math.nextafter(3600.0, math.inf), 1),
            (7200, 2),
        ):
            with self.subTest(t=t):
                self.assertEqual(counter.hour_index(t), hour)

    def test_large_times_exact_floor(self) -> None:
        for hour in (2**53, 10**100):
            for offset, expected in ((-1, hour - 1), (0, hour), (1, hour)):
                self.assertEqual(counter.hour_index(hour * 3600 + offset), expected)
        for t in (float(2**63), float.fromhex("0x1.fffffffffffffp+1023")):
            n, d = t.as_integer_ratio()
            self.assertEqual(counter.hour_index(t), n // (d * 3600))

    def test_child_uses_own_time_and_parent_alias(self) -> None:
        report = audit(
            [
                {
                    "id": "synthetic",
                    "requests": [
                        request(0, 10, 2),
                        {
                            "type": "subagent",
                            "t": -1,
                            "in": 999,
                            "out": 999,
                            "id": "ignored-child",
                            "requests": [request(3600, 20, 3)],
                        },
                    ],
                }
            ]
        )
        self.assertEqual(report["session_hours"], 2)
        self.assertEqual(report["main_requests"], 1)
        self.assertEqual(report["subagent_requests"], 1)
        self.assertEqual(report["total_tokens"], 35)
        self.assertEqual(
            report["top10"],
            [
                {
                    "session": counter.session_alias("synthetic"),
                    "hour": 1,
                    "exact_tokens": 23,
                },
                {
                    "session": counter.session_alias("synthetic"),
                    "hour": 0,
                    "exact_tokens": 12,
                },
            ],
        )

    def test_zero_weights_keep_keys(self) -> None:
        report = audit(
            [
                {
                    "id": "synthetic",
                    "requests": [
                        request(0, 0, 0),
                        request(3600, 0, 0),
                        request(3601, 0, 0),
                    ],
                }
            ]
        )
        self.assertEqual(report["total_tokens"], 0)
        self.assertEqual(report["zero_weight_requests"], 3)
        self.assertEqual(report["zero_weight_keys"], 2)
        self.assertEqual(report["true_heavy_hitters"], 0)

    def test_threshold_is_strict_and_integer_exact(self) -> None:
        report = audit(
            [
                {
                    "id": "synthetic",
                    "requests": [
                        request(0, 1),
                        request(3600, 99),
                    ],
                }
            ]
        )
        self.assertEqual(report["true_heavy_hitters"], 1)
        self.assertEqual(report["heavy_hitters"][0]["exact_tokens"], 99)

    def test_same_hour_different_parents(self) -> None:
        report = audit([{"id": name, "requests": [request()]} for name in ("a", "b")])
        self.assertEqual(report["session_hours"], 2)
        self.assertEqual(
            report["top10"], sorted(report["top10"], key=lambda r: r["session"])
        )

    def test_invalid_counts(self) -> None:
        for value in (-1, True, 1.0, None, 2**63):
            for field in ("in", "out"):
                row = request()
                row[field] = value
                with (
                    self.subTest(value=value, field=field),
                    self.assertRaises(ValueError),
                ):
                    audit([{"id": "synthetic", "requests": [row]}])

    def test_malformed_nesting(self) -> None:
        row: Any
        for row in (
            None,
            {"type": "subagent"},
            {"requests": []},
            {"type": "subagent", "requests": [{"type": "subagent", "requests": []}]},
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                audit([{"id": "synthetic", "requests": [row]}])

    def test_alias_ascii_canonicalization(self) -> None:
        self.assertEqual(counter.session_alias("synthetic"), "session-92f2b0ae1aa51806")
        self.assertEqual(
            counter.session_alias(" \talpha\r\nbeta\r "),
            counter.session_alias("alpha\nbeta"),
        )
        self.assertNotEqual(
            counter.session_alias("\x1calpha"), counter.session_alias("alpha")
        )
        for invalid in (None, "", " \t", "\u00e9"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                counter.session_alias(invalid)

    def test_duplicate_identity(self) -> None:
        with self.assertRaisesRegex(ValueError, "duplicate or colliding"):
            audit([{"id": name, "requests": [request()]} for name in ("x", " x ")])

    def test_bytehash_and_empty_trace(self) -> None:
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            counter.count_trace([b'{"id":"x","requests":[]}\n'], "0" * 64)
        with self.assertRaisesRegex(ValueError, "no physical requests"):
            counter.count_trace([], hashlib.sha256(b"").hexdigest())

    def test_repeat_is_deterministic(self) -> None:
        sessions = [{"id": "synthetic", "requests": [request(0), request(3600)]}]
        self.assertEqual(
            json.dumps(audit(sessions), sort_keys=True),
            json.dumps(audit(sessions), sort_keys=True),
        )


if __name__ == "__main__":
    unittest.main()
