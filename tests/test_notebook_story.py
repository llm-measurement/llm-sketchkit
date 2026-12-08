# SPDX-License-Identifier: Apache-2.0
# Code authors: Vijay and Codex
"""Keep the two runnable stories aligned without requiring notebook extras."""

import ast
import builtins
import json
import math
import secrets
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
PATHS = (
    ROOT / "examples/go-to-python/go-to-python.ipynb",
    ROOT / "examples/colab/who-burned-the-tokens.ipynb",
)


def cells(path: Path) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = json.loads(path.read_text())["cells"]
    return result


def sources(path: Path) -> dict[str, str]:
    return {cell["id"]: "".join(cell["source"]) for cell in cells(path)}


@pytest.mark.parametrize("path", PATHS)
def test_notebook_story_order_and_clear_outputs(path: Path) -> None:
    notebook = cells(path)
    ids = [cell["id"] for cell in notebook]
    assert len(ids) == len(set(ids))
    order = [
        "setup",
        "request-log",
        "answer",
        "merge",
        "threshold",
        "appendix",
        "limits",
    ]
    assert [ids.index(name) for name in order] == sorted(ids.index(n) for n in order)
    for cell in notebook:
        if cell["cell_type"] == "code":
            assert cell["execution_count"] is None
            assert cell["outputs"] == []
    text = sources(path)
    assert "How many people use this?" in text["request-log"]
    assert "Who burned the tokens?" in text["request-log"]
    assert "An exact answer needs every raw ID, kept." in text["request-log"]
    assert "200_000" in text["setup"]
    assert "TOKEN_THRESHOLD =" not in text["answer"]
    assert "secrets.token_hex(32)" in text["setup"]
    assert 'print("ready")' in text["setup"]
    assert text["limits"].endswith("llm-sketchkit#limits)")
    assert "learning objectives" not in " ".join(text.values()).lower()
    assert "What crossed the boundary" not in " ".join(text.values())


def test_colab_is_released_python_only_and_shared_story() -> None:
    local, colab = (sources(path) for path in PATHS)
    assert cells(PATHS[1])[0]["id"] == "install"
    assert "%pip install -q llm-sketchkit==0.4.0 pandas matplotlib" in colab["install"]
    assert "subprocess" not in "".join(colab.values())
    assert "go-roundtrip" not in colab
    for name in local.keys() & colab.keys():
        assert local[name] == colab[name], name
    assert list(local).index("go-roundtrip") > list(local).index("threshold")


def notebook_data(secret_text: str | None = None) -> dict[str, Any]:
    text = sources(PATHS[0])
    setup = ast.parse(text["setup"])
    # Execute the actual data/library cells, leaving optional plotting to nbclient.
    setup.body = [
        node
        for node in setup.body
        if not isinstance(node, ast.Expr)
        and not (
            isinstance(node, ast.Import)
            and any(
                name.name.startswith(("matplotlib", "pandas")) for name in node.names
            )
        )
        and not (
            isinstance(node, ast.ImportFrom)
            and (node.module or "").split(".")[0] == "IPython"
        )
    ]
    answer = ast.parse(text["answer"])
    boundary = next(
        i
        for i, node in enumerate(answer.body)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "distinct"
            for target in node.targets
        )
    )
    answer.body = answer.body[:boundary]
    namespace: dict[str, Any] = {}
    exec(compile(setup, str(PATHS[0]), "exec"), namespace)
    if secret_text is not None:
        namespace["secret_text"] = secret_text
        namespace["secret"] = namespace["keyed_hash"].Secret(
            secret_text.encode("ascii")
        )
    exec(compile(answer, str(PATHS[0]), "exec"), namespace)
    return namespace


def test_workload_overlap_subagents_and_heavy_tail() -> None:
    state = notebook_data()
    preview = ast.parse(sources(PATHS[0])["request-log"])
    preview.body = preview.body[:1]
    exec(compile(preview, str(PATHS[0]), "exec"), state)
    assert len(state["preview"]) == 8
    assert len({row["user_id"] for row in state["preview"]}) > 1
    assert any(row["parent_run_id"] for row in state["preview"])
    rows = state["rows"]
    assert len(state["shards"]) == 4
    users_by_shard = {
        key: {row["user_id"] for row in rows if (row["day"], row["service"]) == key}
        for key in state["shards"]
    }
    union = set.union(*users_by_shard.values())
    assert sum(map(len, users_by_shard.values())) > len(union)
    assert set.intersection(*users_by_shard.values())
    parents = {row["run_id"] for row in rows if not row["parent_run_id"]}
    children = [row for row in rows if row["parent_run_id"]]
    assert all(row["parent_run_id"] in parents for row in children)
    assert len(parents) > len(union)
    totals = state["exact_tokens"]
    hot = {
        key: value for key, value in totals.items() if value > state["TOKEN_THRESHOLD"]
    }
    assert 0 < len(hot) < len(union) // 10
    ordered = sorted(totals.values(), reverse=True)
    share = sum(ordered[: math.ceil(len(totals) / 100)]) / sum(ordered)
    assert 1 / 3 <= share <= 1 / 2
    assert 650 <= len(union) <= 750
    assert 18_000 <= len(rows) <= 22_000
    assert len(set(ordered[:10])) == 10
    assert (
        len({sum(row["parent_run_id"] == root for row in children) for root in parents})
        > 1
    )


