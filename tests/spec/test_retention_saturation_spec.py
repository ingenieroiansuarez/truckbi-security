"""Especificación de `budget().degraded` cuando el store está saturado (V3-01 a V10).

Fuente: SPRINT-02-PLAN §5.5, punto `budget().degraded`, sub-punto "saturado" (decisión de
ian del 2026-11-14, reescrito por V6-01, V7-01, V8-01 y V9-01), y los problemas de
`docs/revisiones/PR-0005/verificador-3.md` (V3-01: las filas de compactación llenan el
espacio general dejando un hueco menor que un latido, todos los latidos quedan `REFUSED` y
`degraded` seguía en `False`), `verificador-6.md` (V6-01: un emisor externo apagaba la marca
alternando agregados que abren y funden rangos) y `verificador-7.md` (V7-01: el mismo emisor
tapaba el rechazo del latido con un `REFUSED` propio de 64 B y después fundía rangos) y
`verificador-8.md` (V8-01: un latido del mismo tamaño entraba gracias a la compactación de la
admisión y `degraded` seguía en `True`; V8-02: "o si el guardado ya cabe" no se alcanzaba) y
`verificador-9.md` (V9-01: un evento del general borraba el rechazo de un P0 y ocupaba el
lugar que el P0 necesitaba; V9-02: sin presupuesto, entrar borraba lo guardado) y
`verificador-10.md` (V9-01 sin verificar: un `tamper.detected` borraba el rechazo de un
pánico que todavía cabía y otros llenaban después el lugar).

Contrato que se especifica, frase por frase:

- C1. `degraded` es `True` mientras el store esté saturado: un `REFUSED` por espacio
  guardado seguiría sin caber hoy, `used_bytes + tamaño > limit(clase)`.
- C2 (Qué se guarda). Un rechazo por límite: espacio general (`flood`, `context`,
  `telemetry`), `protected` y `critical`; para cada uno, el tamaño del rechazo más grande
  que todavía no se borró. Para un evento, el tamaño es su JSON canónico. Para un agregado
  cuyas filas no caben, el tamaño son esas filas (64 B cada una) y el límite es el del
  espacio general. Un `REFUSED` nuevo reemplaza al guardado solo si es más grande (V7-01).
  Cuenta aunque no haya habido nada que compactar.
- C2b (Cuándo se borra). Cuando entra un evento de tamaño mayor o igual al guardado: un
  `ACCEPTED` de su JSON, o un `AGGREGATED` que cobra filas nuevas, por el tamaño de esas
  filas (nunca por su JSON), después de la compactación que hace la admisión (V8-01). Se
  borra el rechazo guardado de su límite, sin importar cuánto lugar deja la entrada (S-23,
  con el residual V10-01). En un límite más alto (general → `protected` → `critical`) se
  borra solo si la reserva entre los dos límites alcanza para el rechazo guardado:
  `limit(propio) + tamaño ≤ limit(alto)`. Mientras `degraded` está en `False`, lo usado no
  pasa del límite general, así que el rechazo cabe aunque después se llene; un evento
  `protected` sí puede ocupar la reserva crítica, pero solo con `used ≥ límite general`, y
  entonces `degraded` ya es `True` (V9-01, verificadores 9 a 11; V12-02).
  Hacia arriba se evalúa con el presupuesto vigente (S-22). Los de límites más bajos no se
  borran nunca. Sin
  presupuesto (`total_bytes=None`) entrar no borra nada (V9-02). Un agregado de un emisor
  externo cobra filas de 64 B, que no borran el rechazo de un latido; un evento suyo
  `ACCEPTED` (por ejemplo un `tamper.detected` de hasta 499 B, S-20) solo entra si había
  lugar para su tamaño. Los resúmenes de inundación y las anomalías no borran nada (S-19).
  Alternar agregados que abren y funden rangos no libera espacio (V6-01).
- C3 (Cuándo se calcula). En cada `budget()`, a partir del espacio. Un rechazo guardado deja
  de marcar sin que nada lo borre cuando el espacio le deja lugar: al subir el presupuesto
  o al compactar.
- C3b. Si el espacio vuelve a llenarse antes de que se borre, vuelve a marcar.
- C4 (P0). Un rechazo de P0 se evalúa con el límite de su clase. Un evento chico del espacio
  general que entra no lo borra (C2b: es más chico) ni prueba que el P0 quepa.
- C5. Se guarda en la base y vale igual después de reabrir. Al reabrir con otro presupuesto
  se evalúa con el límite nuevo. Sin presupuesto (`total_bytes=None`) nunca está saturado.
- C6. Solo cambia `degraded`: no cambia qué se guarda ni qué se rechaza.
- C7 (Costo). Un `REFUSED` de un evento más grande que todo el espacio de su límite deja
  `degraded` en `True` mientras el presupuesto no alcance para ese evento, o hasta que entre
  uno de ese tamaño o más (V7-03; aclarado tras S-14; V12-01).

Para que cada test pruebe la saturación y no la regla vieja (`used_bytes ≥ limit(CONTEXT)`),
todos comprueban que `used_bytes < limit(CONTEXT)` cuando esperan `degraded is True`, y que
ninguna ventana de inundación tiene un resumen pendiente (salvo donde se indica).

Las ambigüedades se marcan con `AMBIGÜEDAD S-NN` y se listan en
`docs/revisiones/PR-0005/especificador-ronda-6.md` (S-01 a S-09),
`especificador-ronda-7.md` (S-10 a S-14), `especificador-ronda-8.md` (S-15 a S-18) y
`especificador-ronda-9.md` (S-19 a S-21), `especificador-ronda-10.md` (S-22 a S-24) y
`especificador-ronda-11.md` (S-25 en adelante).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_adapters import sqlite_store
from guardian_contracts import GuardianEvent, serialize_event
from guardian_domain import retention
from guardian_domain.clock import VirtualClock, format_utc

pytestmark = pytest.mark.spec

SqliteEventStore = sqlite_store.SqliteEventStore
ReceiptStatus = sqlite_store.ReceiptStatus
RetentionPolicy = retention.RetentionPolicy
RetentionClass = retention.RetentionClass

ACCEPTED = ReceiptStatus.ACCEPTED
REFUSED = ReceiptStatus.REFUSED
AGGREGATED = ReceiptStatus.AGGREGATED
DUPLICATE = ReceiptStatus.DUPLICATE

T0 = datetime(2026, 1, 1, tzinfo=UTC)
DEVICE = "sim-device-01"
# Identificadores de un emisor externo con el largo máximo del patrón `id` del schema.
LONG_DEVICE = "sim-" + "x" * 59
LONG_SENSOR = "sen-" + "y" * 59
NEWCOMER = "sim-device-09"
ROW_BYTES = 64  # §5.5: costo de cada fila nueva (compactación y agregados).
P0_RESERVE = 20_000
# Compactar un único latido deja 1 resumen, 1 tramo, 1 rango y 1 registro (§5.5 CX-02).
ONE_BEAT_ROWS = 4 * ROW_BYTES


def size(event: GuardianEvent) -> int:
    return len(serialize_event(event))


def heartbeat_payload(uptime_s: int = 3600) -> dict[str, Any]:
    return {
        "uptime_s": uptime_s,
        "security_state": "NORMAL",
        "connectivity_state": "ONLINE",
        "power_state": "MAIN",
        "health_state": "HEALTHY",
        "config_version": 1,
        "outbox_backlog": 0,
    }


def long_tamper(feed: Feed) -> GuardianEvent:
    """`tamper.detected` de un sensor nuevo con un `sensor_id` del largo máximo (S-20)."""
    return feed.make("tamper.detected", {"sensor_id": LONG_SENSOR, "kind": "camera_occluded"})


def identity_failed_payload() -> dict[str, Any]:
    return {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1}


class Feed:
    """Eventos sintéticos de un dispositivo con `event_id` y secuencia nuevos cada vez."""

    def __init__(self, spec: SimpleNamespace, device_id: str = DEVICE, first_n: int = 0) -> None:
        self.spec = spec
        self.device_id = device_id
        self.n = first_n
        self.seq = 0

    def make(
        self,
        event_type: str = "ignition.changed",
        payload: Mapping[str, Any] | None = None,
        *,
        at: datetime = T0,
    ) -> GuardianEvent:
        if payload is None and event_type == "device.heartbeat":
            payload = heartbeat_payload()
        if payload is None and event_type == "identity.failed":
            payload = identity_failed_payload()
        event: GuardianEvent = self.spec.journal_event(
            self.n,
            sequence=self.seq,
            device_id=self.device_id,
            event_type=event_type,
            payload=payload,
            occurred_at=format_utc(at),
        )
        self.n += 1
        self.seq += 1
        return event

    def at_sequence(self, sequence: int, event_type: str = "identity.failed") -> GuardianEvent:
        """Evento nuevo (`event_id` nuevo) con la secuencia que se pide."""
        self.seq = sequence
        return self.make(event_type)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.db"


def _open(db: Path, spec: SimpleNamespace, n: int, *, policy: Any) -> Any:
    return SqliteEventStore.open(
        db, boot_id=spec.boot_uuid(n), policy=policy, clock=VirtualClock(T0)
    )


def _policy(general: int, *, p0_reserve: int = P0_RESERVE, critical: int = 0) -> Any:
    """Política con un espacio general de exactamente `general` bytes."""
    return RetentionPolicy(
        total_bytes=general + p0_reserve,
        p0_reserve_bytes=p0_reserve,
        critical_reserve_bytes=critical,
    )


def _general(policy: Any) -> int:
    limit = policy.limit(RetentionClass.CONTEXT)
    assert isinstance(limit, int)
    return limit


def _limit(policy: Any, event_type: str) -> int:
    limit = policy.limit(retention.retention_class_of(event_type))
    assert isinstance(limit, int)
    return limit


def _assert_saturated(store: Any, policy: Any, *, open_aggregates: bool = False) -> None:
    """`degraded` es `True` y no lo explica la regla vieja ni un resumen pendiente.

    Con `open_aggregates` se permite una ventana abierta con agregados cuyo resumen
    todavía no se intentó: según ADV-0005-03 no degrada (AMBIGÜEDAD S-05)."""
    state = store.budget()
    assert state.used_bytes < _general(policy)
    if not open_aggregates:
        assert all(w.aggregated == 0 for w in store.open_flood_windows())
    assert state.degraded is True


def _assert_not_degraded(store: Any, policy: Any) -> None:
    state = store.budget()
    assert state.used_bytes < _general(policy)
    assert state.degraded is False


def _state_view(state: Any) -> tuple[Any, ...]:
    """Todo `BudgetState` menos `degraded` (C6)."""
    return (
        state.policy,
        state.used_bytes,
        dict(state.by_class),
        state.refused,
        state.aggregated,
    )


# ---------------------------------------------------------------------------
# C1 + C2: el escenario del verificador 3 (V3-01)
# ---------------------------------------------------------------------------


def test_endless_heartbeats_end_refused_and_degraded_below_the_limit(
    db: Path, spec: SimpleNamespace
) -> None:
    """V3-01: latidos sostenidos (uno por ventana) con un presupuesto chico. Las filas de
    compactación se cobran y nunca se devuelven del todo, así que llega un latido que no
    cabe ni después de compactar. En ese punto lo usado queda por debajo del límite general
    con un hueco menor que un latido, y aun así `degraded` es `True` (C1, C2)."""
    beat_size = size(Feed(spec).make("device.heartbeat"))
    feed = Feed(spec)
    policy = _policy(40 * beat_size)
    general = _general(policy)
    accepted = 0
    with _open(db, spec, 1, policy=policy) as store:
        for hour in range(5000):
            beat = feed.make("device.heartbeat", at=T0 + timedelta(hours=hour))
            receipt = store.receive(beat)
            if receipt.status == REFUSED:
                break
            assert receipt.status == ACCEPTED
            accepted += 1
            store.process_inbox()
            # Mientras los latidos entran, el store no está saturado.
            assert store.budget().degraded is (store.budget().used_bytes >= general)
        assert receipt.status == REFUSED
        assert accepted > 0
        state = store.budget()
        assert state.refused == 1
        # "Aun después de compactar": el latido que no cupo disparó la compactación.
        assert store.compactions() != []
        # El hueco es menor que un latido, pero lo usado no llega al límite.
        assert state.used_bytes < general
        assert general - state.used_bytes < size(beat)
        _assert_saturated(store, policy)
        # Los latidos siguientes siguen `REFUSED` y el store sigue saturado.
        for hour in range(5000, 5005):
            beat = feed.make("device.heartbeat", at=T0 + timedelta(hours=hour))
            assert store.receive(beat).status == REFUSED
            _assert_saturated(store, policy)
        assert store.budget().refused == 6
        used = store.budget().used_bytes
    # C5: después de reabrir sigue saturado y un latido sigue sin caber.
    with _open(db, spec, 2, policy=policy) as store:
        assert store.budget().used_bytes == used
        _assert_saturated(store, policy)
        beat = feed.make("device.heartbeat", at=T0 + timedelta(hours=6000))
        assert store.receive(beat).status == REFUSED
        _assert_saturated(store, policy)


# ---------------------------------------------------------------------------
# C2: cualquier `REFUSED` por espacio, de cualquier clase
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("event_type", "p0_reserve", "critical"),
    [
        ("camera.person_detected", P0_RESERVE, 0),  # context
        ("device.heartbeat", P0_RESERVE, 0),  # telemetry, sin latidos que compactar
        ("config.applied", 100, 50),  # protected: no cabe ni en su límite más alto
        ("incident.action", 100, 50),  # critical: no cabe ni con toda la reserva
    ],
    ids=["context", "telemetry", "protected", "critical"],
)
def test_any_refused_by_space_marks_degraded(
    db: Path, spec: SimpleNamespace, event_type: str, p0_reserve: int, critical: int
) -> None:
    feed = Feed(spec)
    fill = feed.make("door.opened")
    big = feed.make(event_type)
    hole = 10
    policy = _policy(size(fill) + hole, p0_reserve=p0_reserve, critical=critical)
    limit = _limit(policy, event_type)
    with _open(db, spec, 1, policy=policy) as store:
        assert store.receive(fill).status == ACCEPTED
        _assert_not_degraded(store, policy)
        assert size(fill) + size(big) > limit
        assert store.receive(big).status == REFUSED
        assert store.budget().refused == 1
        assert store.budget().used_bytes == size(fill)
        assert store.compactions() == []  # C2: aunque no haya habido nada que compactar
        _assert_saturated(store, policy)


def test_refused_after_the_journal_was_compacted_marks_degraded(
    db: Path, spec: SimpleNamespace
) -> None:
    """C1/C2: la compactación libera, pero no lo suficiente."""
    feed = Feed(spec)
    beat = feed.make("device.heartbeat")
    door = feed.make("door.opened")
    big = feed.make("camera.person_detected")
    # Tras compactar el latido quedan la puerta y 4 filas (resumen, tramo, rango, registro).
    after_compaction = size(door) + ONE_BEAT_ROWS
    policy = _policy(after_compaction + size(big) - 1)
    assert size(beat) + size(door) + size(big) > _general(policy)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive_many([beat, door])
        store.process_inbox()
        _assert_not_degraded(store, policy)
        assert store.receive(big).status == REFUSED
        assert [r.heartbeats for r in store.compactions()] == [1]
        assert store.budget().used_bytes == after_compaction
        _assert_saturated(store, policy)


def test_aggregate_whose_rows_do_not_fit_marks_degraded(db: Path, spec: SimpleNamespace) -> None:
    """C2 "un agregado cuyas filas no caben" (§5.5, ADV-0005-53)."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    same_device = feed.make("identity.failed")  # no cabe: AGGREGATED, primer rango, 0 B
    newcomer = Feed(spec, NEWCOMER, first_n=90_000).make("identity.failed")
    policy = _policy(size(fill) + ROW_BYTES - 1)
    with _open(db, spec, 1, policy=policy) as store:
        assert store.receive(fill).status == ACCEPTED
        assert store.receive(same_device).status == AGGREGATED
        assert store.budget().used_bytes == size(fill)
        assert store.budget().refused == 0
        assert store.budget().degraded is False
        assert store.receive(newcomer).status == REFUSED  # la fila del dispositivo no cabe
        assert store.budget().refused == 1
        assert store.budget().used_bytes == size(fill)
        # AMBIGÜEDAD S-05: hay una ventana abierta con un agregado cuyo resumen todavía no se
        # intentó (no degrada, ADV-0005-03).
        _assert_saturated(store, policy, open_aggregates=True)


