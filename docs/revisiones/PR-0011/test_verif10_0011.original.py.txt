"""Pruebas del verificador 10 del PR #11 (Sprint 3, PR B), sobre ``a252512``.

Evidencia para el veredicto de V9-0011-01 (el test unitario nuevo con la fila dañada en el
candidato 0 de ``_resolve``) y para lo revisado sin problema. Todas pasan; si un problema
nuevo apareciera iría ``xfail(strict=True)`` con el motivo. Solo ian puede declarar
inválido un test.

La corrupción de una fila se simula escribiendo la tabla con la conexión del propio store.
Todo es sintético: identificadores, sensores y dispositivos inventados.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import pytest

from _support.events import BOOT, event_id, make_event
from guardian_adapters.sqlite_store import JournalCorrupted, SqliteEventStore
from guardian_contracts import GuardianEvent
from guardian_domain.state import (
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    PowerState,
    SecurityState,
)
from guardian_edge.projection import NS_DERIVED, EdgeIdentity, LiveProjection

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", "sim-edge-01", BOOT)
TAMPER = {"sensor_id": "s1", "kind": "enclosure_open"}
_QUIET: dict[str, Any] = {
    "event_type": "ignition.changed",
    "payload": {"ignition_on": True},
    "source": "teltonika",
}
_REPO = Path(__file__).resolve().parents[2]
_UNIT = (
    "tests/unit/edge/test_projection_hardening.py::"
    "test_a_damaged_inbox_row_on_candidate_0_counts_as_taken"
)


def _initial() -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=T0,
    )


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture
def store(db: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        yield s


def _tamper(eid: int) -> GuardianEvent:
    return make_event(0, eid=eid, event_type="tamper.detected", payload=TAMPER)


def _edge_rows(store: SqliteEventStore) -> list[GuardianEvent]:
    return [e.event for e in store.journal_since() if e.event.device_id == EDGE.device_id]


def _damage(store: SqliteEventStore, eid: UUID) -> None:
    cur = store._live().execute(
        "UPDATE inbox SET raw_sha256 = ? WHERE event_id = ?", ("0" * 64, str(eid))
    )
    assert cur.rowcount == 1, "la fila a dañar no está en el inbox"


def _scenario(store: SqliteEventStore) -> tuple[LiveProjection, UUID, UUID]:
    """El escenario del test unitario nuevo, paso por paso."""
    base = uuid5(NS_DERIVED, f"{event_id(1)}:0")
    later = uuid5(NS_DERIVED, f"{base}:1")
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    store.receive(_tamper(eid=1))
    squatter = make_event(0, eid=50, device_id="evil-01", **_QUIET)
    store.receive(squatter.model_copy(update={"event_id": base}))
    assert store.process_inbox(limit=1) == 1
    _damage(store, base)
    live.catch_up()
    return live, base, later


# ------------------------------------------------- V9-0011-01: el test llega al except


def test_verif10_unit_test_of_v9_01_raises_on_candidate_0(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con un espía: en el escenario del test unitario nuevo ``event_json`` lanza
    ``JournalCorrupted`` justo en el candidato 0 (y solo ahí). El test no pasa por una
    lectura del ocupante como evento ajeno sano."""
    raised: list[UUID] = []
    read: list[UUID] = []
    real = SqliteEventStore.event_json

    def spy(self: SqliteEventStore, eid: UUID) -> dict[str, object] | None:
        read.append(eid)
        try:
            return real(self, eid)
        except JournalCorrupted:
            raised.append(eid)
            raise

    monkeypatch.setattr(SqliteEventStore, "event_json", spy)
    live, base, later = _scenario(store)
    assert raised == [base]
    assert read[0] == base
    assert [e.event_id for e in _edge_rows(store)] == [later]
    assert live.reasons == ("derived_id_taken",)
    # El ``process_inbox`` de ``_store_derived`` ya la apartó; no queda nada en el inbox.
    (quarantined,) = store.quarantined()
    assert str(base).encode() in quarantined.raw
    assert store.process_inbox() == 0


def test_verif10_the_tamper_is_the_only_row_reduced_before_the_damage(
    store: SqliteEventStore,
) -> None:
    """``process_inbox(limit=1)`` mueve la causa (llegó primero) y deja al ocupante en el
    inbox: el orden es el de llegada, no algo accidental del test."""
    base = uuid5(NS_DERIVED, f"{event_id(1)}:0")
    store.receive(_tamper(eid=1))
    squatter = make_event(0, eid=50, device_id="evil-01", **_QUIET)
    store.receive(squatter.model_copy(update={"event_id": base}))
    store.process_inbox(limit=1)
    assert [e.event.event_id for e in store.journal_since()] == [event_id(1)]
    assert store.has_event(base)


def test_verif10_restart_after_v9_01_recognizes_the_derived_on_candidate_1(
    db: Path,
) -> None:
    """Enfoque D: tras el escenario y la cuarentena, reabrir la base y la proyección no
    vuelve a escribir el derivado en el candidato 0, ya libre (V6-0011-02)."""
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        _, _, later = _scenario(s)
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        again = LiveProjection(s, initial=_initial(), edge=EDGE)
        assert [e.event_id for e in _edge_rows(s)] == [later]
        assert again.reasons == ("derived_id_taken",)


