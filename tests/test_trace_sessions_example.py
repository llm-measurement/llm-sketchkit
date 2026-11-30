# SPDX-License-Identifier: Apache-2.0
# Code authors: Vijay and Codex
"""Synthetic trace checks for the session-attribution evidence example."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from llm_sketchkit import SESSION_V1, canonicalize_text_v1, frequentitems, hash64

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def example() -> ModuleType:
    path = ROOT / "examples" / "heavy-hitters" / "trace_sessions.py"
    spec = importlib.util.spec_from_file_location("trace_sessions_example", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_trace(tmp_path: Path, sessions: list[Any]) -> tuple[Path, str]:
    raw = b"".join((json.dumps(s) + "\n").encode() for s in sessions)
    path = tmp_path / "trace.jsonl"
    path.write_bytes(raw)
    return path, hashlib.sha256(raw).hexdigest()


def alias(example: ModuleType, identity: str) -> str:
    key = hash64(example.DEMO_KEY, SESSION_V1, canonicalize_text_v1(identity))
    return f"session-{key:016x}"


def test_nested_counts_truth_bounds_and_determinism(
    example: ModuleType, tmp_path: Path,
) -> None:
    path, digest = write_trace(tmp_path, [
        {"id": "parent", "requests": [
            {"in": 10, "out": 3},
            {"type": "subagent", "in": 9000, "out": 9000, "requests": [
                {"in": 5, "out": 2}, {"in": 0, "out": 4},
            ]},
            {"type": "subagent", "requests": [{"in": 1, "out": 2}]},
        ]},
        {"id": "tie", "requests": [{"in": 20, "out": 7}]},
        {"id": "small", "requests": [{"in": 2, "out": 1}]},
    ])
    report, encoded = example.analyze(path, digest, top=2)
    again, encoded_again = example.analyze(path, digest, top=2)
    assert report == again
    assert example.json_bytes(report) == example.json_bytes(again)
    assert encoded == encoded_again
    assert report["trace_sha256"] == digest
    assert report["sessions"] == report["bounds_checked"] == 3
    assert report["main_requests"] == 3
    assert report["subagent_requests"] == 3
    assert report["physical_requests"] == 6
    assert report["input_tokens"] == 38
    assert report["output_tokens"] == 19
    assert report["total_tokens"] == 57
    assert report["max_error"] == 0
    assert report["top_limit"] == 2
    truth = {alias(example, s): n for s, n in (
        ("parent", 27), ("tie", 27), ("small", 3),
    )}
    rows = report["all_sessions_by_truth"]
    assert [(r["session"], r["exact_tokens"]) for r in rows] == sorted(
        truth.items(), key=lambda item: (-item[1], item[0]),
    )
    assert [r["exact_rank"] for r in rows] == [1, 2, 3]
    assert report["top_by_truth"] == report["top_by_sketch"] == rows[:2]
    for row in rows:
        assert row["tracked"] is True
        assert row["lower_bound"] == row["upper_bound"] == row["estimate"]
        assert row["estimate"] == truth[row["session"]]
    restored = frequentitems.Sketch.parse(encoded)
    assert restored.total_weight() == 57
    assert restored.marshal_binary() == encoded
    assert report["sketch_bytes"] == len(encoded)


def test_capacity_pressure_and_absent_key_bounds(
    example: ModuleType, tmp_path: Path,
) -> None:
    weights = {f"id-{i}": 1 + i % 7 for i in range(700)}
    path, digest = write_trace(tmp_path, [
        {"id": s, "requests": [{"in": n, "out": 0}]}
        for s, n in weights.items()
    ])
    report, encoded = example.analyze(path, digest, top=700)
    assert example.analyze(path, digest, top=700) == (report, encoded)
    assert report["capacity"] == 256
    assert report["sessions"] == report["bounds_checked"] == 700
    assert report["max_error"] > 0
    assert report["tracked_sessions"] <= 256
    assert report["total_tokens"] == sum(weights.values())
    truth = {alias(example, s): n for s, n in weights.items()}
    rows = report["all_sessions_by_truth"]
    assert [(r["session"], r["exact_tokens"]) for r in rows] == sorted(
        truth.items(), key=lambda item: (-item[1], item[0]),
    )
    assert [r["exact_rank"] for r in rows] == list(range(1, 701))
    absent = [r for r in rows if not r["tracked"]]
    assert absent
    assert sum(r["tracked"] for r in rows) == report["tracked_sessions"]
    for row in rows:
        assert row["lower_bound"] <= truth[row["session"]] <= row["upper_bound"]
    for row in absent:
        assert row["estimate"] is None
        assert row["lower_bound"] == 0
        assert row["upper_bound"] == report["max_error"]
    restored = frequentitems.Sketch.parse(encoded)
    never_seen = hash64(example.DEMO_KEY, SESSION_V1, b"never-seen")
    assert f"session-{never_seen:016x}" not in truth
    assert restored.estimate_hash(never_seen) == 0
    assert restored.lower_bound_hash(never_seen) == 0
    assert restored.upper_bound_hash(never_seen) == report["max_error"]
    assert report["top_by_sketch"] == [
        next(r for r in rows if r["session"] == f"session-{item.hash:016x}")
        for item in restored.frequent_items(frequentitems.NO_FALSE_NEGATIVES)
    ]


@pytest.mark.parametrize("field", ["in", "out"])
@pytest.mark.parametrize("value", [None, True, False, -1, 1.5, "2", [], 1 << 63])
@pytest.mark.parametrize("nested", [False, True])
def test_invalid_counts(
    example: ModuleType, tmp_path: Path, field: str, value: Any, nested: bool,
) -> None:
    row = {"in": 1, "out": 2, field: value}
    request = {"type": "subagent", "requests": [row]} if nested else row
    path, digest = write_trace(tmp_path, [{"id": "one", "requests": [request]}])
    with pytest.raises(ValueError, match="missing or invalid token count"):
        example.analyze(path, digest)


@pytest.mark.parametrize("field", ["in", "out"])
@pytest.mark.parametrize("nested", [False, True])
def test_missing_counts(
    example: ModuleType, tmp_path: Path, field: str, nested: bool,
) -> None:
    row = {"in": 1, "out": 2}
    del row[field]
    request = {"type": "subagent", "requests": [row]} if nested else row
    path, digest = write_trace(tmp_path, [{"id": "one", "requests": [request]}])
    with pytest.raises(ValueError, match="missing or invalid token count"):
        example.analyze(path, digest)


@pytest.mark.parametrize("second", ["same", "same\r\n"])
def test_duplicate_session_identity(
    example: ModuleType, tmp_path: Path, second: str,
) -> None:
    first = "same" if second == "same" else "same\n"
    path, digest = write_trace(tmp_path, [
        {"id": s, "requests": [{"in": 1, "out": 0}]}
        for s in (first, second)
    ])
    with pytest.raises(ValueError, match="duplicate or colliding session identity"):
        example.analyze(path, digest)


def test_colliding_session_identity(
    example: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(example, "hash64", lambda *args: 42)
    path, digest = write_trace(tmp_path, [
        {"id": s, "requests": [{"in": 1, "out": 0}]} for s in ("one", "two")
    ])
    with pytest.raises(ValueError, match="duplicate or colliding session identity"):
        example.analyze(path, digest)


def test_bad_trace_hash_raises_before_publication(
    example: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, digest = write_trace(tmp_path, [
        {"id": "one", "requests": [{"in": 1, "out": 2}]},
    ])
    bad_digest = "0" * 64
    assert digest != bad_digest
    with pytest.raises(ValueError, match="trace SHA-256 mismatch"):
        example.analyze(path, bad_digest)
    output = tmp_path / "published"
    monkeypatch.setattr(example, "TRACE_SHA256", bad_digest)
    monkeypatch.setattr(example.importlib.metadata, "version", lambda name: "0.4.0")
    monkeypatch.setattr(sys, "argv", [
        "trace_sessions.py", "--trace", str(path), "--out", str(output),
    ])
    with pytest.raises(ValueError, match="trace SHA-256 mismatch"):
        example.main()
    assert not output.exists()
    assert list(tmp_path.iterdir()) == [path]


def test_zero_weights_preserve_sessions_and_physical_counts(
    example: ModuleType, tmp_path: Path,
) -> None:
    path, digest = write_trace(tmp_path, [
        {"id": "zero", "requests": [
            {"in": 0, "out": 0},
            {"type": "subagent", "requests": [{"in": 0, "out": 0}]},
        ]},
        {"id": "empty", "requests": []},
    ])
    report, encoded = example.analyze(path, digest)
    assert report["sessions"] == report["bounds_checked"] == 2
    assert report["main_requests"] == report["subagent_requests"] == 1
    assert report["physical_requests"] == 2
    assert report["input_tokens"] == report["output_tokens"] == 0
    assert report["total_tokens"] == report["max_error"] == 0
    assert report["tracked_sessions"] == 0
    assert report["top_by_sketch"] == []
    for row in report["all_sessions_by_truth"]:
        assert row["exact_tokens"] == row["lower_bound"] == row["upper_bound"] == 0
        assert row["tracked"] is False
        assert row["estimate"] is None
    assert frequentitems.Sketch.parse(encoded).total_weight() == 0


@pytest.mark.parametrize("candidate", [
    None,
    {"in": 1, "out": 2, "requests": []},
    {"type": "subagent"},
    {"type": "subagent", "requests": None},
    {"type": "subagent", "requests": {}},
    {"type": "subagent", "requests": [None]},
    {"type": "subagent", "requests": [{"in": 1, "out": 2, "requests": []}]},
    {"type": "subagent", "requests": [
        {"type": "subagent", "requests": [{"in": 1, "out": 2}]},
    ]},
])
def test_strict_nested_rejection(
    example: ModuleType, tmp_path: Path, candidate: Any,
) -> None:
    path, digest = write_trace(tmp_path, [{"id": "one", "requests": [candidate]}])
    with pytest.raises(ValueError, match="request"):
        example.analyze(path, digest)


def test_nested_subagent_marker_is_not_a_physical_request(
    example: ModuleType, tmp_path: Path,
) -> None:
    path, digest = write_trace(tmp_path, [{"id": "one", "requests": [
        {"type": "subagent", "requests": [
            {"type": "subagent", "in": 1, "out": 2},
        ]},
    ]}])
    with pytest.raises(ValueError, match="request"):
        example.analyze(path, digest)
