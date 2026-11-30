# Session-Hour Evidence Run

Measured November 30, 2026: **1,028 session-hours in 256 slots, zero interval
violations, and the one true heavy hitter certified at the fixed 1% threshold.**
The top ten session-hours account for 7.953903% of recorded tokens.

## Machine And Runtime

Apple M4 Max, Mac16,6, 64 GiB RAM; Darwin 27.0.0 arm64; Python 3.14.2.
Both runs used Nice 10 and the published llm-sketchkit 0.4.0 wheel with
protobuf 6.33.5. Wheel SHA-256:

- llm-sketchkit: `56bb492306a2802940ba0e1eb78b59c61943a5171decaa444fc551fe13bcaae2`.
- protobuf: `a5cb85982d95d906df1e2210e58f8e4f1e3cdc088e52c921a041f9c9a0386de5`.

All 19 installed sketchkit package files match the published wheel. The
[portable setup](README.md) installs these same released versions.

## Commands

From the repository root, using the retained release-only environment:

```sh
PYTHON="$HOME/.cache/sketchkit-heavy-hitters-runtime-20261130-r1/venv/bin/python"
TRACE="$HOME/.cache/cc-traces-weka-20261106/raw/traces.jsonl"
env -u PYTHONPATH -u PYTHONHOME PYTHONDONTWRITEBYTECODE=1 nice -n 10 "$PYTHON" \
  examples/heavy-hitters/trace_session_hours.py --trace "$TRACE" \
  --out "$HOME/.cache/sketchkit-session-hours-evidence-20261130-r1"
env -u PYTHONPATH -u PYTHONHOME PYTHONDONTWRITEBYTECODE=1 nice -n 10 "$PYTHON" \
  examples/heavy-hitters/trace_session_hours.py --trace "$TRACE" \
  --out "$HOME/.cache/sketchkit-session-hours-evidence-20261130-r2"
nice -n 10 "$PYTHON" examples/heavy-hitters/count_session_hours.py \
  --trace "$TRACE" \
  --report "$HOME/.cache/sketchkit-session-hours-evidence-20261130-r1/REPORT.json" \
  --report "$HOME/.cache/sketchkit-session-hours-evidence-20261130-r2/REPORT.json" \
  --out "$HOME/.cache/sketchkit-session-hours-exact.json"
```

Use fresh output paths when repeating. The sketch script checks the pinned trace
SHA-256. The exact counter independently parses and groups requests, constructs
the public session aliases with stdlib HMAC, and compares every key with both
reports. It imports neither the sketch nor the example's traversal/binning code.
Both implementations preserve decimal hour boundaries without float rounding.

## Results And Field Map

| Quantity | Result | REPORT.json field |
| --- | ---: | --- |
| Parent sessions | 233 | sessions |
| Distinct session-hours | 1,028 | distinct_session_hours |
| Physical requests | 60,996 | physical_requests |
| Main / subagent requests | 38,529 / 22,467 | main_requests / subagent_requests |
| Recorded input tokens | 12,631,145,216 | input_tokens |
| Recorded output tokens | 59,758,991 | output_tokens |
| Total weight W | 12,690,904,207 | total_tokens |
| Tracked entries / capacity | 256 / 256 | tracked_session_hours / capacity |
| All intervals checked | 1,028 | bounds_checked |
| Interval violations | 0 | interval_violations |
| Maximum interval width | 32,068,603 | max_interval_width |
| W/256 bound | 49,573,844.55859375 | width_bound numerator / denominator |
| Strict 1% threshold | 126,909,042.07 | threshold numerator / denominator |
| Certain / true heavy hitters | 1 / 1 | certain_heavy_hitters / true_heavy_hitters lengths |
| True heavy hitters not certified | 0 | true_heavy_not_certified length |
| False certain heavy hitters | 0 | false_certain_heavy_hitters |
| Top-10 exact total | 1,009,422,249 | top_10_exact_share numerator |
| Top-10 exact share | 7.953903% | top_10_exact_share numerator / denominator |
| Serialized sketch | 5,423 bytes | sketch_bytes |

The exact width check is `32068603 * 256 <= 12690904207`. The prospectively
fixed threshold remains strictly greater than W/100, including for keys whose
intervals straddle it. All 772 untracked keys are included in the interval check.

| Session alias | Trace hour | Exact tokens | Lower bound | Upper bound |
| --- | ---: | ---: | ---: | ---: |
| session-522ce474cef00c21 | 1 | 161,751,921 | 153,733,403 | 185,802,006 |

This is the sole certain and sole true heavy hitter. Its lower bound already
exceeds the threshold. The next-ranked session-hour has 125,483,381 exact tokens,
below the threshold; its interval straddles it, so it is possible but not certain.

## Reproduction And Checks

The two main runs' report, binary sketch, environment, scripts, method document
and initial manifest match byte for byte. Two independent counter runs also
match byte for byte and agree on all 1,028 exact totals, all bounds, threshold
classifications and the top-ten share. Parse/reserialize preserves sketch bytes.

The new example and independent counter have 34 focused tests. The clean Python
source suite passes 475 tests and 63 subtests. Ruff and strict mypy pass for both new
scripts and their tests. Seven altered-source controls are caught: wrong hour
boundary, collapsed hours, omitted output weight, upper bound used as certainty,
threshold equality included, omitted width check, and collapsed parent identity.
The clean source tree passes the Go race suite and vet with Go 1.26.11.

See [measurement definitions](SESSION_HOURS.md) for attribution, trace-hour
meaning, source selection and serialization size. Act 1 remains unchanged and
exact because 233 session keys fit below the micro profile's 256 slots.
