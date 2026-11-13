"""Especificación del cambio del runner en el PR B del Sprint 2.

Fuente: SPRINT-02-PLAN §5.4 (`guardian_edge.runner`: pasa su reloj virtual al store;
`JournalChecks.lost` cuenta los ACK `ACCEPTED`; un `AGGREGATED` se cuenta en el resumen),
§4.5 (runner del PR A) y METODOLOGIA §9 (INV-04: replay x3 con hashes de journal iguales).

Cubre: un escenario con más de N `identity.failed` del mismo motivo dentro de una ventana
y un evento posterior al vencimiento. Con el reloj virtual del runner la ventana vence y el
journal tiene los N individuales y un resumen 1.1 con el conteo exacto; `lost` y
`duplicated` siguen en cero y el resultado es determinista. Con el reloj del sistema la
ventana no vencería y no habría resumen: por eso este test prueba que el runner pasa su
reloj.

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


def _scenario(spec: SimpleNamespace, reason: str = "bad_pin", *, expire: bool = True) -> Scenario:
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
    data["events"] = events
    return _validate(data)


def test_runner_journal_has_individuals_and_one_exact_summary(
    spec: SimpleNamespace, tmp_path: Path
) -> None:
    report = run_scenario(_scenario(spec), replays=3, data_dir=tmp_path)
    journal = report.journal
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


def test_runner_without_expiry_leaves_no_summary_in_the_journal(
    spec: SimpleNamespace, tmp_path: Path
) -> None:
    """AMBIGÜEDAD R-09: si el escenario termina con la ventana abierta, el journal del
    recorrido (`report.journal`) no tiene resumen: el runner no fuerza el cierre y el
    resumen saldría al próximo `open()`. Los agregados tampoco cuentan como perdidos."""
    trimmed = _scenario(spec, expire=False)
    report = run_scenario(trimmed, replays=1, data_dir=tmp_path)
    failed = [e for e in report.journal if e.event_type == "identity.failed"]
    assert len(failed) == 20
    assert all("aggregate" not in e.payload for e in failed)
    assert report.journal_checks.lost == 0
