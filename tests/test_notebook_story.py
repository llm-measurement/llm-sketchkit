# SPDX-License-Identifier: Apache-2.0
# Code authors: Vijay and Codex
"""Exercise the three-day notebook cells without notebook-only extras."""

import ast
import builtins
import csv
import hashlib
import importlib.util
import io
import json
import math
import os
import secrets
import statistics
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
PATHS = (
    ROOT / "examples/go-to-python/go-to-python.ipynb",
    ROOT / "examples/colab/who-burned-the-tokens.ipynb",
)
CSV = ROOT / "examples/data/semianalysis-session-tokens.csv"
CSV_SHA256 = "7f31bfbc74e805ef64cdfa650e01a1d236c083346a3e7967500559f7a2d03462"


def cells(path: Path) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = json.loads(path.read_text())["cells"]
    return result


def sources(path: Path) -> dict[str, str]:
    return {cell["id"]: "".join(cell["source"]) for cell in cells(path)}


def data_tree(source: str) -> ast.Module:
    tree = ast.parse(source)
    tree.body = [
        node
        for node in tree.body
        if not isinstance(node, ast.Expr)
        and not (
            isinstance(node, ast.Import)
            and any(
                n.name.split(".")[0] in {"pandas", "matplotlib"} for n in node.names
            )
        )
        and not (
            isinstance(node, ast.ImportFrom)
            and (node.module or "").split(".")[0] == "IPython"
        )
    ]
    return tree


def notebook_data(secret_text: str | None = None) -> dict[str, Any]:
    text = sources(PATHS[0])
    state: dict[str, Any] = {}
    exec(compile(data_tree(text["setup"]), str(PATHS[0]), "exec"), state)
    if secret_text is not None:
        state["secret_text"] = secret_text
        state["secret"] = state["keyed_hash"].Secret(secret_text.encode("ascii"))
    raw = ast.parse(text["request-log"])
    boundary = next(
        i
        for i, node in enumerate(raw.body)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(t, ast.Name) and t.id == "daily_frames" for t in node.targets
        )
    )
    raw.body = [
        node
        for node in raw.body[:boundary]
        if not (
            isinstance(node, ast.For)
            and isinstance(node.target, ast.Name)
            and node.target.id == "row"
        )
    ]
    exec(compile(raw, str(PATHS[0]), "exec"), state)
    for name in ("source-hashes", "answer"):
        exec(compile(data_tree(text[name]), str(PATHS[0]), "exec"), state)
    return state


@pytest.mark.parametrize("path", PATHS)
def test_notebook_story_order_and_clear_outputs(path: Path) -> None:
    notebook, text = cells(path), sources(path)
    ids = [cell["id"] for cell in notebook]
    assert len(ids) == len(set(ids))
    order = [
        "setup",
        "request-log",
        "cardinality",
        "demand-rank",
        "demand-overlay",
        "exact-answer",
        "source-hashes",
        "answer",
        "top-ten",
        "merge",
        "threshold",
        "resources",
        "state-plot",
        "inside-service",
        "appendix",
        "limits",
    ]
    assert [ids.index(n) for n in order] == sorted(ids.index(n) for n in order)
    for cell in notebook:
        if cell["cell_type"] == "code":
            assert cell["execution_count"] is None and cell["outputs"] == []
        elif cell["id"] != "limits":
            assert len("".join(cell["source"]).strip().split("\n\n")) <= 2
    assert "200_000" in text["setup"]
    assert "secrets.token_hex(32)" in text["setup"]
    assert 'print("ready")' in text["setup"]
    assert "TOKEN_THRESHOLD =" not in "".join(
        v for k, v in text.items() if k != "setup"
    )
    assert 'groupby("user_id")' in text["exact-answer"]
    assert "pd.concat" in text["exact-answer"]
    assert "lower_bound" in text["top-ten"]
    assert "owners = {keyed_hash.hash64" in text["inside-service"]
    assert text["limits"].endswith("llm-sketchkit#limits)")
    for forbidden in ("learning objectives", "What crossed the boundary"):
        assert forbidden not in " ".join(text.values())


