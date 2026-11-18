"""Pruebas del verificador 9 del PR #11 (Sprint 3, PR B), sobre ``9083ded``.

Dos grupos:

- Evidencia para los veredictos de V8-0011-01 (resta de fechas saturada en el tope de
  mantenimiento) y V8-0011-03 (el test unitario de V7-0011-01 llega a la fila dañada), y
  para lo revisado sin problema (pasan).
- Problemas nuevos (V9-0011-NN): ``xfail(strict=True)`` con el motivo. Cada uno falla por
  la aserción del defecto con ``--runxfail``. Solo ian puede declarar inválido un test.

La corrupción de una fila se simula escribiendo la tabla con la conexión del propio store.
Todo es sintético: identificadores, sensores y dispositivos inventados.
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid5

import pytest

from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import JournalCorrupted, SqliteEventStore
from guardian_domain import reducer
from guardian_domain.reducer import InputEvent, reduce
from guardian_domain.state import (
    START_OF_TIME,
    ConnectivityState,
    Context,
    GuardianState,
    HealthState,
    MaintenanceGrant,
    PowerState,
    SecurityState,
    saturating_sub,
)
from guardian_edge.projection import NS_DERIVED, EdgeIdentity, LiveProjection

T0 = datetime(2026, 1, 1, tzinfo=UTC)
EDGE = EdgeIdentity("sim-tenant", "sim-vehicle-01", "sim-edge-01", BOOT)
_DAY = timedelta(hours=24)
_US = timedelta(microseconds=1)
_REPO = Path(__file__).resolve().parents[2]


def _initial(at: datetime = T0) -> GuardianState:
    return GuardianState.initial(
        security=SecurityState.NORMAL,
        connectivity=ConnectivityState.ONLINE,
        power=PowerState.MAIN,
        health=HealthState.HEALTHY,
        context=Context(parked=True, maintenance_window=False, driver_authenticated=False),
        at=at,
    )


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "data" / "journal.sqlite3", boot_id=BOOT) as s:
        yield s


# ------------------------------------------------- evidencia: V8-0011-01 (fechas)


def _old_fits(
    grants: tuple[MaintenanceGrant, ...], t: datetime, until: datetime, limit: timedelta
) -> bool:
    """``_fits`` de ``be1aec4`` (antes de la corrección), sin saturar."""
    spans = [(g.start, g.until) for g in grants] + [(t, until)]
    edges = {x for span in spans for x in span}
    starts = {a for x in edges for a in (x, x - _DAY) if t - _DAY <= a < until}
    return all(
        sum((reducer._overlap(s, u, a) for s, u in spans), timedelta(0)) <= limit for a in starts
    )


def _old_cap_grant(
    grants: tuple[MaintenanceGrant, ...], t: datetime, until: datetime, limit: timedelta
) -> datetime:
    """``_cap_grant`` de ``be1aec4``, con ``_old_fits``."""
    if until <= t:
        return t
    low, high = 0, (until - t) // _US
    while low < high:
        mid = (low + high + 1) // 2
        if _old_fits(grants, t, t + timedelta(microseconds=mid), limit):
            low = mid
        else:
            high = mid - 1
    return t + timedelta(microseconds=low)


def _random_grants(rng: random.Random, t: datetime) -> tuple[MaintenanceGrant, ...]:
    grants = []
    for _ in range(rng.randint(0, 8)):
        start = t - timedelta(seconds=rng.choice([0, 86400, 86399, rng.randint(0, 2 * 86400)]))
        grants.append(
            MaintenanceGrant(None, start, start + timedelta(seconds=rng.randint(1, 14 * 3600)))
        )
    return tuple(grants)


@pytest.mark.parametrize(
    "t",
    [
        T0,
        START_OF_TIME + 3 * _DAY + _US,
        START_OF_TIME + 3 * _DAY,
        datetime(9999, 12, 29, tzinfo=UTC),
    ],
)
def test_verif9_cap_matches_be1aec4_away_from_the_floor(t: datetime) -> None:
    """Donde la versión vieja no desborda (concesiones a 24 h o más del piso), el tope da
    lo mismo: ``_fits``, ``_cap_grant`` y ``_recent_grants``."""
    rng = random.Random(t.toordinal())  # noqa: S311 - datos de prueba, no criptografía
    for _ in range(1500):
        grants = _random_grants(rng, t)
        until = t + timedelta(seconds=rng.randint(0, 15 * 3600))
        limit = timedelta(seconds=rng.choice([12 * 3600, rng.randint(0, 86400)]))
        assert reducer._fits(grants, t, until, limit) == _old_fits(grants, t, until, limit)
        assert reducer._cap_grant(grants, t, until, limit) == _old_cap_grant(
            grants, t, until, limit
        )
        run: Any = SimpleNamespace(t=t, state=SimpleNamespace(maintenance_grants=grants))
        old_recent = tuple(g for g in grants if g.until > t - _DAY)
        assert reducer._recent_grants(run) == old_recent


def test_verif9_saturating_sub_is_plain_sub_inside_the_range() -> None:
    assert saturating_sub(START_OF_TIME + _DAY, _DAY) == START_OF_TIME
    assert saturating_sub(START_OF_TIME + _US, _US) == START_OF_TIME
    assert saturating_sub(START_OF_TIME + _US, 2 * _US) == START_OF_TIME
    assert saturating_sub(START_OF_TIME + _DAY + _US, _DAY) == START_OF_TIME + _US
    assert saturating_sub(T0, _DAY) == T0 - _DAY


def _opened(n: int, window: int, at: datetime, expires: datetime) -> InputEvent:
    payload = {
        "window_id": str(UUID(int=0xA000 + window)),
        "authorized_by": "opr-" + "f" * 32,
        "expires_at": expires.isoformat(timespec="microseconds").replace("+00:00", "Z"),
        "reason": "repair",
    }
    return InputEvent(UUID(int=n), "maintenance.window_opened", n, at, "simulation", payload)


def _closed(n: int, window: int, at: datetime) -> InputEvent:
    payload = {
        "window_id": str(UUID(int=0xA000 + window)),
        "authorized_by": "opr-" + "f" * 32,
        "reason": "done",
    }
    return InputEvent(UUID(int=n), "maintenance.window_closed", n, at, "simulation", payload)


def _relative_run(base: datetime, plan: list[tuple[str, int, int, int]]) -> list[object]:
    """Reduce ``plan`` (tipo, ventana, segundos desde ``base``, duración pedida) y devuelve
    lo concedido en cada paso relativo a ``base``."""
    state = _initial(base)
    out: list[object] = []
    for n, (kind, window, offset, length) in enumerate(plan, start=1):
        at = base + timedelta(seconds=offset)
        if kind == "open":
            event = _opened(n, window, at, at + timedelta(seconds=length))
        else:
            event = _closed(n, window, at)
        step = reduce(state, event)
        state = step.state
        out.append(
            (
                sorted((str(w.window_id), w.until - base) for w in state.maintenance),
                sorted(
                    (str(g.window_id), g.start - base, g.until - base)
                    for g in state.maintenance_grants
                ),
                [type(d).__name__ for d in step.decisions],
            )
        )
    return out


@pytest.mark.parametrize("seed", range(8))
def test_verif9_maintenance_from_year_1_matches_the_shifted_timeline(seed: int) -> None:
    """Desde 0001-01-01T00:00Z el tope da lo mismo que la misma secuencia corrida en 2026:
    saturar en el piso no pierde ningún periodo de 24 h (antes del piso no hay concesiones).
    Con ``be1aec4`` la corrida del año 1 lanza ``OverflowError``."""
    rng = random.Random(seed)  # noqa: S311 - datos de prueba, no criptografía
    plan: list[tuple[str, int, int, int]] = []
    offset = 0
    for _ in range(40):
        offset += rng.choice([0, 1, 3600, 4 * 3600, 11 * 3600, 86399, 86400, rng.randint(0, 90000)])
        kind = "close" if rng.random() < 0.2 else "open"
        length = rng.choice([1, 3600, 12 * 3600, 13 * 3600, rng.randint(1, 100000)])
        plan.append((kind, rng.randint(0, 12), offset, length))
    assert _relative_run(START_OF_TIME, plan) == _relative_run(T0, plan)


# ------------------------------------------------- evidencia: V8-0011-03 (el test unitario)


def test_verif9_unit_scenario_of_v7_01_reaches_the_damaged_row(
    store: SqliteEventStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El escenario de ``test_a_damaged_inbox_row_on_a_later_candidate_counts_as_taken``
    tal como quedó en ``26e4665``, con un espía: ``event_json`` sí lanza
    ``JournalCorrupted`` en el candidato dañado (lo toma el ``except`` de ``_resolve``)."""
    raised: list[UUID] = []
    real = SqliteEventStore.event_json

    def spy(self: SqliteEventStore, event_id: UUID) -> dict[str, object] | None:
        try:
            return real(self, event_id)
        except JournalCorrupted:
            raised.append(event_id)
            raise

    monkeypatch.setattr(SqliteEventStore, "event_json", spy)
    tamper = make_event(
        0,
        eid=1,
        event_type="tamper.detected",
        payload={"sensor_id": "s1", "kind": "enclosure_open"},
    )
    base = uuid5(NS_DERIVED, f"{tamper.event_id}:0")
    later = uuid5(NS_DERIVED, f"{base}:1")
    live = LiveProjection(store, initial=_initial(), edge=EDGE)
    store.receive_many([tamper])
    store.process_inbox()
    squatter = make_event(
        0,
        eid=50,
        device_id="evil-01",
        event_type="ignition.changed",
        payload={"ignition_on": True},
        source="teltonika",
    )
    store.receive(squatter.model_copy(update={"event_id": later}))
    store._live().execute(
        "UPDATE inbox SET raw_sha256 = ? WHERE event_id = ?", ("0" * 64, str(later))
    )
    live.catch_up()
    assert raised == [later]
    edge_rows = [e.event for e in store.journal_since() if e.event.device_id == EDGE.device_id]
    assert [e.event_id for e in edge_rows] == [base]
    assert live.reasons == ()


