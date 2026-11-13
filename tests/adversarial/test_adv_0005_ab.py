"""Tests adversariales del PR #5, enfoques A (corrección) y B (calidad de los tests).

Escritos por el adversario A/B (ADV-0005-NN) contra ``feat/sprint-02-retention-budget``.
Cada test marcado ``ROJO`` falla hoy y reproduce un hallazgo: la aserción dice el
comportamiento que pide la documentación (ADR-0012, SPRINT-02-PLAN §5). Datos 100 %
sintéticos.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import pytest

from guardian_adapters import _retention
from guardian_adapters.sqlite_store import ReceiptStatus, SqliteEventStore
from guardian_contracts import GuardianEvent, allowed_sources, serialize_event, validate_event
from guardian_domain.clock import VirtualClock, format_utc
from guardian_domain.retention import RetentionClass, RetentionPolicy

T0 = datetime(2026, 1, 1, tzinfo=UTC)
BOOT = UUID("00000000-0000-4000-8000-0000000005b0")
HEX64 = "0" * 64
PAYLOADS: dict[str, dict[str, Any]] = {
    "identity.failed": {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1},
    "tamper.detected": {"sensor_id": "enclosure-1", "kind": "enclosure_open"},
    "door.opened": {"door": "driver", "sensor_id": "door-driver"},
    "panic.pressed": {"input_id": "panic-under-dash", "mode": "silent"},
    "config.applied": {"config_version": 1, "sha256": HEX64, "signed_by": "key-sim-config"},
}


def _uuid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012x}"


def _source(event_type: str) -> str:
    sources = sorted(allowed_sources(event_type))
    for preferred in ("simulation", "edge"):
        if preferred in sources:
            return preferred
    return sources[0]


def ev(
    seq: int,
    event_type: str = "identity.failed",
    *,
    eid: str | None = None,
    payload: dict[str, Any] | None = None,
    occurred_at: datetime = T0,
    schema_version: str = "1.0",
) -> GuardianEvent:
    return validate_event(
        {
            "schema_version": schema_version,
            "event_id": eid if eid is not None else _uuid(0x5000 + seq),
            "tenant_id": "sim-tenant",
            "device_id": "sim-device-01",
            "vehicle_id": "sim-vehicle-01",
            "boot_id": str(BOOT),
            "sequence": seq,
            "occurred_at": format_utc(occurred_at),
            "clock_uncertainty_ms": 0,
            "event_type": event_type,
            "source": _source(event_type),
            "payload": payload if payload is not None else PAYLOADS[event_type],
        }
    )


def size(event: GuardianEvent) -> int:
    return len(serialize_event(event))


def _open(db: Path, policy: RetentionPolicy | None, clock: Any) -> SqliteEventStore:
    return SqliteEventStore.open(db, boot_id=BOOT, policy=policy, clock=clock)


def _drain(store: SqliteEventStore) -> None:
    while store.process_inbox():
        pass


# ---------------------------------------------------------------------------
# ADV-0005-01 (ROJO): el resumen de una inundación (`identity.failed`/`tamper.detected`)
# se guarda con el límite PROTECTED y ocupa la sub-reserva protegida. ADR-0012: esos dos
# tipos "no pueden ocupar ninguna de las dos". Con el espacio general lleno, cada ventana
# cerrada come reserva hasta que un P0 legítimo (`config.applied`) recibe REFUSED.
# ---------------------------------------------------------------------------


def test_adv_0005_01_flood_summaries_eat_the_protected_reserve(tmp_path: Path) -> None:
    clock: VirtualClock[None] = VirtualClock(T0)
    fill = ev(0, "door.opened")
    config = ev(10_000, "config.applied")
    # Reserva P0 de 2 KiB, sin reserva crítica: holgada para un `config.applied`.
    reserve = 2048
    assert size(config) < reserve
    policy = RetentionPolicy(
        total_bytes=size(fill) + reserve,
        p0_reserve_bytes=reserve,
        critical_reserve_bytes=0,
        flood_individual_limit=1,
    )
    with _open(tmp_path / "j.db", policy, clock) as store:
        assert store.receive(fill).status is ReceiptStatus.ACCEPTED  # general lleno
        # El atacante dispara un `identity.failed` por ventana durante unas horas: con el
        # general lleno ninguno se guarda uno a uno, todos se agregan.
        for window in range(1, 13):
            assert store.receive(ev(window)).status is ReceiptStatus.AGGREGATED
            clock.advance(timedelta(seconds=600))
            store.process_inbox()  # cierra la ventana: el resumen va a la reserva
        state = store.budget()
        # ADR-0012: identity.failed y tamper.detected no pueden ocupar ninguna sub-reserva.
        assert state.by_class[RetentionClass.PROTECTED.value] == 0, (
            f"resúmenes de identity.failed ocupan {state.by_class['protected']} B de la "
            "reserva P0 protegida"
        )
        assert store.receive(config).status is ReceiptStatus.ACCEPTED


# ---------------------------------------------------------------------------
# ADV-0005-02 (ROJO): el `event_id` del resumen es `uuid5(NS público, event_id del primer
# agregado)`. Quien elige `event_id` puede enviar antes un evento con ese id: al cerrar la
# ventana el INSERT del resumen choca con la UNIQUE del inbox y TODA transacción (cada
# `receive` cierra ventanas primero) falla. Un pánico posterior ya no se puede guardar, y
# `open()` (que cierra todas las ventanas) tampoco arranca.
# ---------------------------------------------------------------------------


def test_adv_0005_02_summary_event_id_collision_blocks_every_receive(tmp_path: Path) -> None:
    clock: VirtualClock[None] = VirtualClock(T0)
    policy = RetentionPolicy(flood_individual_limit=1)
    first_aggregated_id = _uuid(0xA2)
    colliding = str(uuid5(_retention._SUMMARY_NAMESPACE, first_aggregated_id))
    db = tmp_path / "j.db"
    with _open(db, policy, clock) as store:
        assert store.receive(ev(0, "door.opened", eid=colliding)).status is ReceiptStatus.ACCEPTED
        assert store.receive(ev(1)).status is ReceiptStatus.ACCEPTED
        assert store.receive(ev(2, eid=first_aggregated_id)).status is ReceiptStatus.AGGREGATED
        clock.advance(timedelta(seconds=600))
        panic = ev(3, "panic.pressed")
        try:
            status = store.receive(panic).status
        except Exception as exc:  # noqa: BLE001 - el hallazgo es justamente que lanza
            pytest.fail(f"un pánico no se puede guardar tras la colisión: {exc!r}")
        assert status is ReceiptStatus.ACCEPTED


# ---------------------------------------------------------------------------
# ADV-0005-03 (ROJO): `budget().degraded` se vuelve True solo porque pasó el tiempo y una
# ventana con agregados venció sin transacción que la cierre, aunque no haya presupuesto
# (total_bytes=None) y ningún resumen haya fallado. §5.4: degraded es "espacio general
# agotado o un resumen que no cupo". Falso DEGRADED para el reducer del Sprint 3.
# ---------------------------------------------------------------------------


def test_adv_0005_03_degraded_without_budget_and_without_failed_summary(tmp_path: Path) -> None:
    clock: VirtualClock[None] = VirtualClock(T0)
    with _open(tmp_path / "j.db", RetentionPolicy(flood_individual_limit=1), clock) as store:
        assert store.receive(ev(0)).status is ReceiptStatus.ACCEPTED
        assert store.receive(ev(1)).status is ReceiptStatus.AGGREGATED
        clock.advance(timedelta(seconds=600))
        assert store.budget().degraded is False


# ---------------------------------------------------------------------------
# ADV-0005-04 (ROJO en 870ff9b; ajustado en la ronda 2): una fuente externa
# (`tamper.detected` admite `sensor_board`, `camera` y `simulation`) manda un evento 1.1
# con su propio `payload.aggregate` (count enorme). No puede entrar al journal como si
# fuera un resumen del edge. Ronda 2: el `aggregate` de tamper exige ahora `sensor_ids` y
# `other_sensor_events` (§5.5), así que el evento forjado los trae para seguir siendo
# válido según el contrato; si no, el test medía la validación y no el store.
# ---------------------------------------------------------------------------


def test_adv_0005_04_source_cannot_inject_a_forged_aggregate(tmp_path: Path) -> None:
    forged = dict(PAYLOADS["tamper.detected"])
    forged["aggregate"] = {
        "count": 1_000_000_000,
        "first_occurred_at": "2026-01-01T00:00:00Z",
        "last_occurred_at": "2026-01-01T00:00:00Z",
        "window_started_at": "2026-01-01T00:00:00Z",
        "window_s": 600,
        "sensor_ids": ["enclosure-1"],
        "other_sensor_events": 0,
    }
    event = ev(0, "tamper.detected", payload=forged, schema_version="1.1")
    assert event.source != "edge"
    with _open(tmp_path / "j.db", None, VirtualClock(T0)) as store:
        status = store.receive(event).status
        _drain(store)
        summaries = [e for e in store.replay() if "aggregate" in e.payload]
        assert status is not ReceiptStatus.ACCEPTED or not summaries, (
            "un aggregate de la fuente entra al journal como si fuera un resumen del edge"
        )


# ---------------------------------------------------------------------------
# ADV-0005-05 (ROJO, enfoque B): `JournalChecks` no detecta ACK `AGGREGATED` que no estén
# en ningún resumen del journal. Un recorrido real que termina con la ventana abierta da
# 25 ACK (20 ACCEPTED + 5 AGGREGATED), el journal tiene 20 `identity.failed` y ningún
# resumen, y aun así `journal_checks.ok` es True. La resta `acked - aggregated` del runner
# no hace nada (los conjuntos son disjuntos por construcción): ningún check cuenta los
# agregados contra `payload.aggregate.count`.
# ---------------------------------------------------------------------------


def test_adv_0005_05_runner_checks_ignore_aggregated_acks_without_summary(
    tmp_path: Path,
) -> None:
    from guardian_contracts import validate_scenario
    from guardian_edge.runner import run_scenario

    root = Path(__file__).resolve().parents[2]
    data = json.loads((root / "scenarios" / "S06_dual_signal_loss_not_theft.json").read_text())
    data["id"] = "S95"
    data["name"] = "adv_flood_window_left_open"
    data["invariants"] = ["INV-01", "INV-04"]
    data["events"] = [
        {
            "at_seconds": i,
            "event_type": "identity.failed",
            "payload": {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1},
        }
        for i in range(25)
    ]
    report = run_scenario(validate_scenario(data), replays=1, data_dir=tmp_path)
    failed = [e for e in report.journal if e.event_type == "identity.failed"]
    summarized = sum(
        int(json.loads(serialize_event(e))["payload"]["aggregate"]["count"])
        for e in failed
        if "aggregate" in e.payload
    )
    individual = sum("aggregate" not in e.payload for e in failed)
    assert individual == 20
    # 5 ACK AGGREGATED que no están en el journal: o aparecen en un resumen, o el check falla.
    assert summarized == 5 or not report.journal_checks.ok, (
        "5 ACK AGGREGATED sin resumen en el journal y journal_checks.ok es True"
    )


# ---------------------------------------------------------------------------
# ADV-0005-06 (reemplazado en la ronda 4 por la decisión de ian del 2026-11-13: "El reducer
# lee las ventanas abiertas"). Con el espacio general lleno, un `tamper.detected` va a
# AGGREGATED sin usar reservas. Lo que la decisión exige y este test verifica:
# 1. De inmediato, en la misma transacción, el tamper es evidencia en `open_flood_windows()`:
#    su ventana tiene `aggregated == 1` y su sensor en `sensor_ids`.
# 2. Nada sale de las sub-reservas aunque haya lugar en ellas (`critical` y `protected`
#    siguen en 0) y el tamper no entra uno a uno al journal.
# 3. Al vencer la ventana sin espacio para el resumen, la ventana sigue abierta, contando,
#    con el sensor visible, y `budget().degraded` es True.
# 4. Cuando hay espacio (aquí, al reabrir con más presupuesto), llega al journal UN resumen
#    con `count == 1`, el sensor en `sensor_ids` y cobrado en el bucket `flood`.
# ---------------------------------------------------------------------------


def test_adv_0005_06_aggregated_tamper_is_evidence_from_the_open_window(tmp_path: Path) -> None:
    clock: VirtualClock[None] = VirtualClock(T0)
    fill = ev(0, "door.opened")
    sensor = "enclosure-cargo"
    tamper = ev(1, "tamper.detected", payload={"sensor_id": sensor, "kind": "enclosure_open"})
    reserve = 4096  # holgada: el tamper cabría en ella, pero no la puede usar
    tight = RetentionPolicy(
        total_bytes=size(fill) + reserve, p0_reserve_bytes=reserve, critical_reserve_bytes=0
    )
    db = tmp_path / "j.db"
    with _open(db, tight, clock) as store:
        assert store.receive(fill).status is ReceiptStatus.ACCEPTED  # general lleno
        assert store.receive(tamper).status is ReceiptStatus.AGGREGATED
        # 1. Evidencia inmediata en la ventana abierta.
        (window,) = store.open_flood_windows()
        assert (window.event_type, window.reason) == ("tamper.detected", "enclosure_open")
        assert window.aggregated == 1
        assert window.stored == 0
        assert window.started_at == T0
        assert sensor in window.sensor_ids
        # 2. Sin reservas y sin entrada uno a uno.
        state = store.budget()
        assert state.by_class[RetentionClass.CRITICAL.value] == 0
        assert state.by_class[RetentionClass.PROTECTED.value] == 0
        assert state.aggregated == 1
        _drain(store)
        assert tamper.event_id not in {e.event_id for e in store.replay()}
        # 3. Vence sin espacio para el resumen: sigue abierta, contando y degradada.
        clock.advance(timedelta(seconds=600))
        store.process_inbox()
        (window,) = store.open_flood_windows()
        assert window.aggregated == 1
        assert sensor in window.sensor_ids
        assert store.budget().degraded is True
        assert [e for e in store.replay() if "aggregate" in e.payload] == []
    roomy = RetentionPolicy(
        total_bytes=size(fill) + 4096 + reserve,
        p0_reserve_bytes=reserve,
        critical_reserve_bytes=0,
    )
    with _open(db, roomy, clock) as store:
        # 4. Con espacio, el arranque cierra la ventana y deja un resumen.
        assert store.open_flood_windows() == []
        _drain(store)
        summaries = [e for e in store.replay() if "aggregate" in e.payload]
        assert len(summaries) == 1
        summary = json.loads(serialize_event(summaries[0]))
        assert summary["event_type"] == "tamper.detected"
        assert summary["schema_version"] == "1.1"
        agg = summary["payload"]["aggregate"]
        assert agg["count"] == 1
        assert agg["sensor_ids"] == [sensor]
        assert agg["other_sensor_events"] == 0
        assert agg["first_occurred_at"] == agg["last_occurred_at"] == tamper.occurred_at
        state = store.budget()
        assert state.by_class[RetentionClass.CRITICAL.value] == 0
        assert state.by_class[RetentionClass.PROTECTED.value] == 0
        assert state.by_class[RetentionClass.FLOOD.value] == len(serialize_event(summaries[0]))


def test_adv_0005_02b_collision_after_journal_blocks_process_inbox(
    tmp_path: Path,
) -> None:
    """Variante: el evento colisionante ya está en el journal. El resumen entra al inbox,
    pero `process_inbox` choca con la UNIQUE del journal en cada llamada (el inbox queda
    trabado detrás) y una reapertura tampoco deja seguir."""
    clock: VirtualClock[None] = VirtualClock(T0)
    policy = RetentionPolicy(flood_individual_limit=1)
    first_aggregated_id = _uuid(0xB2)
    colliding = str(uuid5(_retention._SUMMARY_NAMESPACE, first_aggregated_id))
    db = tmp_path / "j.db"
    with _open(db, policy, clock) as store:
        store.receive(ev(0, "door.opened", eid=colliding))
        store.receive(ev(1))
        _drain(store)
        assert store.receive(ev(2, eid=first_aggregated_id)).status is ReceiptStatus.AGGREGATED
        clock.advance(timedelta(seconds=600))
        panic = ev(3, "panic.pressed")
        try:
            store.receive(panic)
            _drain(store)
        except Exception as exc:  # noqa: BLE001 - el hallazgo es justamente que lanza
            pytest.fail(f"el inbox queda trabado tras la colisión: {exc!r}")
        assert panic.event_id in {e.event_id for e in store.replay()}


def test_adv_0005_02c_collision_makes_open_fail(tmp_path: Path) -> None:
    """Variante: el proceso se reinicia con la ventana abierta. `open()` cierra todas las
    ventanas, el resumen choca con la UNIQUE del inbox y el store no abre: el edge no puede
    guardar nada (tampoco un pánico) hasta que alguien toque la base a mano."""
    clock: VirtualClock[None] = VirtualClock(T0)
    policy = RetentionPolicy(flood_individual_limit=1)
    first_aggregated_id = _uuid(0xC2)
    colliding = str(uuid5(_retention._SUMMARY_NAMESPACE, first_aggregated_id))
    db = tmp_path / "j.db"
    with _open(db, policy, clock) as store:
        store.receive(ev(0, "door.opened", eid=colliding))
        store.receive(ev(1))
        assert store.receive(ev(2, eid=first_aggregated_id)).status is ReceiptStatus.AGGREGATED
    try:
        reopened = _open(db, policy, clock)
    except Exception as exc:  # noqa: BLE001 - el hallazgo es justamente que lanza
        pytest.fail(f"el store no abre tras la colisión: {exc!r}")
    with reopened:
        assert reopened.receive(ev(3, "panic.pressed")).status is ReceiptStatus.ACCEPTED


# ---------------------------------------------------------------------------
# ADV-0005-07 (ROJO en 870ff9b; ajustado en la ronda 2): `aggregated_ranges` tenía una
# fila por tramo de secuencias agregadas, sin tope ni cobro. Ronda 2 (§5.5): cada rango más
# allá del primero cobra 64 B del espacio general (sin espacio, el agregado es REFUSED) y
# hay un tope de 256 por dispositivo. El test original exigía AGGREGATED en cada vuelta;
# ahora acepta AGGREGATED o REFUSED y verifica lo que el hallazgo pide: que las filas
# queden acotadas y que las que existen estén cobradas en el presupuesto.
# ---------------------------------------------------------------------------


def _ranges(db: Path) -> int:
    import sqlite3

    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        return int(conn.execute("SELECT count(*) FROM aggregated_ranges").fetchone()[0])


def test_adv_0005_07_aggregated_ranges_grow_with_the_attacker(tmp_path: Path) -> None:
    clock: VirtualClock[None] = VirtualClock(T0)
    fill = ev(0, "door.opened", eid=_uuid(0x7000))
    headroom = 1_000  # el general deja lugar para pocos rangos de 64 B
    policy = RetentionPolicy(
        total_bytes=size(fill) + headroom + 4096,
        p0_reserve_bytes=4096,
        flood_individual_limit=1,
    )
    db = tmp_path / "j.db"
    pairs = 300
    with _open(db, policy, clock) as store:
        assert store.receive(fill).status is ReceiptStatus.ACCEPTED
        used_before = store.budget().used_bytes
        seq = 1
        for i in range(pairs):  # todo dentro de una sola ventana de 600 s
            door = ev(seq, "door.opened", eid=_uuid(0x8000 + i))
            assert store.receive(door).status in {ReceiptStatus.ACCEPTED, ReceiptStatus.REFUSED}
            failed = ev(seq + 1, eid=_uuid(0x9000 + i))
            assert store.receive(failed).status in {
                ReceiptStatus.ACCEPTED,
                ReceiptStatus.AGGREGATED,
                ReceiptStatus.REFUSED,
            }
            seq += 2
        state = store.budget()
        assert state.used_bytes <= (policy.total_bytes or 0)
        grown = state.used_bytes - used_before
    rows = _ranges(db)
    # Acotado por el espacio que el presupuesto cobra (64 B por rango más allá del primero),
    # no por los intentos del atacante.
    assert rows <= 1 + headroom // 64, f"{rows} filas tras {pairs} intentos"
    assert grown >= 64 * (rows - 1), "hay rangos que no se cobraron del presupuesto"


# ---------------------------------------------------------------------------
# ADV-0005-08 (ROJO, fuera de zona, relacionado): `IngestPipeline.persisted` ("Eventos con
# commit y ACK entregado") suma `len(receipts)` sin mirar el estado, así que un REFUSED
# (no confirmado, la fuente lo conserva) cuenta como persistido.
# ---------------------------------------------------------------------------


def test_adv_0005_08_ingest_counts_refused_as_persisted(tmp_path: Path) -> None:
    import threading

    from guardian_adapters.sqlite_store import Receipt
    from guardian_edge.ingest import IngestPipeline

    fill = ev(0, "door.opened")
    policy = RetentionPolicy(total_bytes=size(fill) + 10, p0_reserve_bytes=10)
    with _open(tmp_path / "j.db", policy, VirtualClock(T0)) as store:
        assert store.receive(fill).status is ReceiptStatus.ACCEPTED
        pipeline = IngestPipeline(store, capacity=4, batch_size=1)
        got: list[Receipt] = []
        done = threading.Event()

        def ack(r: Receipt) -> None:
            got.append(r)
            done.set()

        pipeline.start()
        try:
            assert pipeline.offer(ev(1, "door.opened"), ack)
            assert done.wait(5)
        finally:
            pipeline.stop()
        assert got[0].status is ReceiptStatus.REFUSED
        assert pipeline.persisted == 0, "un REFUSED cuenta como persistido con ACK"


# ---------------------------------------------------------------------------
# ADV-0005-09 (ROJO en 870ff9b; ajustado en la ronda 2): la lápida conservaba la fila y
# los bytes del latido en las páginas: compactar no liberaba disco y la base crecía fuera
# del presupuesto. Ronda 2 (§5.5): la fila se borra y quedan tramos en `journal_gaps`. La
# cota original (`3 * total`, con total de 20 000 B) quedaba por debajo del piso fijo del
# esquema (unas 47 páginas de 4 KiB). El hallazgo es el crecimiento, así que el test mide
# cuánto crece la base entre 1000 y 3000 latidos compactados: con el presupuesto lleno y
# compactación automática, ese crecimiento tiene que quedar dentro de `3 * total`.
# ---------------------------------------------------------------------------


def _heartbeat(seq: int, at: datetime) -> GuardianEvent:
    payload = {
        "uptime_s": seq,
        "security_state": "NORMAL",
        "connectivity_state": "OFFLINE",
        "power_state": "MAIN",
        "health_state": "HEALTHY",
        "config_version": 1,
        "outbox_backlog": 0,
    }
    return ev(seq, "device.heartbeat", eid=_uuid(0x100000 + seq), payload=payload, occurred_at=at)


def _in_use(db: Path) -> int:
    import sqlite3

    with sqlite3.connect(db) as conn:
        pages = conn.execute("PRAGMA page_count").fetchone()[0]
        pages -= conn.execute("PRAGMA freelist_count").fetchone()[0]  # solo páginas en uso
        return int(pages * conn.execute("PRAGMA page_size").fetchone()[0])


def _beat_range(store: SqliteEventStore, start: int, stop: int) -> None:
    for i in range(start, stop, 10):
        batch = [_heartbeat(s, T0 + timedelta(minutes=s)) for s in range(i, i + 10)]
        assert all(r.status is ReceiptStatus.ACCEPTED for r in store.receive_many(batch))
        store.process_inbox()


def test_adv_0005_09_tombstones_grow_the_disk_outside_the_budget(tmp_path: Path) -> None:
    total = 20_000
    policy = RetentionPolicy(total_bytes=total)
    db = tmp_path / "j.db"
    with _open(db, policy, VirtualClock(T0)) as store:
        _beat_range(store, 0, 1_000)
    before = _in_use(db)
    with _open(db, policy, VirtualClock(T0)) as store:
        _beat_range(store, 1_000, 3_000)  # unas 33 h más a un latido por minuto
        assert store.budget().used_bytes <= total
    grown = _in_use(db) - before
    # Regla de perf/REFERENCIA.md: el presupuesto es como mucho un tercio del espacio.
    assert grown <= 3 * total, f"la base creció {grown} B con un presupuesto de {total} B"


# ---------------------------------------------------------------------------
# ADV-0005-10 (ROJO en 870ff9b; ajustado en la ronda 2): la clave de la ventana es
# `(tipo, kind)`; un `enclosure_open` real en OTRO sensor, dentro de una inundación del
# primero, quedaba agregado y su `sensor_id` se perdía. Ronda 2 (§5.5): el primer tamper
# de un sensor nuevo entra ACCEPTED y el resumen lleva `sensor_ids`. El test original
# exigía AGGREGATED para ese evento; ahora acepta ACCEPTED o AGGREGATED y verifica lo que
# el hallazgo pide: que el sensor real aparezca en el journal, uno a uno o en el resumen.
# ---------------------------------------------------------------------------


def _sensors_in(store: SqliteEventStore) -> set[str]:
    sensors: set[str] = set()
    for e in store.replay():
        if e.event_type != "tamper.detected":
            continue
        data = json.loads(serialize_event(e))["payload"]
        sensors.add(str(data["sensor_id"]))
        sensors.update(str(s) for s in data.get("aggregate", {}).get("sensor_ids", []))
    return sensors


def test_adv_0005_10_aggregation_loses_the_sensor_of_a_real_tamper(tmp_path: Path) -> None:
    clock: VirtualClock[None] = VirtualClock(T0)

    def tamper(seq: int, sensor: str) -> GuardianEvent:
        return ev(seq, "tamper.detected", payload={"sensor_id": sensor, "kind": "enclosure_open"})

    either = {ReceiptStatus.ACCEPTED, ReceiptStatus.AGGREGATED}
    with _open(tmp_path / "j.db", RetentionPolicy(flood_individual_limit=1), clock) as store:
        assert store.receive(tamper(0, "enclosure-1")).status is ReceiptStatus.ACCEPTED
        assert store.receive(tamper(1, "enclosure-1")).status is ReceiptStatus.AGGREGATED
        # Tamper real en otro gabinete, dentro de la misma ventana.
        assert store.receive(tamper(2, "enclosure-cam")).status in either
        clock.advance(timedelta(seconds=600))
        store.process_inbox()
        _drain(store)
        sensors = _sensors_in(store)
    assert "enclosure-cam" in sensors, f"el sensor del tamper real se perdió: {sensors}"


# ---------------------------------------------------------------------------
# ADV-0005-13 (ROJO contra la ronda 2): el CONFLICT de un `payload.aggregate` forjado se
# cuenta en `anomaly_overflow` con clave `(forged_summary, device_id)`, y el `device_id`
# lo elige quien envía. Cada `device_id` inventado agrega una fila que no se cobra del
# presupuesto: la tabla crece con el atacante. Para `event_id_reused` el store ya usa el
# alcance "*" por este mismo motivo (verificador del PR #3, N3).
# ---------------------------------------------------------------------------


def test_adv_0005_13_forged_summaries_grow_anomaly_overflow_per_device(tmp_path: Path) -> None:
    import sqlite3

    forged = dict(PAYLOADS["identity.failed"])
    forged["aggregate"] = {
        "count": 1,
        "first_occurred_at": "2026-01-01T00:00:00Z",
        "last_occurred_at": "2026-01-01T00:00:00Z",
        "window_started_at": "2026-01-01T00:00:00Z",
        "window_s": 600,
    }
    db = tmp_path / "j.db"
    attempts = 200
    with _open(db, None, VirtualClock(T0)) as store:
        for i in range(attempts):
            data = json.loads(
                serialize_event(ev(0, eid=_uuid(0xD000 + i), payload=forged, schema_version="1.1"))
            )
            data["device_id"] = f"forged-{i:04d}"
            assert store.receive(validate_event(data)).status is ReceiptStatus.CONFLICT
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT count(*) FROM anomaly_overflow WHERE kind = 'forged_summary'"
        ).fetchone()[0]
    assert rows <= 1, f"{rows} filas de anomaly_overflow, una por device_id inventado"


# ---------------------------------------------------------------------------
# ADV-0005-14 (ROJO contra la ronda 2): al pasar de 256 rangos agregados por dispositivo,
# `_mark_range` funde los dos más viejos y "las secuencias del hueco pasan a agregado
# viejo". El hueco puede tener secuencias que todavía no llegaron (entrega fuera de orden,
# S11) o que fueron REFUSED y la fuente va a reintentar (§5.4: "la fuente lo conserva y lo
# reintenta"). Un `panic.pressed` que llega tarde con una de esas secuencias recibe CONFLICT
# y nunca entra al journal.
# Ronda 3: al llegar al tope ya no se funde nada y el agregado que abriría otro rango es
# REFUSED. El bucle exigía AGGREGATED en las 260 vueltas; ahora acepta AGGREGATED o
# REFUSED. La aserción del hallazgo (el pánico tardío entra ACCEPTED y llega al journal)
# no cambia.
# ---------------------------------------------------------------------------


def test_adv_0005_14_range_cap_fold_swallows_a_late_panic(tmp_path: Path) -> None:
    clock: VirtualClock[None] = VirtualClock(T0)
    policy = RetentionPolicy(flood_individual_limit=1)
    late_panic = ev(2, "panic.pressed", eid=_uuid(0xE002))  # llega fuera de orden
    with _open(tmp_path / "j.db", policy, clock) as store:
        assert store.receive(ev(0, eid=_uuid(0xE000))).status is ReceiptStatus.ACCEPTED
        seq = 1
        for i in range(260):  # 260 rangos separados: agregado, hueco, agregado, ...
            failed = ev(seq, eid=_uuid(0xF0000 + i))
            assert store.receive(failed).status in {
                ReceiptStatus.AGGREGATED,
                ReceiptStatus.REFUSED,
            }
            if seq != 1:  # la secuencia 2 (el pánico) todavía no llegó
                door = ev(seq + 1, "door.opened", eid=_uuid(0xF1000 + i))
                assert store.receive(door).status is ReceiptStatus.ACCEPTED
            seq += 2
        status = store.receive(late_panic).status
        _drain(store)
        journal_ids = {e.event_id for e in store.replay()}
    assert status is ReceiptStatus.ACCEPTED, f"el pánico tardío recibió {status}"
    assert late_panic.event_id in journal_ids


# ---------------------------------------------------------------------------
# ADV-0005-15 (ROJO contra la ronda 3): `aggregated_ranges` nunca se poda, y con el tope de
# 256 rangos lleno todo agregado que abriría otro rango es REFUSED. Un atacante que una vez
# llena el tope (16 KiB del general, intercalando agregados con otros eventos) deja al
# dispositivo, para siempre y en cualquier ventana futura, sin agregación: cada
# `tamper.detected` más allá de N es REFUSED, no entra a ningún resumen y no se reintenta
# con éxito nunca (el tope no baja). Ni siquiera una inundación de secuencias seguidas
# pasa: la primera abre un rango y es REFUSED, y la siguiente tampoco toca ninguno.
# `budget().degraded` sigue False: nada avisa. ADR-0012: los agregados "no se guardan uno
# a uno: cada desborde incrementa ... un contador persistido de la ventana".
# ---------------------------------------------------------------------------


def test_adv_0005_15_full_range_cap_disables_aggregation_forever(tmp_path: Path) -> None:
    clock: VirtualClock[None] = VirtualClock(T0)
    policy = RetentionPolicy(flood_individual_limit=1)
    with _open(tmp_path / "j.db", policy, clock) as store:
        assert store.receive(ev(0, eid=_uuid(0xA0000))).status is ReceiptStatus.ACCEPTED
        seq = 1
        for i in range(260):  # agregado, otro evento, agregado, ...: un rango por vuelta
            store.receive(ev(seq, eid=_uuid(0xA1000 + i)))
            door = ev(seq + 1, "door.opened", eid=_uuid(0xA2000 + i))
            assert store.receive(door).status is ReceiptStatus.ACCEPTED
            seq += 2
        # Un día después, una inundación de tamper real con secuencias seguidas.
        clock.advance(timedelta(days=1))
        store.process_inbox()
        statuses = [
            store.receive(ev(seq + j, "tamper.detected", eid=_uuid(0xA3000 + j))).status
            for j in range(5)
        ]
        degraded = store.budget().degraded
    assert statuses[0] is ReceiptStatus.ACCEPTED  # el primero de la ventana, uno a uno
    assert ReceiptStatus.AGGREGATED in statuses[1:] or degraded, (
        f"tras llenar el tope, la inundación da {statuses} y degraded={degraded}"
    )
