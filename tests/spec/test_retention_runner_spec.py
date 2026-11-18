"""Especificación del cambio del runner en el PR B del Sprint 2.

Fuente: SPRINT-02-PLAN §5.4 (`guardian_edge.runner`: pasa su reloj virtual al store;
`JournalChecks.lost` cuenta los ACK `ACCEPTED`; un `AGGREGATED` se cuenta en el resumen),
§5.5 (una re-entrega `DUPLICATE` de un agregado sigue contando como agregada; `lost` suma
`max(0, |AGGREGATED| - Σ count)`; al reabrir para el replay el runner corre
`process_inbox()`),
§4.5 (runner del PR A) y METODOLOGIA §9 (INV-04: replay x3 con hashes de journal iguales).

Cubre: un escenario con más de N `identity.failed` del mismo motivo dentro de una ventana
y un evento posterior al vencimiento. Con el reloj virtual del runner la ventana vence y el
journal tiene los N individuales y un resumen 1.1 con el conteo exacto; `lost` y
`duplicated` siguen en cero y el resultado es determinista. Con el reloj del sistema la
ventana no vencería y no habría resumen: por eso este test prueba que el runner pasa su
reloj.

Actualizado por el especificador del Sprint 3 PR B (segunda pasada): SPRINT-03-PLAN §6.7
(b3cd985) incluye en `RunReport.journal` los derivados y tics del edge (`sim-edge-01`); el
orden y el último evento se comprueban sobre la parte de entrada (`spec.journal_inputs`) y la
parte del edge con `spec.journal_edge_part`.

Las ambigüedades se marcan con `AMBIGÜEDAD R-NN`.
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_contracts import Scenario
from guardian_contracts import validate_scenario as _validate
from guardian_edge.runner import run_scenario

pytestmark = pytest.mark.spec

FLOOD = 25  # N por defecto es 20


def _scenario(
    spec: SimpleNamespace,
    reason: str = "bad_pin",
    *,
    expire: bool = True,
    faults: dict[int, str] | None = None,
) -> Scenario:
    data: dict[str, Any] = spec.load_json(spec.s06_path)
    data["id"] = "S91"
    data["name"] = "spec_runner_flood_window"
    data["invariants"] = ["INV-01", "INV-04"]
    events: list[dict[str, Any]] = [
        {
            "at_seconds": i,
            "event_type": "identity.failed",
            "payload": {"method": "nfc_pin", "reason": reason, "attempt_count": 1 + i % 5},
        }
        for i in range(FLOOD)
    ]
    if expire:
        # Después de que vence la ventana de 600 s del primer `identity.failed`.
        events.append(
            {"at_seconds": 700, "event_type": "ignition.changed", "payload": {"ignition_on": True}}
        )
    for index, fault in (faults or {}).items():
        events[index]["fault"] = fault
    data["events"] = events
    return _validate(data)


def test_runner_journal_has_individuals_and_one_exact_summary(
    spec: SimpleNamespace, tmp_path: Path
) -> None:
    report = run_scenario(_scenario(spec), replays=3, data_dir=tmp_path)
    spec.journal_edge_part(report.journal)
    journal = spec.journal_inputs(report.journal)
    failed = [e for e in journal if e.event_type == "identity.failed"]
    individuals = [e for e in failed if "aggregate" not in e.payload]
    summaries = [e for e in failed if "aggregate" in e.payload]
    assert len(individuals) == 20
    assert len(summaries) == 1
    summary = summaries[0]
    assert summary.schema_version == "1.1"
    aggregate = summary.payload["aggregate"]
    assert aggregate["count"] == FLOOD - 20
    assert aggregate["window_s"] == 600
    # El resumen ocupa la secuencia del primer agregado (el 21.º entregado).
    assert summary.sequence == individuals[-1].sequence + 1
    assert [e.event_type for e in journal][-1] == "ignition.changed"
    seqs = [e.sequence for e in journal]
    assert seqs == sorted(seqs)


def test_runner_checks_count_only_accepted_acks(spec: SimpleNamespace, tmp_path: Path) -> None:
    """`lost` cuenta los ACK `ACCEPTED` que faltan; los `AGGREGATED` no son pérdidas."""
    report = run_scenario(_scenario(spec, "locked_out"), replays=3, data_dir=tmp_path)
    checks = report.journal_checks
    assert checks.lost == 0
    assert checks.duplicated == 0
    assert checks.in_sequence_order is True
    assert checks.integrity_ok is True


def test_runner_with_aggregation_is_deterministic(spec: SimpleNamespace) -> None:
    """INV-04: el `event_id` del resumen es determinista, así que los hashes coinciden."""
    report = run_scenario(_scenario(spec), replays=3)
    assert report.deterministic is True
    assert len(report.journal_hashes) == 3
    assert len(set(report.journal_hashes)) == 1


def test_runner_without_expiry_gets_the_summary_from_the_reopen(
    spec: SimpleNamespace, tmp_path: Path
) -> None:
    """§5.5: al reabrir para el replay, el runner corre `process_inbox()` antes de leer; el
    resumen que deja el arranque (que cierra la ventana abierta) llega al journal."""
    report = run_scenario(_scenario(spec, expire=False), replays=1, data_dir=tmp_path)
    failed = [e for e in report.journal if e.event_type == "identity.failed"]
    summaries = [e for e in failed if "aggregate" in e.payload]
    assert len(failed) == 21
    assert [s.payload["aggregate"]["count"] for s in summaries] == [FLOOD - 20]
    assert report.journal_checks.lost == 0
    assert report.journal_checks.duplicated == 0


@pytest.mark.parametrize("fault", ["duplicate", "crash_after_commit"])
def test_redelivered_aggregate_still_counts_as_aggregated(
    spec: SimpleNamespace, tmp_path: Path, fault: str
) -> None:
    """ADV-0005-58: la segunda entrega de un agregado es `DUPLICATE` pero sigue contando
    como agregada; ni `lost` ni el conteo cambian."""
    report = run_scenario(_scenario(spec, faults={22: fault}), replays=3, data_dir=tmp_path)
    checks = report.journal_checks
    assert checks.lost == 0
    assert checks.duplicated == 0
    assert checks.integrity_ok is True
    summaries = [e for e in report.journal if "aggregate" in e.payload]
    assert sum(s.payload["aggregate"]["count"] for s in summaries) == FLOOD - 20
    assert report.deterministic is True


def test_crash_before_commit_of_an_aggregate_loses_nothing(
    spec: SimpleNamespace, tmp_path: Path
) -> None:
    """La fuente re-entrega el agregado que no se confirmó; al arrancar la cuota sigue
    (§5.5), así que vuelve a ser agregado y el total sigue siendo exacto."""
    report = run_scenario(
        _scenario(spec, faults={22: "crash_before_commit"}), replays=3, data_dir=tmp_path
    )
    assert report.journal_checks.lost == 0
    assert report.journal_checks.duplicated == 0
    failed = [e for e in report.journal if e.event_type == "identity.failed"]
    assert sum("aggregate" not in e.payload for e in failed) == 20
    summaries = [e for e in failed if "aggregate" in e.payload]
    assert sum(s.payload["aggregate"]["count"] for s in summaries) == FLOOD - 20
