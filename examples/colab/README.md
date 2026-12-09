# Who Burned The Tokens?

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/llm-measurement/llm-sketchkit/blob/main/examples/colab/who-burned-the-tokens.ipynb)

Open the notebook and choose **Runtime > Run all**. Its first cell installs
`llm-sketchkit==0.4.0`, pandas and matplotlib. No Go installation or repository
checkout is needed.

The notebook starts with three days of synthetic JSON logs, compares token demand
with 233 real SemiAnalysis sessions, and answers the same question exactly and
with daily sketch files. It checks bounds, privacy, merged distinct estimates,
and the fixed threshold before comparing disk bytes and counter capacity.
It creates its own temporary hash key without displaying it.

The real overlay downloads a small CSV from public `main` over HTTPS and checks
its pinned SHA-256. [Source, license and derivation](../data/README.md) are recorded
beside the CSV.

## Headless Check

From a fresh clone, using Python 3.11 or later:

```sh
python -m venv .venv-colab
source .venv-colab/bin/activate
python -m pip install llm-sketchkit==0.4.0 pandas matplotlib nbclient nbformat ipykernel
python examples/go-to-python/render.py --check --notebook colab
```

The check executes the actual install cell and every calculation using the
released Python package. It prints the measured wall time and does not save
outputs into the source notebook.

## Candidate Checks

Before a new CSV is on `main`, explicitly select the candidate checked-in file:

```sh
python examples/go-to-python/render.py --check --notebook colab \
  --candidate-csv examples/data/semianalysis-session-tokens.csv
```

This is reported as a candidate fixture, not a live HTTPS check. A pushed
candidate can be checked with `--data-url` and an HTTPS URL pinned to its full
commit SHA; CI uses that form. Both overrides still enforce the notebook's CSV
checksum. The default remains public `main`, not a temporary branch.

See the [local Go-to-Python notebook](../go-to-python/README.md) for the Go
byte-round-trip example, and the [limits](../../README.md#limits).
