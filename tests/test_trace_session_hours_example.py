# SPDX-License-Identifier: Apache-2.0
# Code authors: Vijay and Codex
"""Session-hour grouping, exact boundaries and deterministic bound controls."""

import hashlib
import importlib.util
import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from llm_sketchkit import SESSION_V1, frequentitems

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def example(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    directory = ROOT / "examples" / "heavy-hitters"
    monkeypatch.syspath_prepend(str(directory))
    spec = importlib.util.spec_from_file_location(
        "trace_session_hours_example", directory / "trace_session_hours.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def request(t: Any, inputs: int, outputs: int = 0) -> dict[str, Any]:
    return {"t": t, "in": inputs, "out": outputs}


def session(identity: str, rows: list[Any]) -> dict[str, Any]:
    return {"id": identity, "requests": rows}


def trace(tmp_path: Path, rows: list[Any]) -> tuple[Path, str]:
    raw = b"".join((json.dumps(row) + "\n").encode() for row in rows)
    path = tmp_path / "trace.jsonl"
    path.write_bytes(raw)
    return path, hashlib.sha256(raw).hexdigest()


def test_parent_child_own_time_and_hour_boundaries(
    example: ModuleType, tmp_path: Path
) -> None:
    path, digest = trace(
        tmp_path,
        [
            session(
                "one",
                [
                    request(0, 10, 3),
                    request(3599.999, 4, 2),
                    request(3600, 5, 1),
                    {
                        "type": "subagent",
                        "t": 0,
                        "in": 999,
                        "out": 999,
                        "requests": [request(7200, 7, 2), request(3600.1, 8, 3)],
                    },
                ],
            ),
            session("two", [request(0, 11, 5)]),
        ],
    )
    report, encoded = example.analyze(path, digest)
    assert example.analyze(path, digest) == (report, encoded)
    parent = example.sessions.session_key({"id": "one"}, {})
    aliases = {
        r["session_hour"]: r["exact_tokens"]
        for r in report["all_session_hours_by_truth"]
    }
    assert aliases[f"session-{parent:016x}/hour-0"] == 19
    assert aliases[f"session-{parent:016x}/hour-1"] == 17
    assert aliases[f"session-{parent:016x}/hour-2"] == 9
    assert report["distinct_session_hours"] == 4
    assert report["sessions"] == 2
    assert report["main_requests"] == 4
    assert report["subagent_requests"] == 2
    assert report["physical_requests"] == 6
    assert report["total_tokens"] == 61
    assert report["input_tokens"] == 45
    assert report["output_tokens"] == 16
    assert report["max_interval_width"] == 0
    assert report["top_10_exact_share"] == {"numerator": 61, "denominator": 61}
    assert frequentitems.Sketch.parse(encoded).marshal_binary() == encoded


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        False,
        "3600",
        -1,
        Decimal("-0.1"),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_invalid_timestamps(example: ModuleType, value: Any) -> None:
    with pytest.raises(ValueError, match="time"):
        example.trace_hour({"t": value})


def test_exact_decimal_floor_without_context_rounding(example: ModuleType) -> None:
    for value, expected in (
        (Decimal("3599.999999999999999999999999999999999999"), 0),
        (Decimal("3600.000000000000000000000000000000000001"), 1),
        (3600 * (1 << 64) - 1, (1 << 64) - 1),
    ):
        assert example.trace_hour({"t": value}) == expected


def test_over_capacity_all_truth_and_fixed_threshold(
    example: ModuleType, tmp_path: Path
) -> None:
    weights = {hour: hour % 7 + 1 for hour in range(1000)}
    weights[1001] = 10000
    path, digest = trace(
        tmp_path,
        [
            session(
                "one",
                [request(hour * 3600, weight) for hour, weight in weights.items()],
            )
        ],
    )
    report, encoded = example.analyze(path, digest)
    assert example.analyze(path, digest) == (report, encoded)
    assert report["distinct_session_hours"] == report["bounds_checked"] == 1001
    assert report["capacity"] == 256
    assert report["tracked_session_hours"] <= 256
    assert report["max_interval_width"] > 0
    assert report["max_interval_width"] * 256 <= sum(weights.values())
    assert report["threshold"] == {
        "numerator": sum(weights.values()),
        "denominator": 100,
    }
    assert report["top_10_exact_share"] == {
        "numerator": sum(sorted(weights.values(), reverse=True)[:10]),
        "denominator": sum(weights.values()),
    }
    assert report["interval_violations"] == report["false_certain_heavy_hitters"] == 0
    assert (
        len(report["certain_heavy_hitters"]) == len(report["true_heavy_hitters"]) == 1
    )
    assert report["certain_heavy_hitters"] == report["true_heavy_hitters"]
    assert report["true_heavy_not_certified"] == []
    assert report["sketch_bytes"] == len(encoded)
    assert any(not row["tracked"] for row in report["all_session_hours_by_truth"])
    for row in report["all_session_hours_by_truth"]:
        assert row["exact_tokens"] == weights[row["trace_hour"]]
        assert row["lower_bound"] <= row["exact_tokens"] <= row["upper_bound"]
        if not row["tracked"]:
            assert row["lower_bound"] == 0
            assert row["upper_bound"] == report["max_error"]
            assert row["estimate"] is None


def test_strict_one_percent_and_zero_weight(
    example: ModuleType, tmp_path: Path
) -> None:
    path, digest = trace(
        tmp_path,
        [
            session(
                "one",
                [
                    request(0, 1),
                    request(3600, 99),
                    request(7200, 0),
                ],
            )
        ],
    )
    report, _ = example.analyze(path, digest)
    rows = {r["trace_hour"]: r for r in report["all_session_hours_by_truth"]}
    assert report["bounds_checked"] == 3
    assert not rows[0]["certain_heavy_hitter"]
    assert not rows[0]["true_heavy_hitter"]
    assert not rows[0]["possible_heavy_hitter"]
    assert rows[1]["certain_heavy_hitter"]
    assert rows[2]["lower_bound"] == rows[2]["exact_tokens"] == 0


def test_true_heavy_can_remain_uncertain(example: ModuleType, tmp_path: Path) -> None:
    path, digest = trace(
        tmp_path,
        [
            session(
                "one",
                [
                    request(0, 110),
                    *(request(i * 3600, 10) for i in range(1, 991)),
                ],
            )
        ],
    )
    report, _ = example.analyze(path, digest)
    first = next(
        r for r in report["all_session_hours_by_truth"] if r["trace_hour"] == 0
    )
    assert first["true_heavy_hitter"] and first["possible_heavy_hitter"]
    assert not first["certain_heavy_hitter"]
    assert report["true_heavy_not_certified"] == [first["session_hour"]]


def test_collision_refused(
    example: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(example, "hash64", lambda *args: 42)
    owners: dict[int, tuple[int, int]] = {}
    example.hour_key(1, 0, owners)
    example.hour_key(1, 0, owners)
    with pytest.raises(ValueError, match="colliding"):
        example.hour_key(1, 1, owners)


def test_truth_and_width_violations_refused(
    example: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    sketch = frequentitems.Sketch("micro", domain=SESSION_V1)
    sketch.add_hash(1, 100)
    with pytest.raises(ValueError, match="truth outside"):
        example.checked_rows(sketch, Counter({1: 101}), {1: (2, 0)})
    monkeypatch.setattr(sketch, "upper_bound_hash", lambda key: 101)
    with pytest.raises(ValueError, match="wider than W/k"):
        example.checked_rows(sketch, Counter({1: 100}), {1: (2, 0)})


def test_bad_checksum_no_output(
    example: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, _ = trace(tmp_path, [session("one", [request(0, 1)])])
    out = tmp_path / "output"
    monkeypatch.setattr(
        sys, "argv", ["example", "--trace", str(path), "--out", str(out)]
    )
    monkeypatch.setattr(example.importlib.metadata, "version", lambda name: "0.4.0")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        example.main()
    assert not out.exists()


def test_wrong_release_no_output(
    example: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "output"
    monkeypatch.setattr(
        sys, "argv", ["example", "--trace", "absent", "--out", str(out)]
    )
    monkeypatch.setattr(example.importlib.metadata, "version", lambda name: "0.5.0")
    with pytest.raises(SystemExit):
        example.main()
    assert not out.exists()
