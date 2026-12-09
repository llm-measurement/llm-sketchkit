# SemiAnalysis Session Token Totals

Source: [SemiAnalysis, cc-traces-weka-061526](https://huggingface.co/datasets/semianalysisai/cc-traces-weka-061526/tree/42610fc7e9449cde53d41a7aaf43660ae7856214).
Revision: `42610fc7e9449cde53d41a7aaf43660ae7856214`.
License: Apache-2.0; see the repository [LICENSE](../../LICENSE) and [NOTICE](../../NOTICE).
Code authors: Vijay and Codex.

`semianalysis-session-tokens.csv` contains 233 parent-session totals: the sum of
each physical request's `in + out`, including subagent requests under their
parent and never counting wrapper aggregates again, exactly as in
[the heavy-hitters example](../heavy-hitters/README.md).
Only the example's public session aliases and totals are retained, not raw IDs
or request content. The source's `in` measures reconstructed token volume from
64-token blocks. The CSV is a modified, aggregated form of that source.

| Artifact | SHA-256 |
| --- | --- |
| Source `traces.jsonl` | `a9f3345b964f7d9f8b1445f83995fc4b5994f183131b0a108cd21b15cc78f627` |
| Derived CSV | `7f31bfbc74e805ef64cdfa650e01a1d236c083346a3e7967500559f7a2d03462` |

## Reproduce

From the checkout root, with `llm-sketchkit==0.4.0` installed and `TRACE` naming
the downloaded `traces.jsonl` from the pinned revision:

```sh
python examples/data/derive_session_tokens.py --trace "$TRACE"
python examples/data/derive_session_tokens.py --trace "$TRACE" --check
```

The script checks the full source SHA-256 before parsing or writing, reuses the
heavy-hitters attribution, and checks 233 sessions totaling 12,690,904,207 tokens.
The notebook's top-1% share uses the highest `ceil(session_count / 100)` totals.
