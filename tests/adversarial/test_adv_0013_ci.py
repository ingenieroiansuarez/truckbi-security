"""Reproducciones adversariales del CI de G08 y G19 (PR #13, ADV-0013-CI-NN).

Cada test afirma el comportamiento que la documentación promete; los que fallan hoy son
los hallazgos. No modifican código de producción ni workflows.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CI = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf-8"))
GIT = shutil.which("git") or "git"
BASH = shutil.which("bash") or "bash"
LONG = yaml.safe_load((ROOT / ".github/workflows/long-runs.yml").read_text("utf-8"))


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, ROOT / f"tools/{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _plan_diff_command() -> str:
    """El `git diff` exacto que usa el job mutation-plan para elegir los archivos."""
    steps = CI["jobs"]["mutation-plan"]["steps"]
    script = next(s["run"] for s in steps if s.get("id") == "plan")
    match = re.search(r"git (?:-c \S+ )*diff --name-only.*?\)", script, re.DOTALL)
    assert match is not None
    return match.group(0)[:-1].replace("\\\n", " ")


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "a",
        "GIT_AUTHOR_EMAIL": "a@a",
        "GIT_COMMITTER_NAME": "a",
        "GIT_COMMITTER_EMAIL": "a@a",
    }
    return subprocess.run(
        [GIT, *args], cwd=repo, env=env, check=True, capture_output=True, text=True
    ).stdout


def _repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    pkg = repo / "packages/adapters/src/guardian_adapters"
    pkg.mkdir(parents=True)
    _git(repo, "init", "-q")
    body = "".join(f"def f{i}(x):\n    return x + {i}\n\n" for i in range(40))
    (pkg / "store.py").write_text(body, "utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    return repo, _git(repo, "rev-parse", "HEAD").strip()


def _changed(repo: Path, base: str) -> list[str]:
    out = subprocess.run(
        [BASH, "-c", _plan_diff_command()],
        cwd=repo,
        env={**os.environ, "BASE_SHA": base},
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line for line in out.splitlines() if line]


def test_adv_0013_ci_01_a_renamed_and_edited_source_is_still_mutated(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    pkg = "packages/adapters/src/guardian_adapters"
    _git(repo, "mv", f"{pkg}/store.py", f"{pkg}/store_v2.py")
    path = repo / pkg / "store_v2.py"
    path.write_text(path.read_text("utf-8").replace("x + 3\n", "x - 3\n"), "utf-8")
    _git(repo, "commit", "-qam", "renombra y cambia")
    assert _changed(repo, base) == [f"{pkg}/store_v2.py"]


def test_adv_0013_ci_02_a_non_ascii_source_name_reaches_the_gate_unquoted(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    source = "packages/adapters/src/guardian_adapters/señal.py"
    (repo / source).write_text("def g(x):\n    return x * 2\n", "utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "nuevo")
    files = _changed(repo, base)
    assert files == [source]
    check = _load("check_mutation")
    assert check.mutant_glob(files[0]) is not None


@pytest.mark.parametrize("source", sorted(_load("check_mutation").EXEMPT))
def test_adv_0013_ci_03_a_a_pr_that_only_touches_an_exempt_file_is_not_red(
    tmp_path: Path, source: str
) -> None:
    # Lo que hace el job mutation cuando ningún trozo subió .meta (archivo sin mutantes).
    shards = _load("g08_shards")
    check = _load("check_mutation")
    (tmp_path / "g08-parts").mkdir()
    assert shards.main(["merge", str(tmp_path / "mutants")]) == 0
    assert check.main(["--mutants", str(tmp_path / "mutants"), "--only", source]) == 0


def test_adv_0013_ci_04_f_load_profiles_do_not_run_at_the_same_time() -> None:
    # ADR-0015: G19 espera a los demás para medir sin contención en el runner propio.
    jobs = CI["jobs"]
    load_needs = set(jobs["load"]["needs"])
    p3_needs = set(jobs["load-p3"]["needs"])
    assert "load" in p3_needs or "load-p3" in load_needs


def test_adv_0013_ci_05_f_full_mutation_has_the_memory_cap_of_the_pr_shards() -> None:
    # El PR documenta que sin `ulimit -v` un mutante llena los 16 GB y GitHub apaga el runner;
    # la corrida completa (long-runs.yml, cierre de sprint) muta los mismos archivos.
    steps = LONG["jobs"]["mutation"]["steps"]
    assert any("ulimit -v" in s.get("run", "") for s in steps)


def test_adv_0013_ci_06_b_default_shard_size_is_the_documented_600() -> None:
    # QUALITY_GATES G08: "trozos de a lo sumo 600 mutantes". Ningún test fija el valor por
    # omisión que usa el workflow (`plan` sin --per-shard); 6000 sobrevive a la suite.
    shards = _load("g08_shards")
    assert shards.DEFAULT_PER_SHARD == 600