def test_colab_is_released_python_only_and_shared_story() -> None:
    local, colab = (sources(path) for path in PATHS)
    assert cells(PATHS[1])[0]["id"] == "install"
    assert "%pip install -q llm-sketchkit==0.4.0 pandas matplotlib" in colab["install"]
    assert "subprocess" not in "".join(colab.values())
    assert "go-roundtrip" not in colab
    for name in local.keys() & colab.keys():
        assert local[name] == colab[name], name
    assert list(local).index("go-roundtrip") > list(local).index("inside-service")


def test_workload_overlap_subagents_and_heavy_tail() -> None:
    state = notebook_data()
    rows = state["rows"]
    assert len(state["preview"]) == 5
    assert len({row["user_id"] for row in state["preview"]}) > 1
    assert any(row["parent_run_id"] for row in state["preview"])
    assert len(state["DAYS"]) == 3 and len(state["shards"]) == 6
    parts = [
        {r["user_id"] for r in rows if (r["day"], r["service"]) == key}
        for key in state["shards"]
    ]
    union = set.union(*parts)
    assert set.intersection(*parts)
    assert sum(map(len, parts)) > len(union) == 750
    parents = {r["run_id"] for r in rows if not r["parent_run_id"]}
    children = [r for r in rows if r["parent_run_id"]]
    assert all(r["parent_run_id"] in parents for r in children)
    assert len(parents) > len(union)
    assert (
        len({sum(r["parent_run_id"] == root for r in children) for root in parents}) > 1
    )
    ordered = sorted(state["exact_tokens"].values(), reverse=True)
    with CSV.open() as stream:
        real = sorted(
            (int(r["total_tokens"]) for r in csv.DictReader(stream)), reverse=True
        )
    share = sum(ordered[: math.ceil(len(ordered) / 100)]) / sum(ordered)
    real_share = sum(real[: math.ceil(len(real) / 100)]) / sum(real)
    assert abs(share - real_share) < 0.005
    for fraction in (0.1, 0.2, 0.5):
        synthetic_share = sum(ordered[: math.ceil(len(ordered) * fraction)]) / sum(
            ordered
        )
        trace_share = sum(real[: math.ceil(len(real) * fraction)]) / sum(real)
        assert abs(synthetic_share - trace_share) < 0.01
    assert 27_000 <= len(rows) <= 30_000 and len(set(ordered[:10])) == 10
    assert 0 < sum(v > state["TOKEN_THRESHOLD"] for v in ordered) < len(union) // 10
    assert [
        len({r["user_id"] for r in rows if r["day"] <= day}) for day in state["DAYS"]
    ] == [600, 675, 750]


