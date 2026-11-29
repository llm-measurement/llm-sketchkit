# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import io
import os
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = (
    ("ci.yml", "package", "Build distributions"),
    ("release.yml", "build", "Build and validate distributions"),
)
GUARD = """unzip -Z1 dist/*.whl > "$RUNNER_TEMP/wheel-contents.txt"
grep -qx 'llm_sketchkit/sketches_pb2.py' "$RUNNER_TEMP/wheel-contents.txt"
if grep -q '^spec/' "$RUNNER_TEMP/wheel-contents.txt"; then
  echo "Wheel must not contain spec/ files" >&2
  exit 1
fi"""
OLD_GUARD = """unzip -Z1 dist/*.whl | grep -qx 'llm_sketchkit/sketches_pb2.py'
! unzip -Z1 dist/*.whl | grep -q '^spec/'"""


def workflow_step(workflow: tuple[str, str, str]) -> str:
    filename, job, name = workflow
    document = yaml.safe_load((ROOT / ".github/workflows" / filename).read_text())
    return next(
        step["run"] for step in document["jobs"][job]["steps"]
        if step.get("name") == name
    )


def distributions(root: Path, *, forbidden: bool, large: bool = False) -> None:
    dist = root / "dist"
    dist.mkdir()
    with zipfile.ZipFile(dist / "fixture.whl", "w") as wheel:
        wheel.writestr("llm_sketchkit/sketches_pb2.py", "")
        if forbidden:
            wheel.writestr("spec/private.proto", "")
        # Exceed pipe buffers after an early match, so grep -q closes the pipe.
        if large:
            for index in range(20000):
                wheel.writestr(f"llm_sketchkit/padding/{index:05d}-{'x' * 80}", "")
    with tarfile.open(dist / "fixture.tar.gz", "w:gz") as source:
        for name in (
            "scripts/release_metadata.py",
            "scripts/release_assets.py",
            "vectors/sketches/cross_language_hllpp_dense.json",
            "vectors/compat/v0.1.0.json",
            "vectors/summaries/envelope.json",
        ):
            source.addfile(tarfile.TarInfo("fixture/" + name), io.BytesIO())


def run_step(root: Path, step: str, *, pipefail: bool) -> subprocess.CompletedProcess:
    # Only build/install commands are stubbed: archive checks execute unchanged.
    prelude = """python() { printf 'python %s\\n' "$*" >> "$TRACE"; }
tar() { printf 'tar %s\\n' "$*" >> "$TRACE"; command tar "$@"; }
"""
    command = ["bash", "--noprofile", "--norc", "-e"]
    if pipefail:
        command += ["-o", "pipefail"]
    return subprocess.run(
        [*command, "-c", prelude + step + "\nprintf 'step-complete\\n'"],
        cwd=root,
        env=dict(os.environ, RUNNER_TEMP=str(root), TRACE=str(root / "trace")),
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.parametrize("workflow", WORKFLOWS)
@pytest.mark.parametrize("pipefail", (False, True))
@pytest.mark.parametrize("large", (False, True))
@pytest.mark.parametrize("forbidden", (False, True))
def test_workflow_rejects_spec_and_accepts_clean_wheel(
    tmp_path: Path, workflow: tuple[str, str, str], pipefail: bool,
    large: bool, forbidden: bool,
) -> None:
    distributions(tmp_path, forbidden=forbidden, large=large)
    result = run_step(tmp_path, workflow_step(workflow), pipefail=pipefail)
    trace = (tmp_path / "trace").read_text()
    if forbidden:
        assert result.returncode == 1, result.stderr
        assert "Wheel must not contain spec/ files" in result.stderr
        assert "step-complete" not in result.stdout
        assert "tar " not in trace
    else:
        assert result.returncode == 0, result.stderr
        assert "step-complete" in result.stdout
        assert trace.count("tar ") == 4


@pytest.mark.parametrize("workflow", WORKFLOWS)
@pytest.mark.parametrize("pipefail", (False, True))
def test_negated_pipeline_mutant_ignores_bad_wheel(
    tmp_path: Path, workflow: tuple[str, str, str], pipefail: bool,
) -> None:
    distributions(tmp_path, forbidden=True)
    step = workflow_step(workflow)
    assert step.count(GUARD) == 1
    result = run_step(tmp_path, step.replace(GUARD, OLD_GUARD), pipefail=pipefail)
    assert result.returncode == 0, result.stderr
    assert "step-complete" in result.stdout
    assert (tmp_path / "trace").read_text().count("tar ") == 4


@pytest.mark.parametrize("workflow", WORKFLOWS)
def test_quiet_pipeline_mutant_misses_large_bad_wheel(
    tmp_path: Path, workflow: tuple[str, str, str],
) -> None:
    distributions(tmp_path, forbidden=True, large=True)
    probe = subprocess.run(
        ["bash", "-c", "unzip -Z1 dist/*.whl | grep -q '^spec/'; "
         "printf '%s\\n' \"${PIPESTATUS[*]}\""],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    producer, consumer = map(int, probe.stdout.split())
    assert producer != 0 and consumer == 0, probe
    step = workflow_step(workflow).replace(
        "if grep -q '^spec/' \"$RUNNER_TEMP/wheel-contents.txt\"; then",
        "if unzip -Z1 dist/*.whl | grep -q '^spec/'; then",
    )
    result = run_step(tmp_path, step, pipefail=True)
    assert result.returncode == 0, result.stderr
    assert "step-complete" in result.stdout
    assert (tmp_path / "trace").read_text().count("tar ") == 4
