# SPDX-License-Identifier: Apache-2.0
# Code authors: Vijay and Codex
"""Execute the source notebook and save its two actual plots for documentation."""

import argparse
import base64
import time
from pathlib import Path

import nbformat
from nbclient import NotebookClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="execute without saving plots"
    )
    parser.add_argument("--notebook", choices=("local", "colab"), default="local")
    args = parser.parse_args()
    if args.notebook == "colab" and not args.check:
        parser.error("the Colab notebook is executed with --check")
    root = Path(__file__).resolve().parents[2]
    relative = (
        "examples/go-to-python/go-to-python.ipynb"
        if args.notebook == "local"
        else "examples/colab/who-burned-the-tokens.ipynb"
    )
    notebook = nbformat.read(root / relative, as_version=4)
    if any(cell.get("outputs") for cell in notebook.cells):
        raise RuntimeError("source notebook must not contain executed outputs")
    started = time.monotonic()
    NotebookClient(
        notebook,
        timeout=180,
        kernel_name="python3",
        resources={"metadata": {"path": str(root)}},
    ).execute()
    elapsed = time.monotonic() - started
    plots = [
        output["data"]["image/png"]
        for cell in notebook.cells
        for output in cell.get("outputs", [])
        if "image/png" in output.get("data", {})
    ]
    if len(plots) != 2:
        raise RuntimeError(f"expected two notebook plots, found {len(plots)}")
    if args.check:
        print(f"{relative}: two plots; wall time {elapsed:.3f} seconds")
        return
    target = root / "docs/images"
    target.mkdir(parents=True, exist_ok=True)
    for name, encoded in zip(
        ("distinct-users.png", "token-bounds.png"), plots, strict=True
    ):
        (target / name).write_bytes(base64.b64decode(encoded, validate=True))
        print(f"docs/images/{name}")


if __name__ == "__main__":
    main()