def test_data_cells_do_not_import_notebook_extras(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = builtins.__import__

    def without_extras(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.split(".")[0] in {"IPython", "matplotlib", "pandas"}:
            raise ModuleNotFoundError(name)
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_extras)
    assert notebook_data()["rows"]


def test_daily_files_bounds_threshold_top_ten_and_privacy() -> None:
    state = notebook_data()
    exact, tokens = state["exact_tokens"], state["tokens"]
    for key, value in exact.items():
        assert tokens.lower_bound_hash(key) <= value <= tokens.upper_bound_hash(key)
        if tokens.lower_bound_hash(key) > state["TOKEN_THRESHOLD"]:
            assert value > state["TOKEN_THRESHOLD"]
    near = state["keys"]["person0306@example.test"]
    assert exact[near] == 201_500
    assert (
        tokens.lower_bound_hash(near)
        <= state["TOKEN_THRESHOLD"]
        < tokens.upper_bound_hash(near)
    )
    assert {i.hash for i in state["heavy_items"]} == set(
        sorted(exact, key=lambda k: -exact[k])[:10]
    )
    assert len(state["daily_raw_paths"]) == len(state["daily_sketch_paths"]) == 3
    users, restored = state["sketches"]()
    for day in state["DAYS"]:
        raw = state["daily_raw_paths"][day].read_text().splitlines()
        assert set(json.loads(raw[0])) == set(state["RAW_FIELDS"])
        assert all(json.loads(line)["ts"].startswith(day) for line in raw)
        with ZipFile(state["daily_sketch_paths"][day]) as bundle:
            assert set(bundle.namelist()) == {"users.pb", "tokens.pb"}
            users.merge(state["hllpp"].parse(bundle.read("users.pb")))
            restored.merge(state["frequentitems"].parse(bundle.read("tokens.pb")))
    assert users.marshal_binary() == state["users"].marshal_binary()
    assert restored.marshal_binary() == tokens.marshal_binary()
    assert state["secret_text"].encode() not in state["all_summary_bytes"]
    assert all(raw_id not in state["all_summary_bytes"] for raw_id in state["raw_ids"])
    assert len(tokens) <= tokens.map_size() == 512 < len(exact)
    assert sum(p.estimate() for p in state["by_day"].values()) > users.estimate()
    exec(
        compile(data_tree(sources(PATHS[0])["inside-service"]), str(PATHS[0]), "exec"),
        state,
    )
    assert state["owners"] == {value: key for key, value in state["keys"].items()}


@pytest.mark.parametrize("path", PATHS)
def test_appendix_is_preserved(path: Path) -> None:
    text = sources(path)
    appendix = "\n".join(
        text[name] for name in ("appendix-heading", "appendix", "limits")
    )
    assert hashlib.sha256(appendix.encode()).hexdigest() == (
        "5780599328b9338acb606e2ce16aac95ffb2e31ad4b1003607b6fa8f7952cca8"
    )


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
    tree.body = tree.body[:-3]
    exec(compile(tree, str(PATHS[0]), "exec"), state)
    rows = state["threshold_rows"]
    assert [r["upper_bound"] for r in rows] == sorted(
        (r["upper_bound"] for r in rows), reverse=True
    )
    assert rows[-1]["group"] == "not certain yet"
    assert any(r["group"] == "certainly above" for r in rows)
    assert state["everyone_else"] + len(rows) == 750
    assert all("threshold" not in r and "people" not in r for r in rows)
    text = sources(PATHS[0])["threshold"]
    assert text.index("Threshold, fixed") < text.index("display(pd.DataFrame")
    assert text.index("Everyone else:") > text.index("display(pd.DataFrame")


def test_workload_is_independent_of_ephemeral_secret() -> None:
    first, second = notebook_data("1" * 64), notebook_data("2" * 64)
    assert first["rows"] == second["rows"] and first["keys"] != second["keys"]


def test_timestamps_cover_each_whole_day_uniformly_without_idle_gaps() -> None:
    state = notebook_data()
    for day in state["DAYS"]:
        seconds = [
            int(row["ts"][11:13]) * 3600
            + int(row["ts"][14:16]) * 60
            + int(row["ts"][17:19])
            for row in state["rows"]
            if row["day"] == day
        ]
        assert seconds == sorted(seconds)
        assert seconds[0] == 0 and seconds[-1] == 86_399
        assert max(b - a for a, b in zip(seconds[:-1], seconds[1:], strict=True)) <= 10
        hourly = Counter(second // 3600 for second in seconds)
        assert set(hourly) == set(range(24))
        assert max(hourly.values()) - min(hourly.values()) <= 1


def test_top_five_are_varied_without_a_hard_intensity_cap() -> None:
    state = notebook_data()
    ordered = sorted(state["exact_tokens"].values(), reverse=True)
    assert len(set(ordered[:10])) == 10
    assert ordered[0] / ordered[4] >= 1.5
    assert statistics.pstdev(ordered[:5]) / statistics.mean(ordered[:5]) >= 0.15
    setup = ast.parse(sources(PATHS[0])["setup"])
    generator = next(
        node
        for node in setup.body
        if isinstance(node, ast.FunctionDef) and node.name == "requests"
    )
    assert not any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "min"
        for node in ast.walk(generator)
    )


@pytest.mark.parametrize("path", PATHS)
def test_state_plot_has_three_key_views_log_scale_and_no_truncated_axis(
    path: Path,
) -> None:
    state = notebook_data()
    source = sources(path)["state-plot"]
    tree = ast.parse(source)
    boundary = next(
        i
        for i, node in enumerate(tree.body)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Tuple) for target in node.targets)
    )
    tree.body = tree.body[:boundary]
    exec(compile(tree, str(path), "exec"), state)
    assert state["exact_counter_rows"] == [
        {"day": "2026-12-01", "people": 600, "sessions": 600, "runs": 9526},
        {"day": "2026-12-02", "people": 675, "sessions": 1200, "runs": 19110},
        {"day": "2026-12-03", "people": 750, "sessions": 1800, "runs": 28614},
    ]
    assert state["counter_capacity"] == 512
    assert 'ax.set_yscale("log")' in source
    assert "per key view" in source
    assert "Exact state grows with keys" in source
    assert "ylim" not in source
    annotations = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "annotate"
    ]
    capacity_annotation = next(
        node for node in annotations if "counter_capacity" in ast.unparse(node.args[0])
    )
    offset = next(
        keyword.value
        for keyword in capacity_annotation.keywords
        if keyword.arg == "xytext"
    )
    assert ast.literal_eval(offset)[1] > 0


