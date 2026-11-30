# Session Token Heavy Hitters

Run the released `llm-sketchkit==0.4.0` weighted frequent-items sketch over the
[SemiAnalysis Claude Code trace](https://huggingface.co/datasets/semianalysisai/cc-traces-weka-061526/tree/42610fc7e9449cde53d41a7aaf43660ae7856214)
(Apache-2.0). The example reports each session's lower bound, upper bound and exact
token total, alongside the top 20 sessions ranked by the sketch and by exact truth.

## Run

Use Python 3.11 or later. Start from the repository root. `TRACE` names the
`traces.jsonl` file from the pinned revision; the script verifies its SHA-256 before
writing any output. Use a fresh output directory for each run.

```sh
python3 -m venv "$HOME/.cache/sketchkit-heavy-hitters-venv"
"$HOME/.cache/sketchkit-heavy-hitters-venv/bin/python" -m pip install \
  llm-sketchkit==0.4.0 protobuf==6.33.5
export TRACE="$HOME/.cache/cc-traces-weka-061526/traces.jsonl"
nice -n 10 "$HOME/.cache/sketchkit-heavy-hitters-venv/bin/python" \
  examples/heavy-hitters/trace_sessions.py --trace "$TRACE" \
  --out "$HOME/.cache/sketchkit-heavy-hitters-run"
```

Source revision: `42610fc7e9449cde53d41a7aaf43660ae7856214`.
Trace SHA-256: `a9f3345b964f7d9f8b1445f83995fc4b5994f183131b0a108cd21b15cc78f627`.

`REPORT.json` and `sketch.bin` are deterministic. `ENVIRONMENT.json` records the
machine architecture, operating system and runtime versions, without its hostname
or user paths. The output also retains this command, the script and a SHA-256
manifest. A second run must reproduce the report and sketch byte for byte.

## Counting And Bounds

Each physical request contributes `in + out` to its parent session. Subagent
requests belong to that same parent; wrapper aggregates are not counted again.
The source's `in` is derived from 64-token hash blocks, not a provider tokenizer or
bill. This is attribution of the recorded token-volume metric, not cost or an
invoice. The source consists of selected heavy sessions, not a population sample.

The sketch receives individual request updates. An independent exact counter is
retained for this validation run, then every observed session is checked against
its sketch interval. Exact counting and identity validation make this evidence
program grow with distinct sessions; the sketch itself retains at most 256 keys.
Absent sketch entries receive the library's interval `[0, max_error]` and no
point estimate. All bounds are also checked after binary serialization and parse.

The pinned trace has 233 parent sessions, fewer than the smallest released
profile's 256 slots. Consequently this run exercises weighted attribution and
serialization without eviction: its bounds are expected to collapse to exact
values. Tests separately cover more than 256 keys and nonzero error. The report
does not claim approximate-regime accuracy from an exact-regime dataset.

Aliases use a public demo HMAC key and `session:v1`. They keep raw session IDs out
of the report but offer no secrecy. Equal weights sort by unsigned hash. The
frequent-items query guarantee applies to its complete result, not a top-20 slice;
exact truth is shown separately so ranking can be inspected directly.

## Attribution

Dataset: SemiAnalysis, `cc-traces-weka-061526`, Apache License 2.0, pinned revision
above. Token reconstruction and selection details are in the dataset README.
Sketch implementation: llm-sketchkit 0.4.0, Apache License 2.0. No request content
or source trace is copied into the result directory.
