# Who Burned The Tokens?

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/llm-measurement/llm-sketchkit/blob/main/examples/colab/who-burned-the-tokens.ipynb)

Open the notebook and choose **Runtime > Run all**. Its first cell installs
`llm-sketchkit==0.4.0`, pandas and matplotlib. No Go installation or repository
checkout is needed.

The notebook starts with request logs, then computes distinct users, token-heavy
keys and their bounds, serialized size, overlapping service/day merges, and
threshold decisions. It creates its own temporary hash key without displaying it.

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

See the [local Go-to-Python notebook](../go-to-python/README.md) for the Go
byte-round-trip example, and the [limits](../../README.md#limits).