# ------------------------------------------------- V9-0011-01: mutantes que sobreviven

_EXCEPT = """            except JournalCorrupted:
                # Una fila dañada del inbox: ocupa el ID y no es este derivado;
                # ``process_inbox`` la aparta (V7-0011-01).
                continue"""

_MUTANTS = {
    # Lo que genera mutmut para ``continue``: deja de mirar los candidatos que siguen.
    "break": "            except JournalCorrupted:\n                break",
    # La fila dañada cuenta como libre (lo contrario de lo que dice el nombre del test).
    "free": "            except JournalCorrupted:\n                existing = None",
}

# Los tests de la proyección que entran en la selección de mutmut (tests/unit, tests/spec).
_PROJECTION_TESTS = [
    "tests/unit/edge/test_projection.py",
    "tests/unit/edge/test_projection_hardening.py",
    "tests/unit/edge/test_mutation_targets.py",
    "tests/spec/test_projection_spec.py",
    "tests/spec/test_projection_hardening_spec.py",
]


def _run_tests_against(
    tmp_path: Path, mutant: str, tests: list[str]
) -> subprocess.CompletedProcess[str]:
    src = _REPO / "apps" / "edge" / "src" / "guardian_edge"
    copy = tmp_path / "edge_src" / "guardian_edge"
    shutil.copytree(src, copy, ignore=shutil.ignore_patterns("__pycache__"))
    path = copy / "projection.py"
    text = path.read_text(encoding="utf-8")
    assert text.count(_EXCEPT) == 1, "el except de _resolve cambió: revisar el mutante"
    path.write_text(text.replace(_EXCEPT, _MUTANTS[mutant]), encoding="utf-8")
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
        [sys.executable, "-m", "pytest", "-q", "--no-cov", "-p", "no:cacheprovider", "-x", *tests],
        env=env,
        cwd=_REPO,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.xfail(
    strict=True,
    reason="V9-0011-01: ningún test de tests/unit ni tests/spec pone la fila dañada en el "
    "candidato 0, el único caso en que el except JournalCorrupted de _resolve decide algo. "
    "El test unitario corregido (test_a_damaged_inbox_row_on_a_later_candidate_counts_as_taken) "
    "la pone en el candidato 1, con el 0 ya libre: los mutantes 'continue -> break' (el que "
    "genera mutmut) y 'la fila dañada cuenta como libre' pasan todos los tests de la "
    "proyección; solo los matan tests adversariales, que no entran en G08",
)
@pytest.mark.parametrize("mutant", sorted(_MUTANTS))
def test_v9_0011_01_unit_tests_kill_the_except_mutants(tmp_path: Path, mutant: str) -> None:
    result = _run_tests_against(tmp_path, mutant, _PROJECTION_TESTS)
    assert result.returncode != 0, (
        f"el mutante '{mutant}' del except de _resolve sobrevive a los tests de la "
        f"proyección: {result.stdout.strip().splitlines()[-1]}"
    )


@pytest.mark.parametrize("mutant", sorted(_MUTANTS))
def test_verif9_a_damaged_candidate_0_kills_the_except_mutants(tmp_path: Path, mutant: str) -> None:
    """Control del arnés: con la fila dañada en el candidato 0 (test del verificador 8) los
    dos mutantes sí mueren."""
    target = (
        "tests/adversarial/test_verif8_0011.py::"
        "test_verif8_v7_01_damaged_squatter_on_candidate_0_live"
    )
    result = _run_tests_against(tmp_path, mutant, [target])
    assert result.returncode == 1, result.stdout[-2000:]
    assert "1 failed" in result.stdout