def test_threshold_and_all_intervals_across_200_random_secrets() -> None:
    state = notebook_data()
    truth: Counter[str] = Counter()
    for row in state["rows"]:
        truth[row["user_id"]] += row["input_tokens"] + row["output_tokens"]
    top_ten = set(sorted(truth, key=lambda k: -truth[k])[:10])
    for _ in range(200):
        secret_text = secrets.token_hex(32)
        secret = state["keyed_hash"].Secret(secret_text.encode("ascii"))
        keys = {
            u: state["keyed_hash"].hash64(
                secret,
                state["keyed_hash"].USER_V1,
                state["canon"].canonicalize_text_v1(u),
            )
            for u in truth
        }
        parts = {key: state["sketches"]() for key in state["shards"]}
        daily = {day: state["sketches"]() for day in state["DAYS"]}
        for row in state["rows"]:
            users, tokens = parts[row["day"], row["service"]]
            users.add_hash(keys[row["user_id"]])
            tokens.add_hash(
                keys[row["user_id"]], row["input_tokens"] + row["output_tokens"]
            )
            daily[row["day"]][0].add_hash(keys[row["user_id"]])
            daily[row["day"]][1].add_hash(
                keys[row["user_id"]], row["input_tokens"] + row["output_tokens"]
            )
        merged_users, sketch = state["sketches"]()
        added_daily = 0.0
        for day in state["DAYS"]:
            users, tokens = daily[day]
            merged_users.merge(state["hllpp"].parse(users.marshal_binary()))
            sketch.merge(state["frequentitems"].parse(tokens.marshal_binary()))
            added_daily += users.estimate()
        assert added_daily > merged_users.estimate()
        assert sketch.total_weight() == sum(truth.values())
        assert len(sketch) <= sketch.map_size() == 512
        for user, value in truth.items():
            lower, upper = (
                sketch.lower_bound_hash(keys[user]),
                sketch.upper_bound_hash(keys[user]),
            )
            assert lower <= value <= upper
            if lower > state["TOKEN_THRESHOLD"]:
                assert value > state["TOKEN_THRESHOLD"]
        near = keys["person0306@example.test"]
        assert (
            sketch.lower_bound_hash(near)
            <= state["TOKEN_THRESHOLD"]
            < sketch.upper_bound_hash(near)
        )
        found = sketch.frequent_items(state["frequentitems"].NO_FALSE_NEGATIVES)[:10]
        assert {i.hash for i in found} == {keys[u] for u in top_ten}
        assert secret_text.encode() not in sketch.marshal_binary()


