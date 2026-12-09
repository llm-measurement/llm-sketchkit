# Go-To-Python Notebook

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/llm-measurement/llm-sketchkit/blob/main/examples/colab/who-burned-the-tokens.ipynb)

Start with three days of request logs, inspect label cardinality, compare token
demand with 233 real SemiAnalysis sessions, and answer "who burned the tokens?"
with pandas and with three merged sketch files. Compare disk bytes and growing
exact counter state with a fixed sketch capacity, then rehash inside the service
to name owners. The Go wire-byte round trip follows the analysis.

## Run It

Install Python 3.11 or later and Go 1.26.11 or later, then from a fresh clone:

```sh
git clone https://github.com/llm-measurement/llm-sketchkit.git
cd llm-sketchkit
python -m venv .venv
source .venv/bin/activate
python -m pip install llm-sketchkit==0.4.0 pandas matplotlib jupyterlab nbclient
jupyter lab examples/go-to-python/go-to-python.ipynb
```

Run the notebook from top to bottom. It generates an ephemeral hash key without
displaying it and invokes the existing Go producer. Generated files stay under
the ignored `examples/go-to-python/generated/` directory.

For a headless run in the same environment:

```sh
python examples/go-to-python/render.py --check
```

This executes every cell, including the real-data checksum, daily file merges,
byte round trips, incompatible-merge refusal, and the exact checks behind the
displayed bounds. It prints the measured wall time and leaves source outputs
cleared. Omit `--check` to export the four actual plots and run metrics under
`~/.cache/sketchkit-notebook-story/`, or supply `--output-dir` explicitly.

The real overlay's [data, provenance and reproduction command](../data/README.md)
are included in the checkout; no full trace download is needed to run the notebook.

The [Colab version](../colab/README.md) uses only the released Python package.
Go and Python use the same [wire format](../../docs/WIRE.md).

See the [limits](../../README.md#limits) and
[security guidance](../../docs/SECURITY_PRIVACY.md).
