# SPDX-License-Identifier: Apache-2.0
# Code authors: Vijay and Codex
"""Derive session totals from the pinned SemiAnalysis trace, without raw IDs."""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
from pathlib import Path

REVISION = "42610fc7e9449cde53d41a7aaf43660ae7856214"
TRACE_SHA256 = "a9f3345b964f7d9f8b1445f83995fc4b5994f183131b0a108cd21b15cc78f627"
DATASET = "https://huggingface.co/datasets/semianalysisai/cc-traces-weka-061526"


def derive(trace: Path) -> bytes:
    with trace.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != TRACE_SHA256:
        raise ValueError("trace SHA-256 mismatch; no output written")
    helper = Path(__file__).resolve().parents[1] / "heavy-hitters/trace_sessions.py"
    spec = importlib.util.spec_from_file_location("session_attribution", helper)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.REVISION == REVISION and module.TRACE_SHA256 == TRACE_SHA256
    # Reuse the example's physical-request and parent-session attribution exactly.
    report, _ = module.analyze(trace, TRACE_SHA256, top=233)
    if report["sessions"] != 233 or report["total_tokens"] != 12_690_904_207:
        raise ValueError("pinned session count or token total changed")
    target = io.StringIO(newline="")
    writer = csv.writer(target, lineterminator="\n")
    writer.writerow(("session", "total_tokens"))
    writer.writerows(
        (row["session"], row["exact_tokens"]) for row in report["all_sessions_by_truth"]
    )
    return target.getvalue().encode("ascii")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).with_name("semianalysis-session-tokens.csv"),
    )
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = derive(args.trace)
    if args.check:
        if args.out.read_bytes() != data:
            raise ValueError("derived CSV differs")
    else:
        args.out.write_bytes(data)
    print(f"233 sessions; CSV SHA-256 {hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()
