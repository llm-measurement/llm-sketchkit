# SPDX-License-Identifier: Apache-2.0
# Code authors: Vijay and Codex
"""Execute a cleared source notebook and optionally export its plots to cache."""

import argparse
import base64
import hashlib
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import nbformat
from nbclient import NotebookClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="execute without saving plots"
    )
    parser.add_argument("--notebook", choices=("local", "colab"), default="local")
    parser.add_argument("--output-dir", type=Path, help="export plots and run metrics")
    override = parser.add_mutually_exclusive_group()
    override.add_argument(
        "--candidate-csv", type=Path, help="explicit premerge fixture"
    )
    override.add_argument("--data-url", help="explicit pinned HTTPS overlay URL")
    args = parser.parse_args()
    if args.notebook != "colab" and (args.candidate_csv or args.data_url):
        parser.error("overlay overrides apply only to Colab")
    root = Path(__file__).resolve().parents[2]
    relative = (
        "examples/go-to-python/go-to-python.ipynb"
        if args.notebook == "local"
        else "examples/colab/who-burned-the-tokens.ipynb"
    )
    notebook = nbformat.read(root / relative, as_version=4)
    source_sha256 = hashlib.sha256((root / relative).read_bytes()).hexdigest()
    if any(cell.get("outputs") for cell in notebook.cells):
        raise RuntimeError("source notebook must not contain executed outputs")
    env = dict(os.environ)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    if args.candidate_csv:
        env.pop("LLM_SKETCHKIT_SESSION_TOKENS_URL", None)
        env["LLM_SKETCHKIT_CANDIDATE_CSV"] = str(args.candidate_csv.resolve())
    elif args.data_url:
        env.pop("LLM_SKETCHKIT_CANDIDATE_CSV", None)
        env["LLM_SKETCHKIT_SESSION_TOKENS_URL"] = args.data_url
    mode = (
        "candidate-file-fixture-not-live-HTTPS"
        if env.get("LLM_SKETCHKIT_CANDIDATE_CSV")
        else "explicit-HTTPS"
        if env.get("LLM_SKETCHKIT_SESSION_TOKENS_URL")
        else "default-main-HTTPS"
        if args.notebook == "colab"
        else "checkout-CSV"
    )
    notebook.cells.append(
        nbformat.v4.new_code_cell(
            "import importlib.metadata, sys\n"
            "timestamp_coverage = {}\n"
            "for day in DAYS:\n"
            "    seconds = [int(r['ts'][11:13]) * 3600 +\n"
            "               int(r['ts'][14:16]) * 60 + int(r['ts'][17:19])\n"
            "               for r in rows if r['day'] == day]\n"
            "    hourly = Counter(second // 3600 for second in seconds)\n"
            "    timestamp_coverage[day] = {\n"
            "        'first_second': min(seconds), 'last_second': max(seconds),\n"
            "        'max_gap_seconds': max(b - a for a, b in\n"
            "            zip(seconds[:-1], seconds[1:], strict=True)),\n"
            "        'hourly_requests': [hourly[hour] for hour in range(24)]}\n"
            "print(json.dumps({\n"
            " 'distinct_values': {k: int(v) for k, v in distinct_values.items()},\n"
            " 'label_combinations': label_combinations, 'requests': len(rows),\n"
            " 'top_one_percent': top_one_percent, 'csv_sha256': CSV_SHA256,\n"
            " 'raw_disk_bytes': raw_disk_bytes,\n"
            " 'sketch_disk_bytes': sketch_disk_bytes,\n"
            " 'daily_raw_file_count': len(daily_raw_paths),\n"
            " 'daily_sketch_file_count': len(daily_sketch_paths),\n"
            " 'top_ten_tokens': [int(v) for v in exact_by_email.head(10)],\n"
            " 'timestamp_coverage': timestamp_coverage,\n"
            " 'exact_counters_by_day': exact_counters,\n"
            " 'exact_counter_rows': exact_counter_rows,\n"
            " 'counter_capacity': counter_capacity,\n"
            " 'added_daily_estimates': sum(s.estimate() for s in by_day.values()),\n"
            " 'merged_estimate': users.estimate(), 'exact_people': len(keys),\n"
            " 'threshold': TOKEN_THRESHOLD, 'threshold_rows': threshold_rows,\n"
            " 'near_exact': exact_tokens[keys['person0306@example.test']],\n"
            " 'near_lower': tokens.lower_bound_hash(keys['person0306@example.test']),\n"
            " 'near_upper': tokens.upper_bound_hash(keys['person0306@example.test']),\n"
            " 'everyone_else': everyone_else, 'max_error': tokens.max_error(),\n"
            " 'raw_ids_checked': len(raw_ids),\n"
            " 'raw_ids_found': sum(\n"
            "     raw_id in all_summary_bytes for raw_id in raw_ids),\n"
            " 'llm_sketchkit': importlib.metadata.version('llm-sketchkit'),\n"
            " 'library_file': frequentitems.__file__,\n"
            " 'python': sys.version.split()[0], 'interpreter': sys.executable\n"
            "}))\n",
            id="execution-metrics",
        )
    )
    started = time.monotonic()
    client = NotebookClient(
        notebook,
        timeout=180,
        kernel_name="python3",
        record_timing=True,
        resources={"metadata": {"path": str(root)}},
    )
    client.km = client.create_kernel_manager()
    client.km.kernel_spec.argv[0] = sys.executable
    client.execute(env=env)
    elapsed = time.monotonic() - started
    plots = {}
    for cell in notebook.cells:
        for output in cell.get("outputs", []):
            if "image/png" in output.get("data", {}):
                if cell.id in plots:
                    raise RuntimeError(f"duplicate plot in {cell.id}")
                plots[cell.id] = output["data"]["image/png"]
    expected = {"cardinality", "demand-rank", "demand-overlay", "state-plot"}
    if set(plots) != expected:
        raise RuntimeError(f"expected plots {expected}, found {set(plots)}")
    metrics = json.loads(
        "".join(output.get("text", "") for output in notebook.cells[-1].outputs)
    )
    cell_stats = []
    for cell in notebook.cells[:-1]:
        timing = dict(cell.metadata.get("execution", {}))
        duration = None
        if cell.cell_type == "code":
            busy = datetime.fromisoformat(timing["iopub.status.busy"])
            idle = datetime.fromisoformat(timing["iopub.status.idle"])
            duration = (idle - busy).total_seconds()
        cell_stats.append(
            {
                "id": cell.id,
                "cell_type": cell.cell_type,
                "execution_count": cell.get("execution_count"),
                "seconds": duration,
                "timestamps": timing,
            }
        )
    metrics.update(
        notebook=args.notebook,
        overlay_verification=mode,
        wall_seconds=elapsed,
        plot_cells=sorted(plots),
        cell_run_stats=cell_stats,
        notebook_source_sha256=source_sha256,
        renderer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )
    print(f"{relative}: four plots; wall time {elapsed:.3f} seconds; {mode}")
    if args.check and args.output_dir is None:
        return
    target = args.output_dir or Path.home() / ".cache/sketchkit-notebook-story"
    target.mkdir(parents=True, exist_ok=True)
    for name, encoded in plots.items():
        (target / f"{name}.png").write_bytes(base64.b64decode(encoded, validate=True))
    (target / f"{args.notebook}-run.json").write_text(
        json.dumps(metrics, indent=2) + "\n"
    )
    print(f"exported {len(plots)} plots and run metrics")


if __name__ == "__main__":
    main()
