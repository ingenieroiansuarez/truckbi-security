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
# ADV-0005-04 (ROJO): una fuente externa (`tamper.detected` admite `sensor_board`, `camera`
# y `simulation`) puede mandar un evento 1.1 con su propio `payload.aggregate` (count
# enorme). Se guarda ACCEPTED y en el journal es indistinguible de un resumen del edge: el
# "resumen sin pérdida" de ADR-0012 se puede falsificar desde la entrada. El schema dice
# "Lo emite el edge"; el store no lo hace cumplir.
# ---------------------------------------------------------------------------


def test_adv_0005_04_source_cannot_inject_a_forged_aggregate(tmp_path: Path) -> None:
    forged = dict(PAYLOADS["tamper.detected"])
    forged["aggregate"] = {
        "count": 1_000_000_000,
        "first_occurred_at": "2026-01-01T00:00:00Z",
        "last_occurred_at": "2026-01-01T00:00:00Z",
        "window_started_at": "2026-01-01T00:00:00Z",
        "window_s": 600,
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
# ADV-0005-06 (ROJO): con el espacio general agotado, un `tamper.detected` va directo a
# AGGREGATED y no aparece en el journal hasta que cierre la ventana (hasta 86 400 s, y
# nunca si el resumen no cabe). ADR-0012: "Un tamper.detected agregado sigue contando como
# evidencia para el reducer igual que uno individual". El primer tamper de una ventana no
# es inundación: debería quedar visible en el journal.
# ---------------------------------------------------------------------------


def test_adv_0005_06_first_tamper_with_general_full_is_invisible(tmp_path: Path) -> None:
    clock: VirtualClock[None] = VirtualClock(T0)
    fill = ev(0, "door.opened")
    tamper = ev(1, "tamper.detected")
    policy = RetentionPolicy(
        total_bytes=size(fill) + 4 * size(tamper),
        p0_reserve_bytes=4 * size(tamper),
        critical_reserve_bytes=0,
    )
    with _open(tmp_path / "j.db", policy, clock) as store:
        assert store.receive(fill).status is ReceiptStatus.ACCEPTED
        store.receive(tamper)
        _drain(store)
        journal_types = [e.event_type for e in store.replay()]
        assert "tamper.detected" in journal_types, (
            "el único tamper de la ventana no es visible como evidencia"
        )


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
# ADV-0005-07 (ROJO): `aggregated_ranges` tiene una fila por tramo contiguo de secuencias
# agregadas y nunca se poda ni se cobra del presupuesto. Si entre dos agregados hay una
# secuencia que no se agrega (aquí un P1 REFUSED con el general lleno), cada agregado abre
# una fila nueva: el disco crece con lo que haga el atacante, no con el tiempo, y
# `budget().used_bytes` no lo ve. ADR-0012: "el volumen máximo queda acotado por el tiempo
# (motivos por ventanas) y no por el atacante".
# ---------------------------------------------------------------------------


def test_adv_0005_07_aggregated_ranges_grow_with_the_attacker(tmp_path: Path) -> None:
    import sqlite3

    clock: VirtualClock[None] = VirtualClock(T0)
    fill = ev(0, "door.opened", eid=_uuid(0x7000))
    policy = RetentionPolicy(
        total_bytes=size(fill) + 4096, p0_reserve_bytes=4096, flood_individual_limit=1
    )
    db = tmp_path / "j.db"
    pairs = 300
    with _open(db, policy, clock) as store:
        assert store.receive(fill).status is ReceiptStatus.ACCEPTED
        used_before = store.budget().used_bytes
        seq = 1
        for i in range(pairs):  # todo dentro de una sola ventana de 600 s
            door = ev(seq, "door.opened", eid=_uuid(0x8000 + i))
            assert store.receive(door).status is ReceiptStatus.REFUSED
            failed = ev(seq + 1, eid=_uuid(0x9000 + i))
            assert store.receive(failed).status is ReceiptStatus.AGGREGATED
            seq += 2
        assert store.budget().used_bytes == used_before
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        rows = conn.execute("SELECT count(*) FROM aggregated_ranges").fetchone()[0]
    # Una ventana, un motivo: lo que se guarda no debería crecer con cada intento.
    assert rows <= 1, f"{rows} filas fuera del presupuesto tras {pairs} intentos"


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
# ADV-0005-09 (ROJO): una lápida conserva su fila del journal (event_id, huella, eslabón,
# índices) y `UPDATE ... SET raw = X''` no devuelve páginas (sin VACUUM el espacio queda
# fragmentado y las filas nuevas van al final por AUTOINCREMENT). Nada de eso se cobra del
# presupuesto lógico: con latidos que se compactan solos al llenarse el presupuesto, la
# base crece sin tope mientras `budget()` dice que hay espacio. perf/REFERENCIA.md: "La
# base ocupa unas 2 veces los bytes lógicos" y "`total_bytes` tiene que ser como mucho un
# tercio del espacio": con lápidas esa regla no acota el disco.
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


def test_adv_0005_09_tombstones_grow_the_disk_outside_the_budget(tmp_path: Path) -> None:
    import sqlite3

    total = 20_000
    policy = RetentionPolicy(total_bytes=total)
    db = tmp_path / "j.db"
    beats = 2_000  # unas 33 h a un latido por minuto
    with _open(db, policy, VirtualClock(T0)) as store:
        for i in range(0, beats, 10):
            batch = [_heartbeat(s, T0 + timedelta(minutes=s)) for s in range(i, i + 10)]
            assert all(r.status is ReceiptStatus.ACCEPTED for r in store.receive_many(batch))
            store.process_inbox()
        assert store.budget().used_bytes <= total
    with sqlite3.connect(db) as conn:
        pages = conn.execute("PRAGMA page_count").fetchone()[0]
        pages -= conn.execute("PRAGMA freelist_count").fetchone()[0]  # solo páginas en uso
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
    on_disk = pages * page_size
    # Regla de perf/REFERENCIA.md: el presupuesto es como mucho un tercio del espacio.
    assert on_disk <= 3 * total, f"base de {on_disk} B con un presupuesto de {total} B"


# ---------------------------------------------------------------------------
# ADV-0005-10 (ROJO): la clave de la ventana es `(tipo, kind)`; `sensor_id` (y `source`)
# no entran. Un atacante inunda `enclosure_open` en un sensor barato y un `enclosure_open`
# real en OTRO sensor queda agregado: el resumen dice `sensor_id` del primero y el sensor
# real no aparece en ningún lado. ADR-0012 promete "agregación sin pérdida" y "un
# tamper.detected agregado sigue contando como evidencia ... igual que uno individual".
# ---------------------------------------------------------------------------


def test_adv_0005_10_aggregation_loses_the_sensor_of_a_real_tamper(tmp_path: Path) -> None:
    clock: VirtualClock[None] = VirtualClock(T0)

    def tamper(seq: int, sensor: str) -> GuardianEvent:
        return ev(seq, "tamper.detected", payload={"sensor_id": sensor, "kind": "enclosure_open"})

    with _open(tmp_path / "j.db", RetentionPolicy(flood_individual_limit=1), clock) as store:
        assert store.receive(tamper(0, "enclosure-1")).status is ReceiptStatus.ACCEPTED
        assert store.receive(tamper(1, "enclosure-1")).status is ReceiptStatus.AGGREGATED
        # Tamper real en otro gabinete, dentro de la misma ventana.
        assert store.receive(tamper(2, "enclosure-cam")).status is ReceiptStatus.AGGREGATED
        clock.advance(timedelta(seconds=600))
        store.process_inbox()
        _drain(store)
        sensors = {
            str(e.payload["sensor_id"]) for e in store.replay() if e.event_type == "tamper.detected"
        }
    assert "enclosure-cam" in sensors, f"el sensor del tamper real se perdió: {sensors}"