def test_verif10_own_derived_damaged_in_the_inbox_is_written_once(
    tmp_path: Path, db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enfoque D: el proceso muere entre ``receive_many`` y ``process_inbox`` de
    ``_store_derived``, y la fila del propio derivado (candidato 0) queda dañada en el
    inbox. Al reiniciar, ``_resolve`` la cuenta como ocupada (el ``except``), el
    ``process_inbox`` de ``_store_derived`` la aparta, y el derivado queda escrito una sola
    vez y con el mismo contenido que en una corrida sin falla."""
    base = uuid5(NS_DERIVED, f"{event_id(1)}:0")
    with SqliteEventStore.open(tmp_path / "ref.sqlite3", boot_id=BOOT) as ref:
        LiveProjection(ref, initial=_initial(), edge=EDGE)
        ref.receive(_tamper(eid=1))
        ref.process_inbox()
        LiveProjection(ref, initial=_initial(), edge=EDGE)
        expected = [(e.event_type, e.payload) for e in _edge_rows(ref)]
    assert expected  # el tamper produce derivados
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        live = LiveProjection(s, initial=_initial(), edge=EDGE)
        s.receive(_tamper(eid=1))
        s.process_inbox()
        real = SqliteEventStore.process_inbox

        def dies(self: SqliteEventStore, limit: int | None = None) -> int:
            # El único de ``catch_up``: el de ``_store_derived``, tras ``receive_many``.
            raise RuntimeError("kill -9 simulado")

        monkeypatch.setattr(SqliteEventStore, "process_inbox", dies)
        with pytest.raises(RuntimeError):
            live.catch_up()
        monkeypatch.setattr(SqliteEventStore, "process_inbox", real)
        assert s.has_event(base)
        assert _edge_rows(s) == []
        _damage(s, base)
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        again = LiveProjection(s, initial=_initial(), edge=EDGE)
        rows = _edge_rows(s)
        assert [(e.event_type, e.payload) for e in rows] == expected
        assert len({e.event_id for e in rows}) == len(rows)
        (quarantined,) = s.quarantined()
        assert str(base).encode() in quarantined.raw
        assert "derived_id_exhausted" not in again.reasons


# ------------------------------------------------- V9-0011-01: mutantes del except

_EXCEPT = """            except JournalCorrupted:
                # Una fila dañada del inbox: ocupa el ID y no es este derivado;
                # ``process_inbox`` la aparta (V7-0011-01).
                continue"""
_H = "            except JournalCorrupted:\n"

_KILLED = {
    # El que genera mutmut para ``continue``.
    "break": _H + "                break",
    # La fila dañada cuenta como libre.
    "free": _H + "                existing = None",
    "free_direct": _H
    + "                if free is None:\n"
    + "                    free = (attempt, candidate)\n"
    + "                continue",
    # Sin ``continue``: ``existing`` sin asignar en el candidato 0.
    "pass": _H + "                pass",
}

# Equivalente: ``_same_derived({}, ...)`` es falso y ``{}`` no es ``None``, así que el
# candidato cuenta como ocupado igual que con ``continue``. No es un defecto de los tests.
_EQUIVALENT = {"empty_dict": _H + "                existing = {}"}


def _run_against(tmp_path: Path, replacement: str) -> subprocess.CompletedProcess[str]:
    src = _REPO / "apps" / "edge" / "src" / "guardian_edge"
    copy = tmp_path / "edge_src" / "guardian_edge"
    shutil.copytree(src, copy, ignore=shutil.ignore_patterns("__pycache__"))
    path = copy / "projection.py"
    text = path.read_text(encoding="utf-8")
    assert text.count(_EXCEPT) == 1, "el except de _resolve cambió: revisar el mutante"
    path.write_text(text.replace(_EXCEPT, replacement), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(copy.parent)}
    probe = subprocess.run(
        [sys.executable, "-c", "import guardian_edge.projection as p; print(p.__file__)"],
        env=env,
        cwd=_REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    assert probe.stdout.strip() == str(path), probe.stdout
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--no-cov", "-p", "no:cacheprovider", _UNIT],
        env=env,
        cwd=_REPO,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("mutant", sorted(_KILLED))
def test_verif10_the_new_unit_test_alone_kills_the_except_mutants(
    tmp_path: Path, mutant: str
) -> None:
    result = _run_against(tmp_path, _KILLED[mutant])
    assert result.returncode == 1, result.stdout[-2000:]
    assert "1 failed" in result.stdout


@pytest.mark.parametrize("mutant", sorted(_EQUIVALENT))
def test_verif10_the_equivalent_mutant_survives(tmp_path: Path, mutant: str) -> None:
    result = _run_against(tmp_path, _EQUIVALENT[mutant])
    assert result.returncode == 0, result.stdout[-2000:]
    assert "1 passed" in result.stdout


# ------------------------------------------------- V10-0011-01 (Info): entrada de _bases


@pytest.mark.xfail(
    strict=True,
    reason="V10-0011-01 (Info): tras un CONFLICT de secuencia, _again vuelve a resolver y el "
    "derivado termina en el candidato 0 (la fila dañada ya se apartó); la entrada "
    "_bases[candidato 1] que creó el primer _resolve no se borra nunca, porque "
    "_store_derived solo hace pop del event_id aceptado. Contradice la nota del "
    "verificador 5 (las entradas se borran cuando el store acepta el candidato)",
)
def test_v10_0011_01_no_stale_base_after_the_own_damaged_derived(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        live = LiveProjection(s, initial=_initial(), edge=EDGE)
        s.receive(_tamper(eid=1))
        s.process_inbox()
        real = SqliteEventStore.process_inbox

        def dies(self: SqliteEventStore, limit: int | None = None) -> int:
            raise RuntimeError("kill -9 simulado")

        monkeypatch.setattr(SqliteEventStore, "process_inbox", dies)
        with pytest.raises(RuntimeError):
            live.catch_up()
        monkeypatch.setattr(SqliteEventStore, "process_inbox", real)
        _damage(s, uuid5(NS_DERIVED, f"{event_id(1)}:0"))
    with SqliteEventStore.open(db, boot_id=BOOT) as s:
        again = LiveProjection(s, initial=_initial(), edge=EDGE)
        assert again._bases == {}
