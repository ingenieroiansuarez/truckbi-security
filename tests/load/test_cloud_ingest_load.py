"""L7, perfil P4 (QUALITY_GATES §3): 250 dispositivos contra la nube mock, con k6 en Docker.

p95 de `events:batch` ≤ 300 ms (por 2 en runner alojado), 0 duplicados aplicados, 0 cruces de
tenant y menos de 0,1 % de errores, en cada una de 5 corridas; y la regla de regresión de la §0
contra la línea base. Corre en su propio job; `GUARDIAN_P4_SECONDS` cambia la duración de cada
corrida (60 s en cada PR).
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
PERF = ROOT / "tools" / "perf"
BASELINE = ROOT / "perf" / "baselines" / "cloud-ingest-p4.json"
HOSTED_FACTOR = 2.0
SECONDS = int(os.environ.get("GUARDIAN_P4_SECONDS", "60"))


def _tool(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, PERF / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_250_devices_with_duplicates_retries_and_cross_tenant_probes() -> None:
    reducer = _tool("reducer_load")  # queda en sys.modules: cloud_load usa su bootstrap
    tool = _tool("cloud_load")
    baseline = json.loads(BASELINE.read_text("utf-8"))
    assert baseline["reps"] >= 5
    result = tool.repeated(SECONDS, 5)
    print(json.dumps(result))  # la medida queda en la salida de CI (G19)
    for report in result["runs"]:
        assert report["devices"] == 250
        assert min(report[k] for k in ("duplicated_events_sent", "retried_batches")) > 0
        assert report["cross_tenant_probes"] > 0
        assert tool.failures(report, HOSTED_FACTOR) == []
    assert not reducer.regressed_latency(result["samples"], baseline), (
        f"p95 {result['median']:.1f} ms frente a {baseline['median']:.1f} ms, IC {baseline['ci95']}"
    )
