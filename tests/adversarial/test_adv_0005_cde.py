"""Reproducciones adversariales del PR #5 (rama feat/sprint-02-retention-budget; enfoques C, D y E).

Rama adv/0005-cde. No modifica código de producción. Datos 100 % sintéticos.

Cada test ``test_adv0005_NN_*`` FALLA contra el código del PR y debe pasar cuando se
corrija el hallazgo ADV-0005-NN.
"""

from __future__ import annotations

import contextlib
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import pytest

from _support.events import BOOT, make_event
from guardian_adapters import _retention
from guardian_adapters.sqlite_store import (
    AGGREGATED_RECEIPTS,
    JournalCorrupted,
    ReceiptStatus,
    SqliteEventStore,
    StoreError,
)
from guardian_contracts import GuardianEvent
from guardian_domain.retention import RetentionPolicy

S = ReceiptStatus
T0 = datetime(2026, 1, 1, tzinfo=UTC)
# Copiado del código: es público en el repo, así que cualquiera puede calcular el id.
SUMMARY_NAMESPACE = UUID("6b0e7a52-1f8e-4c1a-9d3b-2a7c5e4f1b90")
REASONS = ("unknown_credential", "challenge_failed", "replay_detected", "locked_out", "bad_pin")


class Clock:
    def __init__(self, at: datetime = T0) -> None:
        self.at = at

    def now(self) -> datetime:
        return self.at

    def advance(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.sqlite3"


@pytest.fixture(autouse=True)
def _close_leaked_stores(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Cierra al final del test todo store que un test rojo dejó abierto al fallar."""
    opened: list[SqliteEventStore] = []
    real_open = SqliteEventStore.open

    def tracking_open(*args: Any, **kwargs: Any) -> Any:
        store = real_open(*args, **kwargs)
        opened.append(store)
        return store

    monkeypatch.setattr(SqliteEventStore, "open", staticmethod(tracking_open))
    yield
    for store in opened:
        with contextlib.suppress(Exception):
            store.close()


def _boot(n: int) -> UUID:
    return UUID(int=0xB000 + n, version=4)


def failed(seq: int, reason: str = "bad_pin", *, eid: int | None = None, **kw: Any) -> Any:
    payload = {"method": "nfc_pin", "reason": reason, "attempt_count": 1}
    return make_event(
        seq, eid=eid, event_type="identity.failed", payload=payload, source="edge", **kw
    )


def tamper(seq: int, *, eid: int | None = None) -> Any:
    payload = {"sensor_id": "sim-tamper-1", "kind": "enclosure_open"}
    return make_event(seq, eid=eid, event_type="tamper.detected", payload=payload)


def panic(seq: int, *, eid: int | None = None) -> Any:
    payload = {"input_id": "panic-1", "mode": "silent"}
    return make_event(seq, eid=eid, event_type="panic.pressed", payload=payload)


def config(seq: int, *, eid: int | None = None) -> Any:
    payload = {"config_version": 2, "sha256": "f" * 64, "signed_by": "key-sim-1"}
    return make_event(seq, eid=eid, event_type="config.applied", payload=payload, source="edge")


def heartbeat(seq: int, *, eid: int | None = None) -> Any:
    payload = {
        "uptime_s": seq,
        "security_state": "NORMAL",
        "connectivity_state": "OFFLINE",
        "power_state": "MAIN",
        "health_state": "HEALTHY",
        "config_version": 1,
        "outbox_backlog": 0,
    }
    return make_event(seq, eid=eid, event_type="device.heartbeat", payload=payload, source="edge")


def door_with_id(seq: int, event_id: str) -> GuardianEvent:
    event = make_event(
        seq,
        event_type="door.opened",
        payload={"door": "driver", "sensor_id": "door-driver-1"},
    )
    return event.model_copy(update={"event_id": UUID(event_id)})


def _summary_id(first_aggregated: GuardianEvent) -> str:
    return str(uuid5(SUMMARY_NAMESPACE, str(first_aggregated.event_id)))


# ---------------------------------------------------------------- ADV-0005-50


def test_adv0005_50_colliding_summary_id_blocks_a_later_panic(db: Path) -> None:
    """Un evento con el ``event_id`` del resumen futuro (determinista y calculable) hace
    que el cierre de la ventana viole ``UNIQUE(event_id)`` del inbox. El cierre corre en
    cada ``receive``: el pánico posterior no se puede guardar."""
    clock = Clock()
    policy = RetentionPolicy(flood_individual_limit=1)
    store = SqliteEventStore.open(db, boot_id=BOOT, policy=policy, clock=clock)
    assert store.receive(tamper(0)).status is S.ACCEPTED
    first_aggregated = tamper(1)
    assert store.receive(first_aggregated).status is S.AGGREGATED
    # Fuente hostil: un evento cualquiera con el id que tendrá el resumen. Queda en el inbox.
    assert store.receive(door_with_id(2, _summary_id(first_aggregated))).status is S.ACCEPTED
    clock.advance(601)  # vence la ventana
    try:
        receipt = store.receive(panic(3))
    except StoreError as exc:  # hoy: IntegrityError traducido
        pytest.fail(f"el pánico no se pudo guardar: {exc!r}")
    assert receipt.status is S.ACCEPTED
    store.process_inbox()
    assert any(e.event_type == "panic.pressed" for e in store.replay())
    store.close()


def test_adv0005_50b_colliding_summary_id_makes_the_store_unopenable(db: Path) -> None:
    """La misma colisión tras un kill -9 (o un reinicio): ``open()`` cierra todas las
    ventanas en su propia transacción y falla siempre. El edge no vuelve a arrancar."""
    clock = Clock()
    policy = RetentionPolicy(flood_individual_limit=1)
    store = SqliteEventStore.open(db, boot_id=BOOT, policy=policy, clock=clock)
    store.receive(tamper(0))
    first_aggregated = tamper(1)
    assert store.receive(first_aggregated).status is S.AGGREGATED
    store.receive(door_with_id(2, _summary_id(first_aggregated)))
    store.close()
    try:
        reopened = SqliteEventStore.open(db, boot_id=_boot(1), policy=policy, clock=clock)
    except StoreError as exc:
        pytest.fail(f"el store no vuelve a abrir: {exc!r}")
    assert reopened.receive(panic(3)).status is S.ACCEPTED
    reopened.close()


def test_adv0005_50c_colliding_summary_id_in_journal_blocks_process_inbox(db: Path) -> None:
    """Variante con el evento hostil ya en el journal: el resumen entra al inbox, pero
    ``process_inbox`` choca con ``UNIQUE(event_id)`` del journal en cada llamada y nada
    de lo que llega después (un pánico incluido) pasa al journal."""
    clock = Clock()
    policy = RetentionPolicy(flood_individual_limit=1)
    store = SqliteEventStore.open(db, boot_id=BOOT, policy=policy, clock=clock)
    store.receive(tamper(0))
    first_aggregated = tamper(1)
    assert store.receive(first_aggregated).status is S.AGGREGATED
    store.receive(door_with_id(2, _summary_id(first_aggregated)))
    store.process_inbox()
    clock.advance(601)
    assert store.receive(panic(3)).status is S.ACCEPTED  # ACK al pánico
    try:
        store.process_inbox()
    except StoreError as exc:
        pytest.fail(f"el inbox quedó trabado con un pánico con ACK adentro: {exc!r}")
    assert any(e.event_type == "panic.pressed" for e in store.replay())
    store.close()


def test_adv0005_59_occupying_every_summary_id_suppresses_the_summary(db: Path) -> None:
    """Contra la corrección de 50 (rama de trabajo del autor, sin commit): la sal del id
    del resumen es el primer ``boot_id`` del store, que viaja en el sobre de los eventos
    (aquí, el ``boot_id`` de los mismos eventos de la fuente), y hay solo 32 intentos.
    Una fuente que ocupa los 32 ids impide para siempre que el resumen llegue al journal.
    El pánico sigue entrando (eso sí quedó corregido), pero el conteo de la inundación
    nunca se vuelve evidencia: solo queda ``degraded``.

    Con el código original del PR este test no aplica (el id no tenía sal) y pasa: es un
    hallazgo nuevo sobre la corrección."""
    clock = Clock()
    policy = RetentionPolicy(flood_individual_limit=1)
    store = SqliteEventStore.open(db, boot_id=BOOT, policy=policy, clock=clock)
    store.receive(tamper(0))
    first_aggregated = tamper(1)
    assert store.receive(first_aggregated).status is S.AGGREGATED
    salt = str(first_aggregated.boot_id)  # visible en el sobre de cualquier evento
    for attempt in range(32):
        name = f"{salt}:{first_aggregated.event_id}:{attempt}"
        hostile = door_with_id(2 + attempt, str(uuid5(SUMMARY_NAMESPACE, name)))
        assert store.receive(hostile).status is S.ACCEPTED
    clock.advance(601)
    assert store.receive(panic(40)).status is S.ACCEPTED
    store.process_inbox()
    store.close()
    clock.advance(3_600)
    with SqliteEventStore.open(db, boot_id=_boot(1), policy=policy, clock=clock) as reopened:
        reopened.process_inbox()
        journal = list(reopened.replay())
    assert any(e.event_type == "panic.pressed" for e in journal)
    assert any("aggregate" in e.payload for e in journal), "el resumen nunca llegó al journal"


# ---------------------------------------------------------------- ADV-0005-51


def _door(seq: int) -> Any:
    payload = {"door": "cargo", "sensor_id": "door-cargo-1"}
    return make_event(seq, event_type="door.opened", payload=payload)


def _hide_panic_as_tombstone(conn: sqlite3.Connection) -> None:
    # Diseño de lápidas (commits c88b6e0 y 8c70c1c): dos sentencias, sin hashes.
    conn.execute(
        "UPDATE journal SET compacted = 1, raw = X'', event_type = 'device.heartbeat', "
        "priority = 'P2' WHERE event_type = 'panic.pressed'"
    )
    conn.execute("UPDATE heartbeat_summaries SET count = count + 1")


def _hide_panic_as_gap(conn: sqlite3.Connection) -> None:
    # Diseño de tramos (journal_gaps, ADV-0005-09): se copia el eslabón guardado de la fila
    # del pánico, sin calcular ningún hash, y se declara un tramo de un "latido" en su
    # posición. Las filas siguientes encadenan desde ese eslabón y las cuentas cierran.
    position, chain = conn.execute(
        "SELECT position, chain FROM journal WHERE event_type = 'panic.pressed'"
    ).fetchone()
    conn.execute("DELETE FROM journal WHERE position = ?", (position,))
    conn.execute(
        "INSERT INTO journal_gaps (first_position, last_position, heartbeats, chain) "
        "VALUES (?, ?, 1, ?)",
        (position, position, chain),
    )
    conn.execute("UPDATE heartbeat_summaries SET count = count + 1")
    conn.execute("UPDATE compactions SET heartbeats = heartbeats + 1")


@pytest.mark.xfail(
    strict=True,
    reason=(
        "ADV-0005-51 / R23: riesgo aceptado por ian (2026-11-14) hasta la MAC del Sprint 7. "
        "Estricto: si pasa sin la MAC, el CI falla y hay que revisar el riesgo."
    ),
)
def test_adv0005_51_forged_compaction_hides_a_panic_without_trace(db: Path) -> None:
    """Sin calcular ningún hash, un pánico del medio del journal (rodeado de eventos que no
    son latidos) desaparece del replay sin ``JournalCorrupted`` y sin ``rolled_back``.

    Ronda 3: la compactación pasó de lápidas a borrar la fila y dejar un tramo en
    ``journal_gaps`` (ADV-0005-09). El test aplica la manipulación que corresponde al
    esquema que encuentra: con lápidas, marcar la fila como lápida de latido; con tramos,
    copiar el eslabón guardado del pánico a un tramo nuevo en su posición. En los dos casos
    la cadena, la cabeza, los recibidos y la marca de agua (ADR-0014 §10) siguen cerrando.
    Antes del PR, borrar una fila del medio obligaba a recalcular la cadena de todas las
    siguientes."""
    clock = Clock()
    store = SqliteEventStore.open(db, boot_id=BOOT, clock=clock)
    store.receive_many([heartbeat(0), _door(1), panic(2), _door(3)])
    store.process_inbox()
    assert store.compact_heartbeats() == 1
    assert [e.event_type for e in store.replay()] == ["door.opened", "panic.pressed", "door.opened"]
    store.close()  # cierre limpio: la marca de agua queda con el pánico adentro

    conn = sqlite3.connect(db)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "journal_gaps" in tables:
        _hide_panic_as_gap(conn)
    else:
        _hide_panic_as_tombstone(conn)
    conn.commit()
    conn.close()

    with SqliteEventStore.open(db, boot_id=_boot(1), clock=clock) as reopened:
        evidence = reopened.p0_conflicts()
        try:
            events = list(reopened.replay())
        except JournalCorrupted:
            return  # detectado: es lo que se espera
        assert evidence.rolled_back, (
            f"el pánico desapareció sin rastro; replay = {[e.event_type for e in events]}"
        )


# ---------------------------------------------------------------- ADV-0005-52


def test_adv0005_52_flood_summaries_exhaust_the_protected_reserve(db: Path) -> None:
    """ADR-0012: ``identity.failed`` y ``tamper.detected`` "no pueden ocupar ninguna de las
    dos" sub-reservas. El resumen (que es un ``identity.failed``) entra con el límite
    ``PROTECTED``, y cada ``open()`` cierra todas las ventanas: quien corta la energía del
    edge (o espera ventanas) llena la reserva protegida y un ``config.applied`` es
    ``REFUSED``."""
    clock = Clock()
    policy = RetentionPolicy(
        total_bytes=20_000,
        p0_reserve_bytes=10_000,
        critical_reserve_bytes=2_000,
        flood_individual_limit=1,
    )
    seq = 0
    for boot in range(40):  # 40 cortes de energía
        store = SqliteEventStore.open(db, boot_id=_boot(boot), policy=policy, clock=clock)
        batch = []
        for reason in REASONS:
            for _ in range(3):  # 1 individual + 2 agregados por motivo
                batch.append(failed(seq, reason))
                seq += 1
        store.receive_many(batch)
        store.process_inbox()
        store.close()
        clock.advance(5)  # el corte dura segundos: la ventana de 600 s no venció

    store = SqliteEventStore.open(db, boot_id=_boot(99), policy=policy, clock=clock)
    store.process_inbox()
    protected_used = store.budget().by_class["protected"]
    receipt = store.receive(config(seq))
    store.close()
    assert protected_used == 0, f"los resúmenes de la inundación ocupan {protected_used} B"
    assert receipt.status is S.ACCEPTED


# ---------------------------------------------------------------- ADV-0005-53


def test_adv0005_53_aggregated_flood_grows_tables_outside_the_budget(db: Path) -> None:
    """Con el espacio general agotado, cada ``identity.failed`` con un ``device_id`` nuevo
    es ``AGGREGATED`` (ACK) y deja una fila en ``aggregated_ranges`` y otra en ``devices``
    que nunca se podan ni se cuentan en el presupuesto: el disco real crece sin límite
    hasta ``StorageFull`` mientras ``budget()`` no se mueve.

    Ajuste tras la corrección: ``REFUSED`` (sin ACK, la fuente conserva el evento) es una
    respuesta válida cuando la fila nueva no cabe; lo que se exige es la cota."""
    clock = Clock()
    policy = RetentionPolicy(total_bytes=1_000, p0_reserve_bytes=900, flood_individual_limit=1)
    store = SqliteEventStore.open(db, boot_id=BOOT, policy=policy, clock=clock)
    before = store.budget().used_bytes
    total = AGGREGATED_RECEIPTS + 2_000
    for start in range(0, total, 500):
        batch = [
            failed(0, eid=10_000 + i, device_id=f"sim-dev-{i}") for i in range(start, start + 500)
        ]
        statuses = {r.status for r in store.receive_many(batch)}
        assert statuses <= {S.AGGREGATED, S.ACCEPTED, S.REFUSED}
    ranges = store._live().execute("SELECT count(*) FROM aggregated_ranges").fetchone()[0]
    devices = store._live().execute("SELECT count(*) FROM devices").fetchone()[0]
    after = store.budget().used_bytes
    store.close()
    assert after - before < 1_000
    # Lo que no se cuenta en el presupuesto tiene que estar acotado (como los recibos).
    assert ranges <= AGGREGATED_RECEIPTS, f"{ranges} filas de rangos fuera del presupuesto"
    assert devices <= AGGREGATED_RECEIPTS, f"{devices} filas de devices fuera del presupuesto"


def test_adv0005_53b_gapped_sequences_of_one_device_grow_ranges_without_bound(db: Path) -> None:
    """Variante con un solo dispositivo (ya conocido, no paga fila de ``devices``) y
    secuencias salteadas: cada agregado abre un rango nuevo en ``aggregated_ranges``."""
    clock = Clock()
    policy = RetentionPolicy(flood_individual_limit=1)
    store = SqliteEventStore.open(db, boot_id=BOOT, policy=policy, clock=clock)
    total = AGGREGATED_RECEIPTS + 2_000
    for start in range(0, total, 500):
        batch = [failed(2 * i, eid=20_000 + i) for i in range(start, start + 500)]
        statuses = {r.status for r in store.receive_many(batch)}
        assert statuses <= {S.AGGREGATED, S.ACCEPTED, S.REFUSED}
    ranges = store._live().execute("SELECT count(*) FROM aggregated_ranges").fetchone()[0]
    store.close()
    assert ranges <= AGGREGATED_RECEIPTS, f"{ranges} filas de rangos de un solo dispositivo"


# ---------------------------------------------------------------- ADV-0005-54


def test_adv0005_54_runner_checks_cannot_see_a_lost_aggregate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``JournalChecks.lost`` resta los ``AGGREGATED`` sin comprobar que algún resumen
    los cuente. Si el cierre de ventanas pierde el conteo (aquí: cierra la ventana pero no
    guarda el resumen), el runner sigue diciendo ``ok``.

    Ajuste tras la corrección: la versión original borraba ``flood_windows`` en cada
    transacción, y con el cierre al inicio de cada transacción ya no quedaba ningún
    ``AGGREGATED`` que perder. Ahora se anula solo el guardado del resumen, después de
    que los 5 eventos se agregaron, y se exige ese precondicional."""
    import json

    from guardian_contracts import validate_scenario
    from guardian_edge.runner import run_scenario

    real = _retention._store_summary

    def lossy(*args: Any, **kwargs: Any) -> None:
        return None  # la ventana se cierra y el resumen nunca llega al inbox

    s06 = Path(__file__).resolve().parents[2] / "scenarios" / "S06_dual_signal_loss_not_theft.json"
    data = json.loads(s06.read_text())
    data["id"] = "S92"
    data["name"] = "adv_lost_aggregate"
    data["invariants"] = ["INV-01", "INV-04"]
    data["events"] = [
        {
            "at_seconds": i,
            "event_type": "identity.failed",
            "payload": {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1},
        }
        for i in range(25)
    ] + [{"at_seconds": 700, "event_type": "ignition.changed", "payload": {"ignition_on": True}}]
    scenario = validate_scenario(data)

    honest = run_scenario(scenario, replays=1, data_dir=tmp_path / "a")
    assert any("aggregate" in e.payload for e in honest.journal)  # control: hay resumen
    monkeypatch.setattr(_retention, "_store_summary", lossy)
    report = run_scenario(scenario, replays=1, data_dir=tmp_path / "b")
    monkeypatch.setattr(_retention, "_store_summary", real)
    assert not any("aggregate" in e.payload for e in report.journal)
    # Precondición: hubo agregados (solo 20 individuales en el journal de 25 entregados).
    failed_in_journal = [e for e in report.journal if e.event_type == "identity.failed"]
    assert len(failed_in_journal) == 20
    assert not report.journal_checks.ok, "5 ACK AGGREGATED perdidos y el runner dice ok"


# ---------------------------------------------------------------- ADV-0005-55


def _tamper_on(seq: int, sensor_id: str, kind: str = "camera_occluded") -> Any:
    payload = {"sensor_id": sensor_id, "kind": kind}
    return make_event(seq, event_type="tamper.detected", payload=payload, source="sensor_board")


def test_adv0005_55_flood_on_one_sensor_masks_a_tamper_on_another(db: Path) -> None:
    """La clave de agregación es ``(tipo, kind)`` y el resumen copia el ``sensor_id`` del
    primer agregado. Quien tapa y destapa la cámara de cabina 21 veces y después tapa la
    de carga deja un journal donde la cámara de carga no aparece en ningún evento.

    Ajuste tras la corrección: el evento de la cámara de carga puede ser ``ACCEPTED``
    (guardado uno a uno) o ``AGGREGATED``; en los dos casos es ACK. Lo que se exige es que
    el sensor aparezca en el journal, como ``sensor_id`` de un evento o dentro de
    ``aggregate.sensor_ids`` de un resumen."""
    clock = Clock()
    store = SqliteEventStore.open(db, boot_id=BOOT, clock=clock)  # N = 20 por defecto
    for seq in range(21):
        store.receive(_tamper_on(seq, "cam-cabin-1"))
    status = store.receive(_tamper_on(21, "cam-cargo-1")).status
    assert status in {S.ACCEPTED, S.AGGREGATED}
    clock.advance(601)
    store.process_inbox()  # cierra la ventana y pasa el resumen al journal
    journal = list(store.replay())
    store.close()
    sensors: set[str] = set()
    for e in journal:
        if e.event_type == "tamper.detected":
            sensors.add(e.payload["sensor_id"])
            sensors.update(e.payload.get("aggregate", {}).get("sensor_ids", ()))
    assert "cam-cargo-1" in sensors, f"la cámara de carga tapada no aparece: {sensors}"


# ---------------------------------------------------------------- ADV-0005-57


_FORGED_AGGREGATE = {
    "count": 1_000_000_000,
    "first_occurred_at": "2025-01-01T00:00:00Z",
    "last_occurred_at": "2026-01-01T00:00:00Z",
    "window_started_at": "2025-01-01T00:00:00Z",
    "window_s": 86400,
}


def _forged(event_type: str, payload: dict[str, Any], source: str) -> GuardianEvent:
    from guardian_contracts import validate_event

    return validate_event(
        {
            "schema_version": "1.1",
            "event_id": "00000000-0000-4000-8000-00000000f0f0",
            "tenant_id": "sim-tenant",
            "device_id": "sim-device-01",
            "vehicle_id": "sim-vehicle-01",
            "boot_id": str(BOOT),
            "sequence": 0,
            "occurred_at": "2026-01-01T00:00:00Z",
            "clock_uncertainty_ms": 0,
            "event_type": event_type,
            "source": source,
            "payload": payload,
        }
    )


def _forged_tamper() -> GuardianEvent:
    from guardian_contracts import ContractViolation

    base = {"sensor_id": "cam-cargo-1", "kind": "camera_occluded"}
    # El schema corregido exige ``sensor_ids`` y ``other_sensor_events`` en el resumen de
    # tamper; el original no los admite. El atacante arma el que el schema acepte.
    extended = {**_FORGED_AGGREGATE, "sensor_ids": ["cam-cargo-1"], "other_sensor_events": 0}
    try:
        return _forged("tamper.detected", {**base, "aggregate": extended}, "sensor_board")
    except ContractViolation:
        return _forged("tamper.detected", {**base, "aggregate": _FORGED_AGGREGATE}, "sensor_board")


def _forged_failed() -> GuardianEvent:
    payload = {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1}
    return _forged("identity.failed", {**payload, "aggregate": _FORGED_AGGREGATE}, "edge")


@pytest.mark.parametrize("make", [_forged_tamper, _forged_failed], ids=["tamper", "identity"])
def test_adv0005_57_a_source_can_inject_a_forged_summary(db: Path, make: Any) -> None:
    """``payload.aggregate`` es un campo que solo el store debería producir (ADR-0012), pero
    el store acepta de cualquier fuente un evento 1.1 con un ``aggregate`` inventado y lo
    guarda como evidencia, indistinguible de un resumen real.

    Ajuste tras la corrección: el schema corregido exige ``sensor_ids`` y
    ``other_sensor_events`` en el resumen de tamper, así que el evento forjado se arma con
    los campos que el schema vigente acepte (el original no los admite). Se agrega el caso
    de ``identity.failed``, cuyo ``aggregate`` no cambió. Además se exige que el evento no
    llegue al journal."""
    forged = make()
    store = SqliteEventStore.open(db, boot_id=BOOT, clock=Clock())
    receipt = store.receive(forged)
    store.process_inbox()
    journal = list(store.replay())
    store.close()
    assert receipt.status is not S.ACCEPTED, "un resumen forjado por la fuente se guardó"
    assert not any("aggregate" in e.payload for e in journal)


# ---------------------------------------------------------------- ADV-0005-58


def test_adv0005_58_crash_after_commit_on_an_aggregate_reports_a_false_loss(
    tmp_path: Path,
) -> None:
    """``crash_after_commit`` sobre un evento que fue ``AGGREGATED``: la re-entrega es
    ``DUPLICATE`` y el runner la suma a ``acked`` (no a ``aggregated``), así que ``lost``
    vale 1 aunque el conteo está completo."""
    import json

    from guardian_contracts import validate_scenario
    from guardian_edge.runner import run_scenario

    s06 = Path(__file__).resolve().parents[2] / "scenarios" / "S06_dual_signal_loss_not_theft.json"
    data = json.loads(s06.read_text())
    data["id"] = "S93"
    data["name"] = "adv_crash_on_aggregate"
    data["invariants"] = ["INV-01", "INV-04"]
    events: list[dict[str, Any]] = [
        {
            "at_seconds": i,
            "event_type": "identity.failed",
            "payload": {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1},
        }
        for i in range(25)
    ]
    events[22]["fault"] = "crash_after_commit"
    events.append(
        {"at_seconds": 700, "event_type": "ignition.changed", "payload": {"ignition_on": True}}
    )
    data["events"] = events
    report = run_scenario(validate_scenario(data), replays=1, data_dir=tmp_path)
    failed_events = [e for e in report.journal if e.event_type == "identity.failed"]
    counted = sum(
        e.payload["aggregate"]["count"] if "aggregate" in e.payload else 1 for e in failed_events
    )
    assert counted == 25  # control: nada se perdió (22 individuales + resumen de 3)
    assert report.journal_checks.lost == 0, report.journal_checks