def test_refused_aggregate_is_measured_by_its_rows_in_flood(
    db: Path, spec: SimpleNamespace
) -> None:
    """C2: el tamaño de un agregado rechazado son sus filas (64 B), no su JSON, y su clase
    es `flood`. Al liberar con la compactación cabe la fila (pero no el JSON del evento):
    la marca se apaga (C3)."""
    feed = Feed(spec)
    pending_beat = feed.make("device.heartbeat")  # en el inbox: no se compacta solo
    newcomer = Feed(spec, NEWCOMER, first_n=90_000).make("identity.failed")
    policy = _policy(size(pending_beat) + ROW_BYTES - 1)
    general = _general(policy)
    assert size(pending_beat) + size(newcomer) > general  # no cabe uno a uno: se agrega
    with _open(db, spec, 1, policy=policy) as store:
        assert store.receive(pending_beat).status == ACCEPTED
        assert store.receive(newcomer).status == REFUSED  # la fila del dispositivo no cabe
        assert store.compactions() == []
        _assert_saturated(store, policy)
        assert store.process_inbox() == 1
        _assert_saturated(store, policy)  # pasar al journal no libera nada
        assert store.compact_heartbeats() == 1
        used = store.budget().used_bytes
        assert used == ONE_BEAT_ROWS
        # Cabe la fila del agregado; el JSON del evento seguiría sin caber.
        assert used + ROW_BYTES <= general
        assert used + size(newcomer) > general
        _assert_not_degraded(store, policy)


# ---------------------------------------------------------------------------
# C2 "el rechazo nuevo reemplaza al anterior"
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("big_last", [False, True], ids=["small_last", "big_last"])
def test_the_biggest_refusal_that_does_not_fit_is_kept(
    db: Path, spec: SimpleNamespace, big_last: bool
) -> None:
    """C2 (V7-01): dos `REFUSED` seguidos del espacio general, uno grande y uno chico.
    Después la compactación deja lugar para el chico pero no para el grande. Un rechazo
    chico no reemplaza al grande que todavía no cabe; uno grande sí reemplaza al chico.
    En los dos órdenes queda guardado el grande y el store sigue saturado."""
    feed = Feed(spec)
    pending_beat = feed.make("device.heartbeat")
    big = feed.make("camera.person_detected")
    small = feed.make("ignition.changed")
    # Tras compactar el latido quedan 4 filas; el hueco queda entre `small` y `big`.
    general = ONE_BEAT_ROWS + (size(small) + size(big)) // 2
    policy = _policy(general)
    assert ONE_BEAT_ROWS + size(small) <= general < ONE_BEAT_ROWS + size(big)
    assert size(pending_beat) + size(small) > general  # antes de compactar, ninguno cabe
    order = [small, big] if big_last else [big, small]
    with _open(db, spec, 1, policy=policy) as store:
        assert store.receive(pending_beat).status == ACCEPTED
        assert [store.receive(e).status for e in order] == [REFUSED, REFUSED]
        assert store.budget().refused == 2
        _assert_saturated(store, policy)
        store.process_inbox()
        assert store.compact_heartbeats() == 1
        assert store.budget().used_bytes == ONE_BEAT_ROWS
        _assert_saturated(store, policy)
        assert store.receive(big).status == REFUSED  # y un evento de ese tamaño se rechaza