def test_data_cells_do_not_import_notebook_extras(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = builtins.__import__

    def without_extras(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.split(".")[0] in {"IPython", "matplotlib", "pandas"}:
            raise ModuleNotFoundError(f"notebook-only dependency: {name}")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_extras)
    assert notebook_data()["rows"]


def test_real_sketch_bounds_threshold_and_id_absence() -> None:
    state = notebook_data()
    exact = state["exact_tokens"]
    tokens = state["tokens"]
    threshold = state["TOKEN_THRESHOLD"]
    flagged = set()
    for item in tokens.items():
        assert item.lower_bound <= exact[item.hash] <= item.upper_bound
        if item.lower_bound > threshold:
            flagged.add(item.hash)
    assert flagged <= {key for key, value in exact.items() if value > threshold}
    near = state["keys"]["person0306@example.test"]
    assert exact[near] == threshold + 1_500
    assert tokens.lower_bound_hash(near) <= threshold < tokens.upper_bound_hash(near)
    for key, value in exact.items():
        assert tokens.lower_bound_hash(key) <= value <= tokens.upper_bound_hash(key)
    raw = state["users"].marshal_binary() + tokens.marshal_binary()
    raw += b"".join(
        sketch.marshal_binary() for pair in state["shards"].values() for sketch in pair
    )
    assert state["secret_text"].encode() not in raw
    for row in state["rows"]:
        for field in ("user_id", "session_id", "run_id", "parent_run_id"):
            if row[field]:
                assert row[field].encode() not in raw


def test_readmes_link_the_colab_notebook() -> None:
    link = (
        "https://colab.research.google.com/github/llm-measurement/"
        "llm-sketchkit/blob/main/examples/colab/who-burned-the-tokens.ipynb"
    )
    for path in (
        ROOT / "README.md",
        PATHS[0].parent / "README.md",
        PATHS[1].parent / "README.md",
    ):
        assert link in path.read_text()


def test_threshold_table_is_sorted_and_surrounding_lines_are_separate() -> None:
    state = notebook_data()
    tree = ast.parse(sources(PATHS[0])["threshold"])
    # Run the actual classification and sort without optional display packages.
    tree.body = tree.body[:-3]
    exec(compile(tree, str(PATHS[0]), "exec"), state)
    rows = state["threshold_rows"]
    upper = [row["upper_bound"] for row in rows]
    assert upper == sorted(upper, reverse=True)
    assert rows[-1]["group"] == "not certain yet"
    assert all(row["group"] == "certainly above" for row in rows[:-1])
    assert all("threshold" not in row and "people" not in row for row in rows)
    assert state["everyone_else"] == 689
    text = sources(PATHS[0])["threshold"]
    assert "Threshold, fixed before any request:" in text
    assert "Everyone else:" in text
    assert text.index("Threshold, fixed") < text.index("display(pd.DataFrame")
    assert text.index("Everyone else:") > text.index("display(pd.DataFrame")


def test_workload_is_independent_of_ephemeral_secret() -> None:
    first = notebook_data("1" * 64)
    second = notebook_data("2" * 64)
    assert first["rows"] == second["rows"]
    assert first["keys"] != second["keys"]


def test_threshold_and_all_intervals_across_200_random_secrets() -> None:
    state = notebook_data()
    updates = [
        (row["user_id"], row["input_tokens"] + row["output_tokens"])
        for row in state["rows"]
    ]
    truth: Counter[str] = Counter()
    for user, weight in updates:
        truth[user] += weight
    for _ in range(200):
        secret = state["keyed_hash"].Secret(secrets.token_hex(32).encode("ascii"))
        sketch = state["frequentitems"].Sketch(
            "small", domain=state["keyed_hash"].USER_V1
        )
        keys = {
            user: state["keyed_hash"].hash64(
                secret,
                state["keyed_hash"].USER_V1,
                state["canon"].canonicalize_text_v1(user),
            )
            for user in truth
        }
        for user, weight in updates:
            sketch.add_hash(keys[user], weight)
        straddles = 0
        for user, value in truth.items():
            lower = sketch.lower_bound_hash(keys[user])
            upper = sketch.upper_bound_hash(keys[user])
            assert lower <= value <= upper
            if lower > state["TOKEN_THRESHOLD"]:
                assert value > state["TOKEN_THRESHOLD"]
            if lower <= state["TOKEN_THRESHOLD"] < upper:
                straddles += 1
        assert straddles > 0
        near = keys["person0306@example.test"]
        assert sketch.lower_bound_hash(near) <= state["TOKEN_THRESHOLD"]
        assert sketch.upper_bound_hash(near) > state["TOKEN_THRESHOLD"]
