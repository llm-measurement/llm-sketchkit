# Session-Hour Token Heavy Hitters

Find the busiest hours of individual sessions using the released
`llm-sketchkit==0.4.0` weighted frequent-items sketch, with 256 slots (`micro`).
Each key is a parent session alias and `floor(request t / 3600)`. Subagent
requests count under that parent, using each child's own recorded timestamp.
Wrapper aggregates are excluded. Each request contributes its recorded `in + out`.

Use the pinned trace and [released environment](README.md). From the repository
root, with TRACE pointing to that trace and a fresh output directory:

```sh
nice -n 10 "$HOME/.cache/sketchkit-heavy-hitters-venv/bin/python" \
  examples/heavy-hitters/trace_session_hours.py --trace "$TRACE" \
  --out "$HOME/.cache/sketchkit-session-hours-run"
```

The script verifies revision 42610fc7's trace checksum. It reports every
observed key's exact total and sketch interval, including keys absent from the
retained map, and repeats all bounds after serialization and parse. A violation
or an interval wider than `W/256` fails the run. The threshold is fixed at
**strictly above 1% of total recorded tokens W**: a certain heavy hitter has
lower bound greater than W/100; a true heavy hitter has exact total greater
than W/100. Equality is excluded. Top-10 share is separately calculated from
exact truth, not a claim about the sketch's ranking guarantee.

Decimal timestamps are floored exactly. Hour numbers are trace-relative bins,
not calendar hours. Session aliases are unchanged from the session example;
the sketch hashes their session-hour tuples using a separate public demo key.
Aliases are reproducible, with no secrecy claim.

The source is the [SemiAnalysis Claude Code trace](https://huggingface.co/datasets/semianalysisai/cc-traces-weka-061526/tree/42610fc7e9449cde53d41a7aaf43660ae7856214),
Apache-2.0, revision `42610fc7e9449cde53d41a7aaf43660ae7856214`, SHA-256
`a9f3345b964f7d9f8b1445f83995fc4b5994f183131b0a108cd21b15cc78f627`.
The selected heavy sessions are not a population sample. The block-derived input
counts plus recorded output measure token volume, not useful work or an invoice.
Serialized bytes describe the sketch wire payload, not process memory. Exact
truth and identity validation in this evidence program use extra memory; the
sketch retains at most 256 entries. No request content is copied to the results.

The session-level example stays as act 1: its 233 keys fit below 256, so its
intervals are exact. Session-hour grouping supplies act 2's over-capacity test.