def test_pinned_csv_and_explicit_colab_provenance() -> None:
    assert hashlib.sha256(CSV.read_bytes()).hexdigest() == CSV_SHA256
    with CSV.open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len({r["session"] for r in rows}) == 233
    assert sum(int(r["total_tokens"]) for r in rows) == 12_690_904_207
    assert "@" not in CSV.read_text()
    for path in PATHS:
        assert CSV_SHA256 in sources(path)["setup"]
    text = sources(PATHS[1])["colab-real-data"]
    assert "main/examples/data/semianalysis-session-tokens.csv" in text
    assert "candidate CSV fixture (not live HTTPS)" in text
    assert "urlparse(data_url).scheme" in text
    assert "hashlib.sha256(csv_bytes).hexdigest() == CSV_SHA256" in text


def test_derivation_refuses_wrong_trace_before_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = ROOT / "examples/data/derive_session_tokens.py"
    spec = importlib.util.spec_from_file_location("derive_session_tokens", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    trace, output = tmp_path / "wrong.jsonl", tmp_path / "output.csv"
    trace.write_bytes(b"not even JSON\n")
    monkeypatch.setattr(
        "sys.argv", [str(path), "--trace", str(trace), "--out", str(output)]
    )
    with pytest.raises(ValueError, match="trace SHA-256 mismatch"):
        module.main()
    assert not output.exists()


def test_colab_hash_mismatch_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate = tmp_path / "candidate.csv"
    candidate.write_bytes(CSV.read_bytes() + b"\n")
    monkeypatch.setenv("LLM_SKETCHKIT_CANDIDATE_CSV", str(candidate))
    monkeypatch.delenv("LLM_SKETCHKIT_SESSION_TOKENS_URL", raising=False)
    state = dict(os=os, Path=Path, hashlib=hashlib, CSV_SHA256=CSV_SHA256, io=io)
    with pytest.raises(AssertionError):
        exec(sources(PATHS[1])["colab-real-data"], state)


def test_colab_default_fetch_is_https_and_checksum_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LLM_SKETCHKIT_CANDIDATE_CSV", raising=False)
    monkeypatch.delenv("LLM_SKETCHKIT_SESSION_TOKENS_URL", raising=False)
    urls: list[str] = []

    def fetch(url: str, timeout: int) -> io.BytesIO:
        urls.append(url)
        assert timeout == 30
        return io.BytesIO(CSV.read_bytes())

    monkeypatch.setattr("urllib.request.urlopen", fetch)
    state: dict[str, Any] = dict(
        os=os,
        Path=Path,
        hashlib=hashlib,
        CSV_SHA256=CSV_SHA256,
        io=io,
        pd=SimpleNamespace(
            read_csv=lambda s: list(
                csv.DictReader(io.TextIOWrapper(s, encoding="ascii"))
            )
        ),
    )
    exec(sources(PATHS[1])["colab-real-data"], state)
    assert urls == [
        "https://raw.githubusercontent.com/llm-measurement/llm-sketchkit/"
        "main/examples/data/semianalysis-session-tokens.csv"
    ]
    assert len(state["real_sessions"]) == 233


def test_colab_override_rejects_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_SKETCHKIT_CANDIDATE_CSV", raising=False)
    monkeypatch.setenv(
        "LLM_SKETCHKIT_SESSION_TOKENS_URL", "http://example.test/data.csv"
    )
    with pytest.raises(ValueError, match="HTTPS"):
        exec(sources(PATHS[1])["colab-real-data"], dict(os=os, Path=Path))