def test_a_bigger_refusal_replaces_a_kept_one_that_already_fits(
    db: Path, spec: SimpleNamespace
) -> None:
    """C2 "solo si es más grande" (V8-02 quitó "o si el guardado ya cabe", S-15). Se guarda
    una ignición rechazada; con más presupuesto ya cabe (`False`). Con ese presupuesto se
    rechaza una cámara, más grande: la reemplaza, y desde entonces ese presupuesto ya no
    alcanza."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    small = feed.make("ignition.changed")
    big = feed.make("camera.person_detected")
    tight = _policy(size(fill) + 10)
    roomy = _policy(size(fill) + size(small))  # la ignición cabe justo; la cámara no
    with _open(db, spec, 1, policy=tight) as store:
        store.receive(fill)
        assert store.receive(small).status == REFUSED
        _assert_saturated(store, tight)
    with _open(db, spec, 2, policy=roomy) as store:
        assert store.budget().used_bytes + size(small) == _general(roomy)
        _assert_not_degraded(store, roomy)
        assert store.receive(big).status == REFUSED
        _assert_saturated(store, roomy)
    with _open(db, spec, 3, policy=roomy) as store:
        _assert_saturated(store, roomy)  # lo guardado es la cámara, no la ignición


def test_a_kept_refusal_marks_again_when_the_space_fills(db: Path, spec: SimpleNamespace) -> None:
    """C3b: la compactación deja lugar para el rechazo guardado (`False`). Después entra un
    evento más chico que el guardado (no lo borra, C2b) que vuelve a llenar el espacio, sin
    ningún `REFUSED` nuevo: el rechazo guardado vuelve a marcar."""
    feed = Feed(spec)
    pending_beat = feed.make("device.heartbeat")
    big = feed.make("camera.person_detected")
    small = feed.make("ignition.changed")
    general = ONE_BEAT_ROWS + size(big) + 10
    policy = _policy(general)
    assert size(pending_beat) + size(big) > general
    assert ONE_BEAT_ROWS + size(small) + size(big) > general
    with _open(db, spec, 1, policy=policy) as store:
        assert store.receive(pending_beat).status == ACCEPTED
        assert store.receive(big).status == REFUSED
        _assert_saturated(store, policy)
        store.process_inbox()
        assert store.compact_heartbeats() == 1
        _assert_not_degraded(store, policy)
        refused = store.budget().refused
        assert store.receive(small).status == ACCEPTED
        assert store.budget().refused == refused
        assert store.budget().used_bytes == ONE_BEAT_ROWS + size(small)
        _assert_saturated(store, policy)
    with _open(db, spec, 2, policy=policy) as store:
        _assert_saturated(store, policy)


# ---------------------------------------------------------------------------
# C2b: cuándo se borra un rechazo guardado
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entering_type", "erases"),
    [
        ("ignition.changed", False),  # más chico que la cámara guardada
        ("camera.person_detected", True),  # del mismo tamaño
        ("device.heartbeat", True),  # más grande
    ],
    ids=["smaller", "equal", "bigger"],
)
def test_accepted_event_erases_a_kept_refusal_of_its_size_or_less(
    db: Path, spec: SimpleNamespace, entering_type: str, erases: bool
) -> None:
    """C2b: un `ACCEPTED` de tamaño mayor o igual al guardado lo borra; uno más chico no.
    Se ve después: un evento chico (que no borra nada) vuelve a llenar el espacio; si el
    rechazo sigue guardado, vuelve a marcar (C3b); si se borró, no."""
    feed = Feed(spec)
    beats = [feed.make("device.heartbeat", at=T0 + timedelta(minutes=m)) for m in range(2)]
    refused = feed.make("camera.person_detected")
    entering = feed.make(entering_type)
    filler = Feed(spec, "sim-device-02", first_n=50_000).make("ignition.changed")
    general = 1200
    policy = _policy(general)
    in_inbox = sum(size(e) for e in beats)
    assert in_inbox <= general < in_inbox + size(refused)
    if entering_type == "camera.person_detected":
        assert size(entering) == size(refused)
    assert (size(entering) >= size(refused)) is erases
    assert size(filler) < size(refused)
    after = ONE_BEAT_ROWS + size(entering) + size(filler)
    assert after < general < after + size(refused)
    with _open(db, spec, 1, policy=policy) as store:
        assert [r.status for r in store.receive_many(beats)] == [ACCEPTED, ACCEPTED]
        assert store.receive(refused).status == REFUSED  # los latidos del inbox no se compactan
        _assert_saturated(store, policy)
        store.process_inbox()
        # Dos latidos seguidos de una ventana y un dispositivo: 4 filas.
        assert store.compact_heartbeats() == 2
        assert store.budget().used_bytes == ONE_BEAT_ROWS
        _assert_not_degraded(store, policy)
        assert store.receive(entering).status == ACCEPTED
        assert store.receive(filler).status == ACCEPTED
        assert store.budget().used_bytes == after
        if erases:
            _assert_not_degraded(store, policy)
        else:
            _assert_saturated(store, policy)
    with _open(db, spec, 2, policy=policy) as store:  # el borrado también se guarda (C5)
        assert store.budget().degraded is not erases


@pytest.mark.parametrize(("kept", "erases"), [("rows", True), ("heartbeat", False)])
def test_aggregate_with_new_rows_erases_only_a_kept_refusal_of_those_rows_or_less(
    db: Path, spec: SimpleNamespace, kept: str, erases: bool
) -> None:
    """C2b: un `AGGREGATED` que cobra filas nuevas borra por el tamaño de esas filas (64 B):
    borra un rechazo guardado de filas (64 B), pero no el de un latido. Se ve después con un
    P0 que entra (no borra nada del general, C2b) y deja un hueco de 32 B: si el rechazo
    sigue guardado, marca."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    opener = feed.make("identity.failed")  # ACCEPTED: llena la cuota N=1 de la ventana
    rows_refusal = Feed(spec, NEWCOMER, first_n=90_000).make("identity.failed")
    beat = feed.make("device.heartbeat")
    entering = Feed(spec, "sim-device-08", first_n=80_000).make("identity.failed")
    panic = feed.make("panic.pressed")
    base = size(fill) + size(opener)

    def flood_policy(general: int) -> Any:
        return RetentionPolicy(
            total_bytes=general + P0_RESERVE,
            p0_reserve_bytes=P0_RESERVE,
            flood_individual_limit=1,
        )

    tight = flood_policy(base + ROW_BYTES - 1)
    roomy = flood_policy(base + ROW_BYTES + size(panic) + ROW_BYTES // 2)
    refused = rows_refusal if kept == "rows" else beat
    with _open(db, spec, 1, policy=tight) as store:
        assert store.receive(fill).status == ACCEPTED
        assert store.receive(opener).status == ACCEPTED
        # Las filas del dispositivo nuevo (64 B) o el latido no caben.
        assert store.receive(refused).status == REFUSED
        _assert_saturated(store, tight)
    # La ventana no tiene agregados: al reabrir no deja resumen y la cuota sigue llena.
    with _open(db, spec, 2, policy=roomy) as store:
        assert store.budget().used_bytes == base
        flood_before = store.budget().by_class["flood"]
        assert store.receive(entering).status == AGGREGATED  # dispositivo nuevo: +64 B
        assert store.budget().by_class["flood"] == flood_before + ROW_BYTES
        assert store.receive(panic).status == ACCEPTED
        used = store.budget().used_bytes
        assert used == base + ROW_BYTES + size(panic)
        assert _general(roomy) - used == ROW_BYTES // 2  # ni 64 B ni un latido caben
        assert store.budget().used_bytes < _general(roomy)
        assert store.budget().degraded is not erases  # AMBIGÜEDAD S-05: ventana abierta


@pytest.mark.parametrize(
    ("entering_type", "protected_erased"),
    [("device.heartbeat", True), ("ignition.changed", False)],
    ids=["general_bigger", "general_smaller"],
)
def test_a_general_entry_erases_upward(
    db: Path, spec: SimpleNamespace, entering_type: str, protected_erased: bool
) -> None:
    """C2b "y los de los límites más altos": un evento del espacio general que entra borra
    los rechazos de `protected` y `critical` de su tamaño o menos. Guardados: `config.applied`
    (protected) e `incident.action` (critical, más grande que cualquier evento del general).
    Presupuestos de prueba al reabrir (C5) aíslan cada límite."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    protected_event = feed.make("config.applied")
    critical_event = feed.make("incident.action")
    entering = feed.make(entering_type)
    start = _policy(size(fill) + 10, p0_reserve=100, critical=50)
    assert size(critical_event) > size(entering)
    assert (size(entering) >= size(protected_event)) is protected_erased
    with _open(db, spec, 1, policy=start) as store:
        store.receive(fill)
        assert store.receive(protected_event).status == REFUSED
        assert store.receive(critical_event).status == REFUSED
        _assert_saturated(store, start)
    roomy = _policy(size(fill) + 2000)
    with _open(db, spec, 2, policy=roomy) as store:
        assert store.receive(entering).status == ACCEPTED
    used = size(fill) + size(entering)

    def fits(policy: Any, event: GuardianEvent) -> bool:
        return used + size(event) <= _limit(policy, event.event_type)

    # Solo el protected podría marcar.
    protected_probe = RetentionPolicy(
        total_bytes=used + 600, p0_reserve_bytes=200, critical_reserve_bytes=200
    )
    assert not fits(protected_probe, protected_event)
    assert fits(protected_probe, critical_event)
    # Solo el critical podría marcar.
    critical_probe = RetentionPolicy(
        total_bytes=used + 500, p0_reserve_bytes=100, critical_reserve_bytes=10
    )
    assert fits(critical_probe, protected_event)
    assert not fits(critical_probe, critical_event)
    with _open(db, spec, 3, policy=protected_probe) as store:
        assert store.budget().used_bytes == used
        assert store.budget().used_bytes < _general(protected_probe)
        assert store.budget().degraded is not protected_erased
    with _open(db, spec, 4, policy=critical_probe) as store:
        _assert_saturated(store, critical_probe)  # 563 B > lo que entró: no se borra


@pytest.mark.parametrize(
    ("entering_type", "p0_probe_degraded"),
    [("maintenance.window_opened", False), ("incident.action", True)],
    ids=["protected_entry", "critical_entry"],
)
def test_a_p0_entry_never_erases_downward(
    db: Path, spec: SimpleNamespace, entering_type: str, p0_probe_degraded: bool
) -> None:
    """C2b "nunca los de límites más bajos": guardados una ignición (general), un
    `config.applied` (protected) y un `panic.pressed` (critical). Entra un P0 más grande que
    los tres.

    - Un `protected` que entra borra protected y, como la reserva crítica de ese momento
      alcanza para el pánico (`limit(protected) + pánico ≤ limit(critical)`), critical; no
      el general.
    - Un `critical` que entra borra solo critical: el protected y el general siguen.

    Ronda 11: con la regla de la reserva, `roomy` lleva una reserva crítica de 1000 B; con
    reserva crítica 0 el protected que entra ya no borraría el critical (lo prueba
    `test_upward_erase_needs_the_reserve_between_the_limits`)."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    general_event = feed.make("ignition.changed")
    protected_event = feed.make("config.applied")
    critical_event = feed.make("panic.pressed")
    entering = feed.make(entering_type)
    assert size(entering) >= max(size(protected_event), size(critical_event))
    start = _policy(size(fill) + 10, p0_reserve=100, critical=50)
    with _open(db, spec, 1, policy=start) as store:
        store.receive(fill)
        for event in (general_event, protected_event, critical_event):
            assert store.receive(event).status == REFUSED
        _assert_saturated(store, start)
    roomy = _policy(size(fill) + 2000, critical=1000)
    gap = _limit(roomy, "panic.pressed") - _limit(roomy, "config.applied")
    assert gap >= size(critical_event)  # la reserva protected→critical alcanza
    with _open(db, spec, 2, policy=roomy) as store:
        assert store.receive(entering).status == ACCEPTED
    used = size(fill) + size(entering)
    # Solo el general podría marcar: reservas enormes para los P0.
    general_probe = _policy(used + 10, p0_reserve=2000, critical=1000)
    assert used + size(protected_event) <= _limit(general_probe, "config.applied")
    with _open(db, spec, 3, policy=general_probe) as store:
        _assert_saturated(store, general_probe)
    # Sin reservas: el general cabe justo; el protected y el critical marcarían si siguen.
    p0_probe = RetentionPolicy(total_bytes=used + size(general_event))
    assert used + size(general_event) == _general(p0_probe)
    assert used + size(protected_event) > _limit(p0_probe, "config.applied")
    assert used + size(critical_event) > _limit(p0_probe, "panic.pressed")
    with _open(db, spec, 4, policy=p0_probe) as store:
        assert store.budget().used_bytes < _general(p0_probe)
        assert store.budget().degraded is p0_probe_degraded


def test_first_heartbeat_that_enters_after_a_refusal_clears_it(
    db: Path, spec: SimpleNamespace
) -> None:
    """V8-01: los latidos del inbox llenan el espacio y no se pueden compactar; un latido
    sale `REFUSED` (saturado, `used_bytes` bajo el límite). Después de `process_inbox`, el
    latido siguiente entra porque la admisión compacta: es del mismo tamaño, borra el
    rechazo y `degraded` es `False`, aunque `used_bytes + latido` pase el límite."""
    feed = Feed(spec)
    beats = [feed.make("device.heartbeat", at=T0 + timedelta(minutes=m)) for m in range(4)]
    general = size(beats[0]) + size(beats[1]) + 100
    policy = _policy(general)
    with _open(db, spec, 1, policy=policy) as store:
        assert [r.status for r in store.receive_many(beats[:2])] == [ACCEPTED, ACCEPTED]
        assert store.receive(beats[2]).status == REFUSED
        store.process_inbox()
        _assert_saturated(store, policy)
        assert store.receive(beats[3]).status == ACCEPTED  # la admisión compacta
        assert [r.heartbeats for r in store.compactions()] == [2]
        state = store.budget()
        assert state.used_bytes == ONE_BEAT_ROWS + size(beats[3])
        assert state.used_bytes + size(beats[2]) > general  # el cálculo solo marcaría
        _assert_not_degraded(store, policy)
    with _open(db, spec, 2, policy=policy) as store:
        _assert_not_degraded(store, policy)


def test_sawtooth_of_heartbeats_flags_only_while_refusing(db: Path, spec: SimpleNamespace) -> None:
    """Latidos seguidos con un presupuesto de pocos latidos: el journal se llena, la admisión
    compacta y al final las filas de compactación dejan el store rechazando (V3-01). Después
    de cada `ACCEPTED`, `degraded` solo puede venir de la regla vieja; después de cada
    `REFUSED`, es `True`. V9-03: este régimen no distingue la regla de borrado (después del
    primer rechazo no entra ningún latido); eso lo prueba
    `test_steady_heartbeats_after_one_refusal_never_flag`."""
    feed = Feed(spec)
    beat_size = size(feed.make("device.heartbeat"))
    feed = Feed(spec)
    policy = _policy(6 * beat_size)
    accepted = refused = 0
    with _open(db, spec, 1, policy=policy) as store:
        for minute in range(300):
            beat = feed.make("device.heartbeat", at=T0 + timedelta(minutes=minute))
            status = store.receive(beat).status
            store.process_inbox()
            state = store.budget()
            if status == ACCEPTED:
                accepted += 1
                assert state.degraded is (state.used_bytes >= _general(policy))
            else:
                assert status == REFUSED
                refused += 1
                assert state.degraded is True
        assert accepted > 6  # hubo diente de sierra: la admisión compactó
        assert refused > 0  # y el store terminó rechazando
        assert store.compactions() != []


def test_steady_heartbeats_after_one_refusal_never_flag(db: Path, spec: SimpleNamespace) -> None:
    """V8-01 en régimen (V9-03): un latido rechazado con un presupuesto chico; después, con
    un presupuesto de 30 latidos, ventana de 3600 s y reserva P0, llegan 400 latidos seguidos.
    Hay latidos que entran con `used + latido > general` (la admisión compacta): el primero
    de ellos borra el rechazo (C2b) y ninguno marca. Sin la regla de borrado, esos pasos
    darían `True` (el cálculo solo marcaría)."""
    feed = Feed(spec)
    beat_size = size(feed.make("device.heartbeat"))
    feed = Feed(spec)
    tight = _policy(beat_size - 1)
    with _open(db, spec, 1, policy=tight) as store:
        assert store.receive(feed.make("device.heartbeat")).status == REFUSED
        _assert_saturated(store, tight)
    steady = RetentionPolicy(
        total_bytes=30 * beat_size + P0_RESERVE,
        p0_reserve_bytes=P0_RESERVE,
        heartbeat_window_s=3600,
    )
    general = _general(steady)
    crowded = 0  # ACCEPTED con used + latido > general
    with _open(db, spec, 2, policy=steady) as store:
        for minute in range(400):
            beat = feed.make("device.heartbeat", at=T0 + timedelta(minutes=minute))
            assert store.receive(beat).status == ACCEPTED
            store.process_inbox()
            state = store.budget()
            assert state.used_bytes < general
            if state.used_bytes + size(beat) > general:
                crowded += 1
            assert state.degraded is False
        assert crowded >= 1
        assert store.compactions() != []
        assert store.budget().refused == 1


@pytest.mark.parametrize(
    ("entering", "erases"),
    [("equal", True), ("one_byte_smaller", False), ("flood_tamper", True)],
)
def test_entry_erases_its_own_limit_by_size(
    db: Path, spec: SimpleNamespace, entering: str, erases: bool
) -> None:
    """C2b, en su propio límite (V9-04, A10 y A11): el latido guardado se borra con un latido
    del mismo tamaño o con un `ACCEPTED` de `flood` más grande (un `tamper.detected` externo,
    S-21), pero no con un latido 1 B más chico. Los latidos del inbox llenan el espacio; el
    que entra lo hace porque la admisión compacta, y después el cálculo solo marcaría."""
    feed = Feed(spec)
    beats = [feed.make("device.heartbeat", at=T0 + timedelta(minutes=m)) for m in range(3)]
    stored = beats[2]
    if entering == "flood_tamper":
        event = long_tamper(Feed(spec, LONG_DEVICE, first_n=70_000))
    else:
        uptime = 3600 if entering == "equal" else 360
        event = feed.make("device.heartbeat", heartbeat_payload(uptime), at=T0)
    expected_size = {"equal": size(stored), "one_byte_smaller": size(stored) - 1}
    if entering in expected_size:
        assert size(event) == expected_size[entering]
    else:
        assert size(event) > size(stored)
    general = 1100
    policy = _policy(general)
    assert size(beats[0]) + size(beats[1]) <= general < size(beats[0]) + 2 * size(stored)
    after = ONE_BEAT_ROWS + size(event)
    assert after < general < after + size(stored)
    with _open(db, spec, 1, policy=policy) as store:
        assert [r.status for r in store.receive_many(beats[:2])] == [ACCEPTED, ACCEPTED]
        assert store.receive(stored).status == REFUSED
        store.process_inbox()
        _assert_saturated(store, policy)
        assert store.receive(event).status == ACCEPTED  # la admisión compacta
        assert [r.heartbeats for r in store.compactions()] == [2]
        assert store.budget().used_bytes == after
        if erases:
            _assert_not_degraded(store, policy)
        else:
            _assert_saturated(store, policy)


def test_aggregated_tamper_erases_by_its_rows_not_its_json(db: Path, spec: SimpleNamespace) -> None:
    """C2b "por el tamaño de esas filas" (V9-04, A7): un `tamper.detected` externo de un
    dispositivo nuevo, más grande que el latido guardado, no cabe uno a uno y va
    `AGGREGATED` cobrando 64 B. Borra por 64 B, no por su JSON: el latido sigue guardado."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    beat = feed.make("device.heartbeat")
    tamper = long_tamper(Feed(spec, LONG_DEVICE, first_n=70_000))
    assert size(tamper) >= size(beat)
    hole = 200
    policy = _policy(size(fill) + hole)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(fill)
        assert store.receive(beat).status == REFUSED
        _assert_saturated(store, policy)
        flood_before = store.budget().by_class["flood"]
        assert store.receive(tamper).status == AGGREGATED
        assert store.budget().by_class["flood"] == flood_before + ROW_BYTES
        assert store.budget().used_bytes == size(fill) + ROW_BYTES
        _assert_saturated(store, policy, open_aggregates=True)  # AMBIGÜEDAD S-05
        retry = feed.make("device.heartbeat")
        assert store.receive(retry).status == REFUSED


@pytest.mark.parametrize(
    ("entering_kind", "reserve", "erased"),
    [
        ("own_heartbeat", 50, False),
        ("external_tamper", 50, False),
        ("own_heartbeat", 200, True),  # el pánico cabe después: no marca (calculado)
        ("external_tamper", 200, True),
    ],
    ids=[
        "own_heartbeat-small_reserve",
        "external_tamper-small_reserve",
        "own_heartbeat-room_left",
        "external_tamper-room_left",
    ],
)
def test_general_entry_erases_a_p0_refusal_only_if_it_still_fits(
    db: Path, spec: SimpleNamespace, entering_kind: str, reserve: int, erased: bool
) -> None:
    """V9-01, variante de un solo evento. Los latidos del inbox llenan el espacio y un
    `panic.pressed` sale `REFUSED`. Entra, porque la admisión compacta, un evento del general
    más grande que el pánico: un latido propio o un `tamper.detected` externo. Las dos
    reservas (50 y 200 B) son más chicas que el pánico, así que con la regla de la ronda 11
    ninguna borra (C2b). Con 50 B el pánico no cabe después de la entrada: sigue saturado y
    un reintento sale `REFUSED`. Con 200 B cabe: el cálculo no marca (`erased` se lee
    "cabe después", el nombre viene de la ronda 10) y el reintento entra. El caso del
    espacio que se llena después lo prueba
    `test_external_tampers_fill_the_room_of_a_p0_refusal_that_still_fitted`."""
    feed = Feed(spec)
    beats = [feed.make("device.heartbeat", at=T0 + timedelta(minutes=m)) for m in range(2)]
    panic = feed.make("panic.pressed")
    if entering_kind == "external_tamper":
        event = long_tamper(Feed(spec, LONG_DEVICE, first_n=70_000))
    else:
        event = feed.make("device.heartbeat", at=T0 + timedelta(minutes=2))
    assert size(event) >= size(panic)
    in_inbox = sum(size(e) for e in beats)
    general = in_inbox + 50
    policy = _policy(general, p0_reserve=reserve)
    critical_limit = _limit(policy, "panic.pressed")
    assert reserve < size(panic)
    assert in_inbox + size(panic) > critical_limit  # el pánico no cabe
    after = ONE_BEAT_ROWS + size(event)
    assert in_inbox + size(event) > general  # el evento entra solo porque la admisión compacta
    assert after <= general
    assert (after + size(panic) <= critical_limit) is erased
    with _open(db, spec, 1, policy=policy) as store:
        assert [r.status for r in store.receive_many(beats)] == [ACCEPTED, ACCEPTED]
        assert store.receive(panic).status == REFUSED
        store.process_inbox()
        _assert_saturated(store, policy)
        assert store.receive(event).status == ACCEPTED
        assert [r.heartbeats for r in store.compactions()] == [2]
        assert store.budget().used_bytes == after
        if erased:
            _assert_not_degraded(store, policy)
        else:
            _assert_saturated(store, policy)
        retry = feed.make("panic.pressed")
        assert store.receive(retry).status == (ACCEPTED if erased else REFUSED)


@pytest.mark.parametrize("reserve", [0, 100], ids=["no_reserve", "reserve_100"])
def test_external_tampers_fill_the_room_of_a_p0_refusal_that_still_fitted(
    db: Path, spec: SimpleNamespace, reserve: int
) -> None:
    """V9-01 según el verificador 10: el primer `tamper.detected` externo entra cuando la
    compactación dejó mucho lugar y el pánico rechazado todavía cabía después de la entrada.
    Los siguientes, de sensores nuevos, llenan el espacio general hasta que el pánico ya no
    cabe. Con una reserva P0 más chica que el pánico, la reserva no alcanza para él (C2b),
    así que el primer tamper no lo borró: `degraded` no queda en `False` y el reintento del
    pánico sale `REFUSED`."""
    feed = Feed(spec)
    beats = [feed.make("device.heartbeat", at=T0 + timedelta(minutes=m)) for m in range(4)]
    panic = feed.make("panic.pressed")
    attacker = Feed(spec, LONG_DEVICE, first_n=70_000)
    tampers = [
        attacker.make(
            "tamper.detected",
            {"sensor_id": LONG_SENSOR[:-1] + str(i), "kind": "camera_occluded"},
        )
        for i in range(3)
    ]
    assert len({t.payload["sensor_id"] for t in tampers}) == 3
    in_inbox = sum(size(e) for e in beats)
    general = in_inbox + 50
    policy = _policy(general, p0_reserve=reserve)
    critical_limit = _limit(policy, "panic.pressed")
    assert reserve < size(panic)
    assert in_inbox + size(panic) > critical_limit
    first_after = ONE_BEAT_ROWS + size(tampers[0])
    assert in_inbox + size(tampers[0]) > general  # entra solo porque la admisión compacta
    assert first_after + size(panic) <= critical_limit  # el pánico cabía después del primero
    final = ONE_BEAT_ROWS + sum(size(t) for t in tampers)
    assert final < general < final + size(panic) - reserve + 1  # al final ya no cabe
    with _open(db, spec, 1, policy=policy) as store:
        assert [r.status for r in store.receive_many(beats)] == [ACCEPTED] * 4
        assert store.receive(panic).status == REFUSED
        store.process_inbox()
        _assert_saturated(store, policy)
        assert store.receive(tampers[0]).status == ACCEPTED
        assert [r.heartbeats for r in store.compactions()] == [4]
        assert store.budget().used_bytes == first_after
        assert store.budget().degraded is False  # el pánico cabe hoy (cálculo)
        for tamper in tampers[1:]:
            assert store.receive(tamper).status == ACCEPTED
        assert store.budget().used_bytes == final
        assert final + size(panic) > critical_limit
        _assert_saturated(store, policy)
        retry = feed.make("panic.pressed")
        assert store.receive(retry).status == REFUSED
        _assert_saturated(store, policy)


@pytest.mark.parametrize(
    ("pair", "gap_minus"),
    [
        ("general_to_critical", 0),
        ("general_to_critical", 1),
        ("general_to_protected", 0),
        ("general_to_protected", 1),
        ("protected_to_critical", 0),  # S-24
        ("protected_to_critical", 1),
    ],
    ids=[
        "general_to_critical-exact",
        "general_to_critical-one_byte_short",
        "general_to_protected-exact",
        "general_to_protected-one_byte_short",
        "protected_to_critical-exact",
        "protected_to_critical-one_byte_short",
    ],
)
def test_upward_erase_needs_the_reserve_between_the_limits(
    db: Path, spec: SimpleNamespace, pair: str, gap_minus: int
) -> None:
    """C2b "en un límite más alto se borra solo si `limit(propio) + tamaño ≤ limit(alto)`",
    en el borde: con la reserva entre los dos límites exactamente igual al rechazo guardado
    se borra; con 1 B menos, no. El rechazo se guarda con un presupuesto chico; el evento
    entra con un presupuesto amplio que fija la reserva del caso; un presupuesto de prueba al
    reabrir (lo borrado no vuelve, S-22) muestra si quedó guardado."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    stored_type = "config.applied" if pair == "general_to_protected" else "panic.pressed"
    stored = feed.make(stored_type)
    entering_type = (
        "maintenance.window_opened" if pair == "protected_to_critical" else ("device.heartbeat")
    )
    entering = feed.make(entering_type)
    assert size(entering) >= size(stored)
    start = _policy(size(fill) + 10, p0_reserve=100, critical=50)
    with _open(db, spec, 1, policy=start) as store:
        store.receive(fill)
        assert store.receive(stored).status == REFUSED
        _assert_saturated(store, start)
    gap = size(stored) - gap_minus
    general = size(fill) + 2000
    if pair == "general_to_critical":
        mid = _policy(general, p0_reserve=gap, critical=0)  # critical = total = general + gap
        own, high = "device.heartbeat", "panic.pressed"
    elif pair == "general_to_protected":
        mid = _policy(general, p0_reserve=gap + 100, critical=100)
        own, high = "device.heartbeat", "config.applied"
    else:
        mid = _policy(general, p0_reserve=gap + 1000, critical=gap)
        own, high = "maintenance.window_opened", "panic.pressed"
    assert _limit(mid, high) - _limit(mid, own) == gap
    with _open(db, spec, 2, policy=mid) as store:
        assert store.receive(entering).status == ACCEPTED
        assert store.budget().degraded is False  # con este presupuesto todo cabe
    used = size(fill) + size(entering)
    probe = RetentionPolicy(total_bytes=used + 10)  # sin reservas: el guardado no cabría
    assert used + size(stored) > _limit(probe, stored_type)
    with _open(db, spec, 3, policy=probe) as store:
        assert store.budget().used_bytes == used
        assert store.budget().used_bytes < _general(probe)
        assert store.budget().degraded is (gap_minus == 1)


def test_entries_without_a_budget_erase_nothing(db: Path, spec: SimpleNamespace) -> None:
    """V9-02 (C2b "sin presupuesto entrar no borra nada"): un latido sale `REFUSED`; sin
    presupuesto entra un latido del mismo tamaño y se compacta. Al volver al presupuesto
    chico, lo guardado sigue y marca; un reintento sale `REFUSED`."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    beat = feed.make("device.heartbeat")
    other = Feed(spec, "sim-device-02", first_n=50_000).make("device.heartbeat")
    assert size(other) >= size(beat)
    tight = _policy(size(fill) + 300)
    with _open(db, spec, 1, policy=tight) as store:
        store.receive(fill)
        assert store.receive(beat).status == REFUSED
        _assert_saturated(store, tight)
    with _open(db, spec, 2, policy=RetentionPolicy()) as store:
        assert store.budget().degraded is False  # C5: sin presupuesto nunca está saturado
        assert store.receive(other).status == ACCEPTED
        store.process_inbox()
        assert store.compact_heartbeats() == 1
        assert store.budget().degraded is False
    with _open(db, spec, 3, policy=tight) as store:
        assert store.budget().used_bytes == size(fill) + ONE_BEAT_ROWS
        _assert_saturated(store, tight)
        retry = feed.make("device.heartbeat")
        assert store.receive(retry).status == REFUSED


# ---------------------------------------------------------------------------
# C3: ningún evento que entra lo apaga solo
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("big_first", [True, False], ids=["refused_then_accepted", "reverse"])
def test_no_order_inside_a_batch_clears_it(
    db: Path, spec: SimpleNamespace, big_first: bool
) -> None:
    """C3: en un `receive_many`, el evento chico que entra después del rechazo no apaga la
    marca, porque no deja lugar para el grande."""
    feed = Feed(spec)
    big = feed.make("device.heartbeat")
    small = feed.make("ignition.changed")
    hole = size(small) + 1
    assert hole < size(big)
    policy = _policy(hole)
    batch = [big, small] if big_first else [small, big]
    expected = [REFUSED, ACCEPTED] if big_first else [ACCEPTED, REFUSED]
    with _open(db, spec, 1, policy=policy) as store:
        assert [r.status for r in store.receive_many(batch)] == expected
        assert store.budget().used_bytes == size(small)
        _assert_saturated(store, policy)


@pytest.mark.parametrize(
    ("entering_type", "refused_type", "p0_reserve"),
    [
        ("ignition.changed", "device.heartbeat", P0_RESERVE),  # context
        ("device.heartbeat", "incident.action", 0),  # telemetry
        ("identity.failed", "device.heartbeat", P0_RESERVE),  # flood, ACCEPTED (bajo N)
    ],
    ids=["context", "telemetry", "flood"],
)
def test_accepted_into_the_general_space_does_not_clear_it(
    db: Path, spec: SimpleNamespace, entering_type: str, refused_type: str, p0_reserve: int
) -> None:
    """C3: un `ACCEPTED` del espacio general ocupa lugar; no lo deja para el rechazado."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    big = feed.make(refused_type)
    entering = feed.make(entering_type)
    hole = size(entering) + 1
    assert hole < size(big)
    policy = _policy(size(fill) + hole, p0_reserve=p0_reserve)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(fill)
        assert store.receive(big).status == REFUSED
        _assert_saturated(store, policy)
        assert store.receive(entering).status == ACCEPTED
        assert retention.retention_class_of(entering_type) in {
            RetentionClass.FLOOD,
            RetentionClass.CONTEXT,
            RetentionClass.TELEMETRY,
        }
        assert store.budget().used_bytes == size(fill) + size(entering)
        _assert_saturated(store, policy)


def test_aggregates_that_open_and_merge_ranges_do_not_clear_it(
    db: Path, spec: SimpleNamespace
) -> None:
    """V6-01 (C3): un emisor externo de `identity.failed` alterna agregados que abren un
    rango (+64 B) y lo funden (-64 B). Ninguno libera espacio para el latido rechazado, así
    que la marca sigue en `True` en cada paso, y los latidos siguen `REFUSED`."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    beat = feed.make("device.heartbeat")
    attacker = Feed(spec, NEWCOMER, first_n=90_000)
    flood = [attacker.make("identity.failed") for _ in range(9)]  # secuencias 0..8
    hole = 3 * ROW_BYTES + 8
    assert hole < min(size(e) for e in flood)  # no cabe uno a uno: va AGGREGATED
    assert hole < size(beat)
    policy = _policy(size(fill) + hole)
    # 0: dispositivo nuevo (+64); luego 2k abre un rango (+64) y 2k-1 lo funde (-64).
    order = [flood[0]]
    for k in range(1, 5):
        order += [flood[2 * k], flood[2 * k - 1]]
    expected_rows = [1] + [2, 1] * 4
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(fill)
        assert store.receive(beat).status == REFUSED
        _assert_saturated(store, policy)
        flood_base = store.budget().by_class["flood"]
        for event, rows in zip(order, expected_rows, strict=True):
            assert store.receive(event).status == AGGREGATED
            assert store.budget().by_class["flood"] == flood_base + rows * ROW_BYTES
            assert store.budget().used_bytes == size(fill) + rows * ROW_BYTES
            _assert_saturated(store, policy, open_aggregates=True)  # AMBIGÜEDAD S-05
        retry = feed.make("device.heartbeat")
        assert store.receive(retry).status == REFUSED
        _assert_saturated(store, policy, open_aggregates=True)


def test_own_small_refusal_does_not_cover_the_heartbeat_refusal(
    db: Path, spec: SimpleNamespace
) -> None:
    """V7-01 (C2, C3): en cada ciclo el emisor externo abre un rango (+64 B), provoca un
    `REFUSED` propio de 64 B (otro rango que no cabe) y funde dos rangos (-64 B). Lo usado
    vuelve a la base y su rechazo de 64 B no reemplaza al del latido, que sigue sin caber:
    la marca sigue en `True` en cada paso y los latidos siguen `REFUSED`."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    beat = feed.make("device.heartbeat")
    attacker = Feed(spec, NEWCOMER, first_n=90_000)
    hole = 2 * ROW_BYTES + 36  # tras la fila del dispositivo quedan 100 B; tras abrir, 36
    policy = _policy(size(fill) + hole)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(fill)
        assert store.receive(beat).status == REFUSED
        _assert_saturated(store, policy)
        first = attacker.at_sequence(0)
        assert size(first) > hole  # no cabe uno a uno: va por la agregación
        assert store.receive(first).status == AGGREGATED  # dispositivo nuevo: +64
        base = size(fill) + ROW_BYTES
        assert store.budget().used_bytes == base
        refused = store.budget().refused
        for k in range(5):
            opener = attacker.at_sequence(2 * k + 2)
            own_refusal = attacker.at_sequence(2 * k + 4)
            merger = attacker.at_sequence(2 * k + 1)
            assert store.receive(opener).status == AGGREGATED
            assert store.budget().used_bytes == base + ROW_BYTES
            _assert_saturated(store, policy, open_aggregates=True)  # AMBIGÜEDAD S-05
            assert store.receive(own_refusal).status == REFUSED  # sus 64 B no caben
            assert store.budget().used_bytes == base + ROW_BYTES
            _assert_saturated(store, policy, open_aggregates=True)
            assert store.receive(merger).status == AGGREGATED
            assert store.budget().used_bytes == base  # el hueco vuelve a 100 B ≥ 64
            _assert_saturated(store, policy, open_aggregates=True)
            retry = feed.make("device.heartbeat")
            assert store.receive(retry).status == REFUSED
            _assert_saturated(store, policy, open_aggregates=True)
        assert store.budget().refused == refused + 10


def test_aggregate_without_new_rows_does_not_clear_it(db: Path, spec: SimpleNamespace) -> None:
    """C3: un `AGGREGATED` que no cobra filas tampoco deja lugar."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    big = feed.make("camera.person_detected")
    same_device = feed.make("identity.failed")  # dispositivo conocido, primer rango: 0 B
    hole = ROW_BYTES + 36
    assert hole < size(same_device)
    policy = _policy(size(fill) + hole)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(fill)
        assert store.receive(big).status == REFUSED
        flood_before = store.budget().by_class["flood"]
        assert store.receive(same_device).status == AGGREGATED
        assert store.budget().by_class["flood"] == flood_before
        assert store.budget().used_bytes == size(fill)
        _assert_saturated(store, policy, open_aggregates=True)


def test_duplicate_and_process_inbox_do_not_clear_degraded(db: Path, spec: SimpleNamespace) -> None:
    """C3: una re-entrega `DUPLICATE` y pasar el inbox al journal no liberan espacio."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    big = feed.make("device.heartbeat")
    policy = _policy(size(fill) + 10)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(fill)
        assert store.receive(big).status == REFUSED
        assert store.receive(fill).status == DUPLICATE
        _assert_saturated(store, policy)
        assert store.process_inbox() == 1
        _assert_saturated(store, policy)


# ---------------------------------------------------------------------------
# C3: se apaga cuando el espacio deja lugar
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("short", [0, 1], ids=["room_left", "one_byte_short"])
def test_compaction_that_makes_room_clears_it(db: Path, spec: SimpleNamespace, short: int) -> None:
    """C3 "al liberar con la compactación": se apaga exactamente cuando cabe el tamaño
    rechazado; si falta 1 B, sigue saturado."""
    feed = Feed(spec)
    beat = feed.make("device.heartbeat")
    big = feed.make("camera.person_detected")
    general = ONE_BEAT_ROWS + size(big) - short  # tras compactar, `big` cabe justo (o no)
    policy = _policy(general)
    assert size(beat) <= general < size(beat) + size(big)
    with _open(db, spec, 1, policy=policy) as store:
        assert store.receive(beat).status == ACCEPTED  # en el inbox: el rechazo no lo compacta
        assert store.receive(big).status == REFUSED
        assert store.compactions() == []
        _assert_saturated(store, policy)
        store.process_inbox()
        _assert_saturated(store, policy)
        assert store.compact_heartbeats() == 1
        assert store.budget().used_bytes == ONE_BEAT_ROWS
        assert store.budget().used_bytes + size(big) == general + short
        if short:
            _assert_saturated(store, policy)
            assert store.receive(big).status == REFUSED
        else:
            _assert_not_degraded(store, policy)
            # Y lo que antes no cabía ahora entra: la marca seguía el espacio.
            assert store.receive(big).status == ACCEPTED


@pytest.mark.parametrize("extra", [0, 1], ids=["still_short", "room_left"])
def test_bigger_budget_on_reopen_is_evaluated_with_the_new_limit(
    db: Path, spec: SimpleNamespace, extra: int
) -> None:
    """C3 "al subir el presupuesto" y C5 "al reabrir con otro presupuesto se evalúa con el
    límite nuevo". El rechazo guardado sigue valiendo: al volver al presupuesto viejo, el
    store vuelve a estar saturado."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    big = feed.make("device.heartbeat")
    small_policy = _policy(size(fill) + 10)
    # `still_short` sube el presupuesto pero falta 1 B; `room_left` deja lugar justo.
    bigger = _policy(size(fill) + size(big) - 1 + extra)
    with _open(db, spec, 1, policy=small_policy) as store:
        store.receive(fill)
        assert store.receive(big).status == REFUSED
        _assert_saturated(store, small_policy)
    with _open(db, spec, 2, policy=bigger) as store:
        assert store.budget().used_bytes == size(fill)
        if extra:
            _assert_not_degraded(store, bigger)
        else:
            _assert_saturated(store, bigger)
    with _open(db, spec, 3, policy=small_policy) as store:
        _assert_saturated(store, small_policy)


# ---------------------------------------------------------------------------
# C4: un rechazo de P0 se evalúa con el límite de su clase
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "p0_type", ["panic.pressed", "config.applied"], ids=["critical", "protected"]
)
def test_accepted_p0_does_not_clear_degraded(db: Path, spec: SimpleNamespace, p0_type: str) -> None:
    """El P0 entra aunque el store esté saturado, pero ocupa lugar: el latido rechazado
    sigue sin caber (C3)."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    big = feed.make("device.heartbeat")
    p0 = feed.make(p0_type)
    hole = size(p0) + 1
    assert hole < size(big)
    policy = _policy(size(fill) + hole)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(fill)
        assert store.receive(big).status == REFUSED
        _assert_saturated(store, policy)
        assert store.receive(p0).status == ACCEPTED
        assert store.budget().used_bytes == size(fill) + size(p0)
        _assert_saturated(store, policy)


@pytest.mark.parametrize(
    "p0_type", ["incident.action", "config.applied"], ids=["critical", "protected"]
)
def test_small_general_event_after_a_p0_refusal_does_not_clear_it(
    db: Path, spec: SimpleNamespace, p0_type: str
) -> None:
    """C4 "si después entra un evento chico del espacio general, eso no prueba que el P0
    quepa"."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    p0 = feed.make(p0_type)
    small = feed.make("ignition.changed")
    hole = size(small) + 1
    policy = _policy(size(fill) + hole, p0_reserve=100, critical=50)
    assert size(fill) + size(p0) > _limit(policy, p0_type)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(fill)
        assert store.receive(p0).status == REFUSED
        _assert_saturated(store, policy)
        assert store.receive(small).status == ACCEPTED
        assert store.budget().used_bytes == size(fill) + size(small)
        _assert_saturated(store, policy)


@pytest.mark.parametrize(
    "p0_type", ["incident.action", "config.applied"], ids=["critical", "protected"]
)
def test_p0_refusal_is_evaluated_with_its_class_limit(
    db: Path, spec: SimpleNamespace, p0_type: str
) -> None:
    """C4: tras compactar, el P0 rechazado cabría en el límite de su clase pero no en el
    general. Evaluado con su clase, la marca se apaga."""
    feed = Feed(spec)
    pending_beat = feed.make("device.heartbeat")
    p0 = feed.make(p0_type)
    reserve, critical = 100, 50
    margin = reserve - (0 if p0_type == "incident.action" else critical)  # límite - general
    # Tras compactar quedan 4 filas; el P0 cabe con su límite y no con el general.
    general = ONE_BEAT_ROWS + size(p0) - margin // 2
    policy = _policy(general, p0_reserve=reserve, critical=critical)
    limit = _limit(policy, p0_type)
    assert limit == general + margin
    assert size(pending_beat) + size(p0) > limit
    assert general < ONE_BEAT_ROWS + size(p0) <= limit
    with _open(db, spec, 1, policy=policy) as store:
        assert store.receive(pending_beat).status == ACCEPTED
        assert store.receive(p0).status == REFUSED
        _assert_saturated(store, policy)
        store.process_inbox()
        assert store.compact_heartbeats() == 1
        assert store.budget().used_bytes == ONE_BEAT_ROWS
        _assert_not_degraded(store, policy)


@pytest.mark.parametrize("p0_first", [True, False], ids=["p0_first", "general_first"])
def test_a_p0_refusal_does_not_overwrite_the_general_one(
    db: Path, spec: SimpleNamespace, p0_first: bool
) -> None:
    """C2 "un rechazo por límite": un latido (espacio general) y un `incident.action`
    (critical) rechazados se guardan por separado, en cualquier orden. Con presupuestos
    nuevos al reabrir (C5) se ve que cada uno sigue: si cabe solo uno, el otro marca."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    beat = feed.make("device.heartbeat")
    p0 = feed.make("incident.action")
    start = _policy(size(fill) + 10, p0_reserve=100, critical=50)
    with _open(db, spec, 1, policy=start) as store:
        store.receive(fill)
        order = [p0, beat] if p0_first else [beat, p0]
        assert [store.receive(e).status for e in order] == [REFUSED, REFUSED]
        _assert_saturated(store, start)
    # El P0 cabe en critical; al latido le falta 1 B en el general.
    p0_fits = _policy(size(fill) + size(beat) - 1, p0_reserve=100)
    assert size(fill) + size(p0) <= _limit(p0_fits, "incident.action")
    # El latido cabe justo en el general; al P0 le falta en critical.
    beat_fits = _policy(size(fill) + size(beat), p0_reserve=60)
    assert size(fill) + size(p0) > _limit(beat_fits, "incident.action")
    both_fit = _policy(size(fill) + size(beat), p0_reserve=100)
    assert size(fill) + size(p0) <= _limit(both_fit, "incident.action")
    with _open(db, spec, 2, policy=p0_fits) as store:
        _assert_saturated(store, p0_fits)
    with _open(db, spec, 3, policy=beat_fits) as store:
        _assert_saturated(store, beat_fits)
    with _open(db, spec, 4, policy=both_fit) as store:
        _assert_not_degraded(store, both_fit)


@pytest.mark.parametrize("critical_first", [True, False], ids=["critical_first", "protected_first"])
def test_protected_and_critical_refusals_are_kept_apart(
    db: Path, spec: SimpleNamespace, critical_first: bool
) -> None:
    """C2: `protected` y `critical` tienen un rechazo guardado cada uno."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    critical_event = feed.make("incident.action")
    protected_event = feed.make("config.applied")
    start = _policy(size(fill) + 10, p0_reserve=100, critical=50)
    with _open(db, spec, 1, policy=start) as store:
        store.receive(fill)
        first, second = (
            (critical_event, protected_event)
            if critical_first
            else (protected_event, critical_event)
        )
        assert store.receive(first).status == REFUSED
        assert store.receive(second).status == REFUSED
        _assert_saturated(store, start)

    def fits(policy: Any, event: GuardianEvent) -> bool:
        return size(fill) + size(event) <= _limit(policy, event.event_type)

    # Solo cabe el protected: total = fill + 500, critical_reserve = 10.
    only_protected = RetentionPolicy(
        total_bytes=size(fill) + 500, p0_reserve_bytes=100, critical_reserve_bytes=10
    )
    assert fits(only_protected, protected_event)
    assert not fits(only_protected, critical_event)
    # Solo cabe el critical: total = fill + 600, critical_reserve = 200.
    only_critical = RetentionPolicy(
        total_bytes=size(fill) + 600, p0_reserve_bytes=200, critical_reserve_bytes=200
    )
    assert fits(only_critical, critical_event)
    assert not fits(only_critical, protected_event)
    both = RetentionPolicy(
        total_bytes=size(fill) + 700, p0_reserve_bytes=100, critical_reserve_bytes=50
    )
    assert fits(both, critical_event)
    assert fits(both, protected_event)
    with _open(db, spec, 2, policy=only_protected) as store:
        _assert_saturated(store, only_protected)
    with _open(db, spec, 3, policy=only_critical) as store:
        _assert_saturated(store, only_critical)
    with _open(db, spec, 4, policy=both) as store:
        _assert_not_degraded(store, both)


# ---------------------------------------------------------------------------
# C5: se guarda en la base
# ---------------------------------------------------------------------------


def test_saturation_survives_reopen(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    fill = feed.make("door.opened")
    big = feed.make("device.heartbeat")
    small = feed.make("ignition.changed")
    hole = size(small) + 1
    policy = _policy(size(fill) + hole)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(fill)
        assert store.receive(big).status == REFUSED
        _assert_saturated(store, policy)
        before = _state_view(store.budget())
    with _open(db, spec, 2, policy=policy) as store:
        assert _state_view(store.budget()) == before
        _assert_saturated(store, policy)
    with _open(db, spec, 3, policy=policy) as store:
        _assert_saturated(store, policy)
        assert store.receive(small).status == ACCEPTED
        _assert_saturated(store, policy)  # C3: el evento chico no deja lugar
    with _open(db, spec, 4, policy=policy) as store:
        assert store.budget().used_bytes == size(fill) + size(small)
        _assert_saturated(store, policy)


def test_a_fresh_store_is_not_saturated_after_reopen(db: Path, spec: SimpleNamespace) -> None:
    feed = Feed(spec)
    fill = feed.make("door.opened")
    policy = _policy(size(fill) + 10)
    with _open(db, spec, 1, policy=policy) as store:
        assert store.receive(fill).status == ACCEPTED
        _assert_not_degraded(store, policy)
    with _open(db, spec, 2, policy=policy) as store:
        _assert_not_degraded(store, policy)


def test_without_a_budget_it_is_never_saturated(db: Path, spec: SimpleNamespace) -> None:
    """C5 "sin presupuesto (`total_bytes=None`) nunca está saturado". Lo guardado sigue en
    la base: al volver al presupuesto chico, vuelve a marcar (AMBIGÜEDAD S-16)."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    big = feed.make("device.heartbeat")
    policy = _policy(size(fill) + 10)
    with _open(db, spec, 1, policy=policy) as store:
        store.receive(fill)
        assert store.receive(big).status == REFUSED
        _assert_saturated(store, policy)
    unbounded = RetentionPolicy()
    assert unbounded.total_bytes is None
    with _open(db, spec, 2, policy=unbounded) as store:
        assert store.budget().degraded is False
    with _open(db, spec, 3, policy=policy) as store:
        _assert_saturated(store, policy)


# ---------------------------------------------------------------------------
# C7: un rechazo más grande que todo el espacio de su límite
# ---------------------------------------------------------------------------


def test_refusal_bigger_than_the_whole_limit_marks_while_the_budget_is_short(
    db: Path, spec: SimpleNamespace
) -> None:
    """C7: con el store vacío, un latido más grande que todo el espacio general deja
    `degraded` en `True` aunque entre otra cosa, aunque se reabra con un presupuesto mayor
    que todavía no alcanza y aunque se rechace después algo más chico (que no lo reemplaza,
    C2). Deja de marcar cuando el presupuesto alcanza para el latido, y se borra cuando entra
    uno de ese tamaño o más (C2b, V12-01)."""
    feed = Feed(spec)
    huge = feed.make("device.heartbeat")
    small = feed.make("ignition.changed")
    door = feed.make("door.opened")
    policy = _policy(size(huge) - 1)
    assert size(small) <= _general(policy) < size(small) + size(door)
    with _open(db, spec, 1, policy=policy) as store:
        assert store.budget().used_bytes == 0
        assert store.receive(huge).status == REFUSED
        _assert_saturated(store, policy)
        assert store.receive(small).status == ACCEPTED
        _assert_saturated(store, policy)
    room_for_door = _policy(size(small) + size(door))
    assert size(small) + size(huge) > _general(room_for_door)
    with _open(db, spec, 2, policy=room_for_door) as store:
        assert store.budget().used_bytes == size(small)
        _assert_saturated(store, room_for_door)
    with _open(db, spec, 3, policy=policy) as store:
        assert store.receive(door).status == REFUSED  # más chico: no reemplaza al latido
        _assert_saturated(store, policy)
    with _open(db, spec, 4, policy=room_for_door) as store:
        # Cabría la puerta, pero lo guardado es el latido, que sigue sin caber.
        assert store.budget().used_bytes + size(door) == _general(room_for_door)
        _assert_saturated(store, room_for_door)
    room_for_huge = _policy(size(small) + size(huge))
    with _open(db, spec, 5, policy=room_for_huge) as store:
        assert store.budget().used_bytes + size(huge) == _general(room_for_huge)
        _assert_not_degraded(store, room_for_huge)
        # C7 "o hasta que entre uno de ese tamaño o más": entra un latido del mismo tamaño.
        same = feed.make("device.heartbeat")
        assert size(same) == size(huge)
        assert store.receive(same).status == ACCEPTED
    # Borrado (C2b): con un presupuesto chico de nuevo, el latido viejo ya no marca.
    used = size(small) + size(same)
    after = _policy(used + 10)
    with _open(db, spec, 6, policy=after) as store:
        assert store.budget().used_bytes == used
        _assert_not_degraded(store, after)


# ---------------------------------------------------------------------------
# C6: solo cambia `degraded`
# ---------------------------------------------------------------------------


def test_saturation_does_not_change_what_is_stored_or_refused(
    db: Path, spec: SimpleNamespace
) -> None:
    """Saturado, lo que cabe entra igual, lo que no cabe se rechaza igual, y un `REFUSED`
    no cambia nada del presupuesto salvo `refused`. Tampoco compacta de más: el latido del
    inbox no se toca (solo se compactan los del journal)."""
    feed = Feed(spec)
    pending_beat = feed.make("device.heartbeat")  # queda en el inbox
    big = feed.make("camera.person_detected")
    p0 = feed.make("panic.pressed")
    policy = _policy(size(pending_beat) + 10)
    with _open(db, spec, 1, policy=policy) as store:
        assert store.receive(pending_beat).status == ACCEPTED
        assert store.receive(big).status == REFUSED
        _assert_saturated(store, policy)
        saturated = _state_view(store.budget())
        # Otro rechazo: solo sube `refused`.
        again = feed.make("camera.person_detected")
        assert store.receive(again).status == REFUSED
        view = _state_view(store.budget())
        assert view[:3] == saturated[:3]
        assert view[3] == saturated[3] + 1
        assert view[4] == saturated[4]
        # Un P0 que cabe en su límite entra aunque el store esté saturado.
        assert store.receive(p0).status == ACCEPTED
        assert store.compactions() == []
        assert store.inbox_pending() == 2
        assert store.process_inbox() == 2
        assert [e.event_id for e in store.replay()] == [pending_beat.event_id, p0.event_id]
        assert store.budget().used_bytes == size(pending_beat) + size(p0)
        assert store.budget().refused == 2


def test_saturated_store_accepts_what_fits_like_any_other(db: Path, spec: SimpleNamespace) -> None:
    """C6: dos stores con el mismo contenido guardado, uno saturado y otro no, aceptan y
    rechazan lo mismo y terminan con el mismo presupuesto (salvo `degraded`)."""
    feed = Feed(spec)
    fill = feed.make("door.opened")
    big = feed.make("device.heartbeat")
    follow = [
        feed.make("camera.person_detected"),  # no cabe
        feed.make("ignition.changed"),  # cabe
        feed.make("device.heartbeat"),  # ya no cabe
    ]
    hole = size(follow[1]) + 1
    assert size(follow[0]) > hole
    policy = _policy(size(fill) + hole)
    results = []
    for name, refuse_first in (("saturated.db", True), ("clean.db", False)):
        with _open(db.with_name(name), spec, 1, policy=policy) as store:
            store.receive(fill)
            if refuse_first:
                assert store.receive(big).status == REFUSED
                _assert_saturated(store, policy)
            else:
                _assert_not_degraded(store, policy)
            statuses = [store.receive(e).status for e in follow]
            state = store.budget()
            store.process_inbox()
            stored = [serialize_event(e) for e in store.replay()]
            results.append((statuses, state.used_bytes, dict(state.by_class), stored))
            # Tras el último REFUSED los dos quedan saturados.
            _assert_saturated(store, policy)
    assert results[0] == results[1]
    assert results[0][0] == [REFUSED, ACCEPTED, REFUSED]
