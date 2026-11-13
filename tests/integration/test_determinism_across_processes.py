"""L2: los IDs y la secuencia de un escenario son idénticos en procesos distintos (ADR-0011)."""

from __future__ import annotations

import subprocess
import sys

from guardian_contracts import load_scenario
from guardian_domain.ids import DeterministicIdGenerator
from guardian_edge.runner import run_scenario


def _python(code: str) -> str:
    return subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()


def test_ids_stable_across_processes() -> None:
    out = _python(
        "from guardian_domain.ids import DeterministicIdGenerator as G;"
        "g=G(424242);print(','.join(str(g.next_uuid()) for _ in range(3)))"
    )
    gen = DeterministicIdGenerator(424242)
    assert out == ",".join(str(gen.next_uuid()) for _ in range(3))


def test_scenario_hash_stable_across_processes(repo_root) -> None:  # type: ignore[no-untyped-def]
    path = repo_root / "scenarios" / "S06_dual_signal_loss_not_theft.json"
    out = _python(
        "import sys;from pathlib import Path;"
        "from guardian_contracts import load_scenario;"
        "from guardian_edge.runner import run_scenario;"
        f"print(run_scenario(load_scenario(Path({str(path)!r})), replays=1).sequence_hashes[0])"
    )
    assert out == run_scenario(load_scenario(path), replays=1).sequence_hashes[0]
