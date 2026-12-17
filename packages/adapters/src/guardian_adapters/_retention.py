"""Presupuesto, agregación de inundaciones y compactación de latidos (ADR-0012, T25).

Funciones sobre la conexión del store, siempre dentro de la transacción que él abrió: lo
que cuentan y lo que guardan se confirma o se descarta junto con el evento que llega. No
importa ``sqlite3`` (import-linter): recibe la conexión ya abierta.

- **Presupuesto.** Lo usado son bytes de JSON canónico, por clase, en la tabla ``usage``.
  Un evento de clase ``c`` entra si ``usado + tamaño <= policy.limit(c)``. Antes de
  rechazar, se compactan los latidos.
- **Agregación.** ``identity.failed`` y ``tamper.detected`` guardan los primeros N por
  ``(tipo, motivo)`` y ventana; los siguientes solo suben el contador de la ventana. Al
  cerrar la ventana queda **un** resumen (schema 1.1) en el inbox, con el sobre del
  primer agregado (su ``device_id`` y su ``sequence``, que quedaron libres en el journal).
- **Compactación.** La fila del latido se borra del journal; queda un tramo en
  ``journal_gaps`` con la cadena al final del tramo y un rango por dispositivo en
  ``compacted_ranges`` (ADR-0014 §11). Su conteo y sus estados quedan en
  ``heartbeat_summaries``. Residual sin clave (ADV-0005-51, R23): un tramo forjado puede
  borrar cualquier fila.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any, Protocol, cast
from uuid import UUID, uuid5

from guardian_adapters import _outbox
from guardian_contracts import ContractViolation, GuardianEvent, parse_event, serialize_event
from guardian_domain.clock import format_utc
from guardian_domain.retention import FLOOD_REASON_FIELD, RetentionClass, RetentionPolicy

__all__ = [
    "AGGREGATED_RECEIPTS",
    "ANOMALIES_BUCKET",
    "BudgetState",
    "Compaction",
    "FloodWindow",
    "HeartbeatSummary",
]

# Recibos de agregados que se guardan para deduplicar re-entregas (más que la cola de
# ingest y que lo que una fuente reenvía tras un crash). Uno más viejo es ``CONFLICT``.
AGGREGATED_RECEIPTS = 4096
# Fase 1: la época del dispositivo es 0 hasta que llegue el aprovisionamiento (ADR-0011).
DEVICE_EPOCH = 0
ANOMALIES_BUCKET = "anomalies"
# Filas que deja la compactación (resúmenes de latidos, tramos, rangos compactados y el
# registro de cada llamada): cuestan ``ROW_COST`` cada una, así la compactación no hace
# crecer la base fuera del presupuesto (revisión externa del PR #5, CX-02).
COMPACTION_BUCKET = "compaction"
SUMMARY_VERSION = "1.1"
_TOTAL_AGGREGATED = "aggregated"
_TOTAL_REFUSED = "refused"
# Por límite, el tamaño del ``REFUSED`` más grande que todavía no cabe, en ``totals``
# (V3-01, V7-01). No es un contador.
_REFUSED_BYTES = "refused_bytes_{}"
_TOTAL_RANGES_DROPPED = "ranges_dropped"
_HEARTBEAT = "device.heartbeat"
_STATE_FIELDS = ("security_state", "connectivity_state", "power_state", "health_state")
# Espacio de nombres del ``event_id`` del resumen: determinista a partir del primer agregado.
_SUMMARY_NAMESPACE = UUID("6b0e7a52-1f8e-4c1a-9d3b-2a7c5e4f1b90")
# Sensores distintos que un resumen de ``tamper.detected`` nombra (ADV-0005-55).
SENSOR_CAP = 32
# Costo lógico de una fila nueva de ``devices`` creada por un agregado: con ``device_id``
# inventados esa tabla crecería con cada ACK, así que entra al presupuesto (ADV-0005-53).
ROW_COST = 64
# Rangos de secuencias agregadas por dispositivo; al tope se descarta el más viejo
# (ADV-0005-53, 14 y 15).
RANGE_CAP = 256
GENESIS = "0" * 64
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICRO = timedelta(microseconds=1)
_SECOND_US = 1_000_000

_SQL_USED = "SELECT coalesce(sum(bytes), 0) FROM usage"
_SQL_USAGE = "SELECT bucket, bytes FROM usage"
_SQL_ADD_USAGE = (
    "INSERT INTO usage (bucket, bytes) VALUES (?, ?) "
    "ON CONFLICT (bucket) DO UPDATE SET bytes = bytes + excluded.bytes"
)
_SQL_FREE_USAGE = "UPDATE usage SET bytes = bytes - ? WHERE bucket = ?"
_SQL_TOTAL = "SELECT coalesce(max(value), 0) FROM totals WHERE name = ?"
_SQL_ADD_TOTAL = (
    "INSERT INTO totals (name, value) VALUES (?, 1) "
    "ON CONFLICT (name) DO UPDATE SET value = value + 1"
)
_SQL_SET_TOTAL = (
    "INSERT INTO totals (name, value) VALUES (?, ?) "
    "ON CONFLICT (name) DO UPDATE SET value = excluded.value"
)
_SQL_WINDOWS = (
    "SELECT event_type, reason, started_us, window_s, stored, aggregated, first_raw, "
    "first_occurred_us, last_occurred_us, sensors, other_sensor_events, blocked, "
    "stored_sensors FROM flood_windows ORDER BY event_type, reason"
)
_SQL_SENSORS = (
    "SELECT sensors, other_sensor_events FROM flood_windows WHERE event_type = ? AND reason = ?"
)
_SQL_SET_SENSORS = (
    "UPDATE flood_windows SET sensors = ?, other_sensor_events = ? "
    "WHERE event_type = ? AND reason = ?"
)
_SQL_STORED_SENSORS = "SELECT stored_sensors FROM flood_windows WHERE event_type = ? AND reason = ?"
_SQL_SET_STORED_SENSORS = (
    "UPDATE flood_windows SET stored_sensors = ? WHERE event_type = ? AND reason = ?"
)
_SQL_BLOCK_WINDOW = "UPDATE flood_windows SET blocked = 1 WHERE event_type = ? AND reason = ?"
_SQL_QUOTA = (
    "SELECT started_us, window_s, stored, stored_sensors FROM flood_quota "
    "WHERE event_type = ? AND reason = ?"
)
_SQL_KEEP_QUOTA = (
    "INSERT OR REPLACE INTO flood_quota "
    "(event_type, reason, started_us, window_s, stored, stored_sensors) VALUES (?, ?, ?, ?, ?, ?)"
)
_SQL_DROP_QUOTA = "DELETE FROM flood_quota WHERE event_type = ? AND reason = ?"
_SQL_FIRST_BOOT = "SELECT boot_id FROM boots ORDER BY ordinal LIMIT 1"
_SQL_ID_TAKEN = (
    "SELECT 1 FROM inbox WHERE event_id = ? UNION ALL SELECT 1 FROM journal WHERE event_id = ? "
    "UNION ALL SELECT 1 FROM aggregated_receipts WHERE event_id = ?"
)
_SQL_DROP_OLDEST_RANGE = (
    "DELETE FROM aggregated_ranges WHERE device_id = ? AND device_epoch = ? AND low = "
    "(SELECT min(low) FROM aggregated_ranges WHERE device_id = ? AND device_epoch = ?)"
)
_SQL_COUNT_RANGES = (
    "SELECT count(*) FROM aggregated_ranges WHERE device_id = ? AND device_epoch = ?"
)
_SQL_DEVICE_KNOWN = "SELECT 1 FROM devices WHERE device_id = ? AND device_epoch = ?"
_SQL_WINDOW = "SELECT started_us, stored FROM flood_windows WHERE event_type = ? AND reason = ?"
_SQL_OPEN_WINDOW = (
    "INSERT INTO flood_windows "
    "(event_type, reason, started_us, window_s, stored, aggregated, stored_sensors) "
    "VALUES (?, ?, ?, ?, ?, 0, ?)"
)
_SQL_COUNT_STORED = (
    "UPDATE flood_windows SET stored = stored + 1 WHERE event_type = ? AND reason = ?"
)
_SQL_COUNT_AGGREGATED = (
    "UPDATE flood_windows SET aggregated = aggregated + 1, "
    "first_raw = coalesce(first_raw, ?), "
    "first_occurred_us = min(coalesce(first_occurred_us, ?), ?), "
    "last_occurred_us = max(coalesce(last_occurred_us, ?), ?) "
    "WHERE event_type = ? AND reason = ?"
)
_SQL_CLOSE_WINDOW = "DELETE FROM flood_windows WHERE event_type = ? AND reason = ?"
_SQL_INSERT_RECEIPT = (
    "INSERT INTO aggregated_receipts (event_id, device_id, device_epoch, sequence, raw_sha256) "
    "VALUES (?, ?, ?, ?, ?)"
)
_SQL_PRUNE_RECEIPTS = (
    "DELETE FROM aggregated_receipts WHERE id <= (SELECT max(id) FROM aggregated_receipts) - ?"
)
_SQL_RECEIPT_BY_ID = "SELECT raw_sha256 FROM aggregated_receipts WHERE event_id = ?"
_SQL_RECEIPT_BY_SEQUENCE = (
    "SELECT 1 FROM aggregated_receipts WHERE device_id = ? AND device_epoch = ? AND sequence = ?"
)
_SQL_RANGE_AT = (
    "SELECT high FROM aggregated_ranges WHERE device_id = ? AND device_epoch = ? AND low <= ? "
    "ORDER BY low DESC LIMIT 1"
)
_SQL_RANGE_BELOW = (
    "SELECT low FROM aggregated_ranges WHERE device_id = ? AND device_epoch = ? AND high = ?"
)
_SQL_RANGE_ABOVE = (
    "SELECT high FROM aggregated_ranges WHERE device_id = ? AND device_epoch = ? AND low = ?"
)
_SQL_DELETE_RANGE = (
    "DELETE FROM aggregated_ranges WHERE device_id = ? AND device_epoch = ? AND low = ?"
)
_SQL_INSERT_RANGE = (
    "INSERT INTO aggregated_ranges (device_id, device_epoch, low, high) VALUES (?, ?, ?, ?)"
)
_SQL_INSERT_SUMMARY = (
    "INSERT INTO inbox (event_id, device_id, device_epoch, sequence, raw, raw_sha256) "
    "VALUES (?, ?, ?, ?, ?, ?)"
)
_SQL_HEARTBEATS = (
    "SELECT position, device_epoch, raw, raw_sha256 FROM journal "
    "WHERE event_type = 'device.heartbeat' ORDER BY position"
)
_SQL_DELETE_ROW = "DELETE FROM journal WHERE position = ? RETURNING chain"
_SQL_HAS_OUTBOX = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'outbox'"
_SQL_KEPT_BEFORE = "SELECT coalesce(max(position), 0) FROM journal WHERE position < ?"
_SQL_GAP_AFTER = (
    "SELECT first_position FROM journal_gaps WHERE first_position > ? AND first_position < ?"
)
_SQL_EXTEND_GAP = (
    "UPDATE journal_gaps SET last_position = ?, heartbeats = heartbeats + 1, chain = ? "
    "WHERE first_position = ?"
)
_SQL_INSERT_GAP = (
    "INSERT INTO journal_gaps (first_position, last_position, heartbeats, chain) "
    "VALUES (?, ?, 1, ?)"
)
_SQL_COMPACTED_AT = (
    "SELECT high FROM compacted_ranges WHERE device_id = ? AND device_epoch = ? AND low <= ? "
    "ORDER BY low DESC LIMIT 1"
)
_SQL_COMPACTED_BELOW = (
    "SELECT low FROM compacted_ranges WHERE device_id = ? AND device_epoch = ? AND high = ?"
)
_SQL_COMPACTED_ABOVE = (
    "SELECT high FROM compacted_ranges WHERE device_id = ? AND device_epoch = ? AND low = ?"
)
_SQL_DELETE_COMPACTED = (
    "DELETE FROM compacted_ranges WHERE device_id = ? AND device_epoch = ? AND low = ?"
)
_SQL_INSERT_COMPACTED = (
    "INSERT INTO compacted_ranges (device_id, device_epoch, low, high) VALUES (?, ?, ?, ?)"
)
_SQL_LAST_COMPACTION = "SELECT coalesce(max(id), 0) FROM compactions"
_SQL_COMPACTION_ROWS = (
    "SELECT (SELECT count(*) FROM heartbeat_summaries) + (SELECT count(*) FROM journal_gaps)"
    " + (SELECT count(*) FROM compacted_ranges) + (SELECT count(*) FROM compactions)"
)
_SQL_SUMMARY_ROW = (
    "SELECT count, first_sequence, last_sequence, first_occurred_us, last_occurred_us, states "
    "FROM heartbeat_summaries WHERE device_id = ? AND device_epoch = ? AND window_start_us = ?"
)
_SQL_UPSERT_HEARTBEAT_SUMMARY = (
    "INSERT OR REPLACE INTO heartbeat_summaries (device_id, device_epoch, window_start_us, "
    "count, first_sequence, last_sequence, first_occurred_us, last_occurred_us, states) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_SQL_LOG_COMPACTION = (
    "INSERT INTO compactions (id, boot_id, heartbeats, freed_bytes) VALUES (?, ?, ?, ?)"
)
_SQL_HEARTBEAT_SUMMARIES = (
    "SELECT device_id, window_start_us, count, first_sequence, last_sequence, "
    "first_occurred_us, last_occurred_us, states FROM heartbeat_summaries "
    "ORDER BY device_id, device_epoch, window_start_us"
)
_SQL_COMPACTIONS = "SELECT boot_id, heartbeats, freed_bytes FROM compactions ORDER BY id"


class Connection(Protocol):
    """Lo que estas funciones usan de ``sqlite3.Connection``."""

    def execute(self, sql: str, parameters: Any = ..., /) -> Any: ...


@dataclass(frozen=True, slots=True)
class BudgetState:
    """Uso del presupuesto. ``degraded`` es la señal de salud para el reducer (Sprint 3):
    el espacio general está agotado, un resumen no cupo o el store está saturado (un
    ``REFUSED`` por espacio guardado seguiría sin caber, V3-01)."""

    policy: RetentionPolicy
    used_bytes: int
    by_class: Mapping[str, int]
    refused: int
    aggregated: int
    degraded: bool
    # Rangos de secuencias agregadas descartados por el tope (ADV-0005-15).
    ranges_dropped: int = 0


@dataclass(frozen=True, slots=True)
class FloodWindow:
    """Ventana abierta de un ``(event_type, motivo)``."""

    event_type: str
    reason: str
    started_at: datetime
    stored: int
    aggregated: int
    # Sensores de los ``tamper.detected`` agregados hasta ahora (evidencia viva para el
    # reducer, ADV-0005-56): hasta ``SENSOR_CAP``.
    sensor_ids: tuple[str, ...] = ()
    # ``(tenant_id, vehicle_id)`` del primer evento agregado, el del resumen que deja la
    # ventana al cerrarse; ``None`` si todavía no agregó nada o esa fila no se lee.
    vehicle: tuple[str, str] | None = None


@dataclass(frozen=True, slots=True)
class HeartbeatSummary:
    """Latidos compactados de un dispositivo en una ventana (F3-02: disponibilidad)."""

    device_id: str
    window_start: datetime
    count: int
    first_sequence: int
    last_sequence: int
    first_occurred_at: datetime
    last_occurred_at: datetime
    states: Mapping[str, tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class Compaction:
    """Registro de una compactación."""

    boot_id: UUID
    heartbeats: int
    freed_bytes: int


def micros(at: datetime) -> int:
    """Microsegundos desde la época Unix."""
    return (at - _EPOCH) // _MICRO


def _instant(us: int) -> datetime:
    return _EPOCH + us * _MICRO


def _occurred_us(event: GuardianEvent) -> int:
    return micros(datetime.fromisoformat(event.occurred_at))


# ---------- presupuesto ----------


def bucket_of(cls: RetentionClass) -> str:
    """Nombre de la fila de ``usage`` de una clase."""
    return cls.value


def add_usage(conn: Connection, bucket: str, delta: int) -> None:
    """Suma ``delta`` bytes a la fila ``bucket``."""
    conn.execute(_SQL_ADD_USAGE, (bucket, delta))


def free_usage(conn: Connection, bucket: str, delta: int) -> None:
    """Resta ``delta`` bytes de la fila ``bucket`` (al compactar). El ``CHECK`` de SQLite
    se evalúa sobre la fila de ``VALUES`` antes del ``ON CONFLICT``: resta con ``UPDATE``."""
    conn.execute(_SQL_FREE_USAGE, (delta, bucket))


def used(conn: Connection) -> int:
    """Bytes usados en total."""
    return int(conn.execute(_SQL_USED).fetchone()[0])


def fits(
    conn: Connection, policy: RetentionPolicy, cls: RetentionClass, size: int, boot_id: UUID
) -> bool:
    """¿Cabe ``size`` bytes de la clase ``cls``? Si no, compacta los latidos y reintenta."""
    limit = policy.limit(cls)
    if limit is None or used(conn) + size <= limit:
        return True
    return compact(conn, policy, boot_id) > 0 and used(conn) + size <= limit


# Un rechazo guardado por límite: el espacio general comparte uno (V3-01).
_LIMIT_OF = {
    RetentionClass.CONTEXT: RetentionClass.CONTEXT,
    RetentionClass.TELEMETRY: RetentionClass.CONTEXT,
    RetentionClass.FLOOD: RetentionClass.CONTEXT,
    RetentionClass.PROTECTED: RetentionClass.PROTECTED,
    RetentionClass.CRITICAL: RetentionClass.CRITICAL,
}
_LIMITS = (RetentionClass.CONTEXT, RetentionClass.PROTECTED, RetentionClass.CRITICAL)


def _limit(policy: RetentionPolicy, cls: RetentionClass) -> int:
    """Límite de ``cls`` cuando hay presupuesto: con presupuesto, todos lo tienen."""
    return cast("int", policy.limit(cls))


def _short(policy: RetentionPolicy, cls: RetentionClass, used_bytes: int, size: int) -> bool:
    """¿Un evento de ``size`` bytes con el límite de ``cls`` sigue sin caber?"""
    limit = policy.limit(cls)
    return size > 0 and limit is not None and used_bytes + size > limit


def count_refused(conn: Connection, cls: RetentionClass, size: int) -> None:
    """Un ``REFUSED`` más (se confirma aunque el evento no entre). Se guarda si es más
    grande que el rechazo guardado de su límite: un rechazo chico de un emisor externo no
    tapa el de un latido (V7-01)."""
    conn.execute(_SQL_ADD_TOTAL, (_TOTAL_REFUSED,))
    name = _REFUSED_BYTES.format(_LIMIT_OF[cls].value)
    if size > total(conn, name):
        conn.execute(_SQL_SET_TOTAL, (name, size))


def count_admitted(
    conn: Connection, policy: RetentionPolicy, cls: RetentionClass, size: int
) -> None:
    """Entró un evento de ``size`` bytes con el límite de ``cls``.

    Prueba que había lugar para ese tamaño en su límite, después de la compactación de la
    admisión: el rechazo guardado de ese límite que no pasa de ``size`` se borra (V8-01).
    En un límite más alto se borra solo si la reserva entre los dos límites alcanza para
    el rechazo: el espacio de abajo no la puede ocupar, así que el rechazo cabe aunque
    después se llene (V9-01, verificadores 9 y 10). Sin presupuesto, entrar no prueba nada
    (V9-02)."""
    limit_cls = _LIMIT_OF[cls]
    own = policy.limit(limit_cls)
    if own is None:
        return
    for higher in _LIMITS[_LIMITS.index(limit_cls) :]:
        name = _REFUSED_BYTES.format(higher.value)
        stored = total(conn, name)
        if 0 < stored <= size and (higher is limit_cls or own + stored <= _limit(policy, higher)):
            conn.execute(_SQL_SET_TOTAL, (name, 0))


def _saturated(conn: Connection, policy: RetentionPolicy, used_bytes: int) -> bool:
    """¿Algún rechazo guardado seguiría sin caber hoy? Se calcula con el espacio, no con lo
    que entró después: nada lo apaga sin liberar espacio (V6-01)."""
    return any(
        _short(policy, cls, used_bytes, total(conn, _REFUSED_BYTES.format(cls.value)))
        for cls in _LIMITS
    )


def total(conn: Connection, name: str) -> int:
    """Valor guardado en ``totals``: los contadores monótonos (``aggregated``, ``refused``)
    o el tamaño de un rechazo guardado (V3-01). 0 si no hay fila."""
    return int(conn.execute(_SQL_TOTAL, (name,)).fetchone()[0])


def budget(conn: Connection, policy: RetentionPolicy) -> BudgetState:
    """Estado del presupuesto en este momento."""
    buckets = [c.value for c in RetentionClass] + [ANOMALIES_BUCKET, COMPACTION_BUCKET]
    by_class = dict.fromkeys(buckets, 0)
    for bucket, size in conn.execute(_SQL_USAGE).fetchall():
        by_class[str(bucket)] = int(size)
    used_bytes = sum(by_class.values())
    general = policy.limit(RetentionClass.CONTEXT)
    # Solo un resumen que se intentó y no cupo degrada: una ventana vencida que nadie cerró
    # todavía no es una pérdida (ADV-0005-03).
    blocked = any(int(row[11]) for row in conn.execute(_SQL_WINDOWS).fetchall())
    # Las filas de compactación pueden dejar un hueco menor que un latido sin llegar al
    # límite: lo dicen los rechazos guardados, no solo ``used_bytes`` (V3-01).
    saturated = _saturated(conn, policy, used_bytes)
    return BudgetState(
        policy,
        used_bytes,
        MappingProxyType(by_class),
        total(conn, _TOTAL_REFUSED),
        total(conn, _TOTAL_AGGREGATED),
        blocked or saturated or (general is not None and used_bytes >= general),
        total(conn, _TOTAL_RANGES_DROPPED),
    )


# ---------- agregación ----------


def reason_of(event: GuardianEvent) -> str:
    """Motivo (``reason`` o ``kind``) de un evento de inundación."""
    return str(event.payload[FLOOD_REASON_FIELD[event.event_type]])


def aggregated_receipt(conn: Connection, event_id: str) -> str | None:
    """Huella guardada de un agregado reciente con ese ``event_id``."""
    row = conn.execute(_SQL_RECEIPT_BY_ID, (event_id,)).fetchone()
    return None if row is None else str(row[0])


def aggregated_slot(conn: Connection, key: tuple[str, int, int]) -> str | None:
    """``"recent"`` si la secuencia es de un agregado reciente, ``"old"`` si es de uno más
    viejo que los recibos guardados, ``None`` si no es de un agregado."""
    if conn.execute(_SQL_RECEIPT_BY_SEQUENCE, key).fetchone() is not None:
        return "recent"
    row = conn.execute(_SQL_RANGE_AT, key).fetchone()
    return "old" if row is not None and int(row[0]) >= key[2] else None


def _within(now_us: int, started_us: int, window_s: int) -> bool:
    return started_us <= now_us < started_us + window_s * _SECOND_US


def window_for(
    conn: Connection, policy: RetentionPolicy, event_type: str, reason: str, now: datetime
) -> int:
    """Abre la ventana de ``(event_type, reason)`` si no hay; devuelve cuántos guardó.

    Una ventana que el arranque cerró antes de vencer deja su cuota (inicio, guardados y
    sensores guardados):
    la ventana nueva la retoma, así reiniciar el edge no regala N eventos más (ADV-0005-52).
    """
    row = conn.execute(_SQL_WINDOW, (event_type, reason)).fetchone()
    if row is not None:
        return int(row[1])
    started, window_s, stored, sensors = micros(now), policy.flood_window_s, 0, "[]"
    quota = conn.execute(_SQL_QUOTA, (event_type, reason)).fetchone()
    if quota is not None:
        conn.execute(_SQL_DROP_QUOTA, (event_type, reason))
        if _within(started, int(quota[0]), int(quota[1])):
            # También los sensores ya guardados: si no, el primer evento tras el arranque
            # parece de un sensor nuevo y entra uno a uno (kill -9 a mitad de ventana).
            started, window_s, stored = int(quota[0]), int(quota[1]), int(quota[2])
            sensors = str(quota[3])
    conn.execute(_SQL_OPEN_WINDOW, (event_type, reason, started, window_s, stored, sensors))
    return stored


def fresh_sensor(conn: Connection, event: GuardianEvent, reason: str) -> bool:
    """``True`` si el evento trae un ``sensor_id`` que su ventana todavía no guardó uno a uno
    y la ventana no llegó a ``SENSOR_CAP`` sensores guardados."""
    if "sensor_id" not in event.payload:
        return False
    row = conn.execute(_SQL_STORED_SENSORS, (event.event_type, reason)).fetchone()
    sensors = list(json.loads(row[0]))
    return str(event.payload["sensor_id"]) not in sensors and len(sensors) < SENSOR_CAP


def count_stored(conn: Connection, event: GuardianEvent, reason: str) -> None:
    """El evento se guardó uno a uno: cuenta para N y anota su sensor."""
    conn.execute(_SQL_COUNT_STORED, (event.event_type, reason))
    if fresh_sensor(conn, event, reason):
        row = conn.execute(_SQL_STORED_SENSORS, (event.event_type, reason)).fetchone()
        sensors = sorted([*json.loads(row[0]), str(event.payload["sensor_id"])])
        conn.execute(_SQL_SET_STORED_SENSORS, (json.dumps(sensors), event.event_type, reason))


def aggregation_overhead(conn: Connection, key: tuple[str, int, int]) -> int:
    """Bytes lógicos de las filas que crearía agregar el evento: la de ``devices`` de un
    dispositivo que nunca guardó nada (un ``device_id`` lo elige quien envía) y un rango
    nuevo de ``aggregated_ranges`` si la secuencia no toca ninguno (ADV-0005-07)."""
    device, epoch, sequence = key
    cost = ROW_COST if conn.execute(_SQL_DEVICE_KNOWN, key[:2]).fetchone() is None else 0
    return cost + ROW_COST * _new_ranges(conn, device, epoch, sequence)


def _new_ranges(conn: Connection, device: str, epoch: int, sequence: int) -> int:
    # Filas cobradas que suma ``_mark_range``: el primer rango de cada dispositivo no se
    # cobra (un flujo con secuencias seguidas nunca abre otro); +1 si la secuencia abre un
    # rango más, -1 si une dos, 0 si extiende uno o si el tope descarta el más viejo.
    below = conn.execute(_SQL_RANGE_BELOW, (device, epoch, sequence - 1)).fetchone()
    above = conn.execute(_SQL_RANGE_ABOVE, (device, epoch, sequence + 1)).fetchone()
    if below is not None and above is not None:
        return -1
    if below is not None or above is not None:
        return 0
    rows = int(conn.execute(_SQL_COUNT_RANGES, (device, epoch)).fetchone()[0])
    return 1 if 0 < rows < RANGE_CAP else 0


def count_aggregated(
    conn: Connection,
    event: GuardianEvent,
    raw: bytes,
    key_digest: tuple[tuple[str, int, int], str],
    overhead: int,
) -> None:
    """Suma el evento al contador de su ventana y guarda su recibo para deduplicar."""
    key, digest = key_digest
    at = _occurred_us(event)
    reason = reason_of(event)
    conn.execute(_SQL_COUNT_AGGREGATED, (raw, at, at, at, at, event.event_type, reason))
    if "sensor_id" in event.payload:
        _note_sensor(conn, event.event_type, reason, str(event.payload["sensor_id"]))
    conn.execute(_SQL_INSERT_RECEIPT, (str(event.event_id), *key, digest))
    conn.execute(_SQL_PRUNE_RECEIPTS, (AGGREGATED_RECEIPTS,))
    _mark_range(conn, key)
    conn.execute(_SQL_ADD_TOTAL, (_TOTAL_AGGREGATED,))
    # Las filas de ``devices`` y de rangos se cobran en el bucket de inundación; un rango
    # que se funde con otro libera la suya.
    if overhead > 0:
        add_usage(conn, bucket_of(RetentionClass.FLOOD), overhead)
    elif overhead < 0:
        free_usage(conn, bucket_of(RetentionClass.FLOOD), -overhead)


def _note_sensor(conn: Connection, event_type: str, reason: str, sensor: str) -> None:
    row = conn.execute(_SQL_SENSORS, (event_type, reason)).fetchone()
    sensors, others = list(json.loads(row[0])), int(row[1])
    if sensor in sensors:
        return
    if len(sensors) < SENSOR_CAP:
        sensors = sorted([*sensors, sensor])
    else:
        others += 1
    conn.execute(_SQL_SET_SENSORS, (json.dumps(sensors), others, event_type, reason))


def _mark_range(conn: Connection, key: tuple[str, int, int]) -> None:
    # Rangos de secuencias agregadas por dispositivo: acota la deduplicación de lo que ya
    # salió de los recibos sin guardar una fila por evento.
    device, epoch, sequence = key
    below = conn.execute(_SQL_RANGE_BELOW, (device, epoch, sequence - 1)).fetchone()
    above = conn.execute(_SQL_RANGE_ABOVE, (device, epoch, sequence + 1)).fetchone()
    low = sequence if below is None else int(below[0])
    high = sequence if above is None else int(above[0])
    if below is not None:
        conn.execute(_SQL_DELETE_RANGE, (device, epoch, low))
    if above is not None:
        conn.execute(_SQL_DELETE_RANGE, (device, epoch, sequence + 1))
    conn.execute(_SQL_INSERT_RANGE, (device, epoch, low, high))
    if int(conn.execute(_SQL_COUNT_RANGES, (device, epoch)).fetchone()[0]) > RANGE_CAP:
        # Tope por dispositivo: se descarta el rango más viejo, nunca se funden (fundir
        # taparía secuencias que todavía no llegaron, ADV-0005-14) ni se rechaza (el tope
        # lleno apagaría la agregación para siempre, ADV-0005-15). Costo: una re-entrega
        # muy tardía de ese rango, ya sin recibo, se vuelve a contar. Infla, nunca esconde.
        conn.execute(_SQL_DROP_OLDEST_RANGE, (device, epoch, device, epoch))
        conn.execute(_SQL_ADD_TOTAL, (_TOTAL_RANGES_DROPPED,))


def close_windows(
    conn: Connection,
    policy: RetentionPolicy,
    now: datetime,
    boot_id: UUID,
    *,
    every: bool = False,
) -> int:
    """Cierra las ventanas vencidas (todas con ``every``, al arrancar) y deja un resumen por
    cada una con agregados. Devuelve cuántos resúmenes dejó.

    El resumen usa el espacio general, como los eventos que resume: nunca las sub-reservas
    (ADR-0012, ADV-0005-52). Si no cabe, o si su primer agregado ya no se puede leer, la
    ventana sigue abierta, contando y marcada (``degraded``). Al arrancar, una ventana que
    todavía no vencía deja su cuota para la siguiente."""
    now_us = micros(now)
    emitted = 0
    for row in conn.execute(_SQL_WINDOWS).fetchall():
        event_type, reason, started_us, window_s, stored, aggregated = row[:6]
        current = _within(now_us, int(started_us), int(window_s))
        if not every and current:
            continue
        if int(aggregated):
            raw = _summary_raw(conn, row)
            if raw is None or not fits(conn, policy, RetentionClass.FLOOD, len(raw), boot_id):
                conn.execute(_SQL_BLOCK_WINDOW, (event_type, reason))
                continue
            _store_summary(conn, raw)
            emitted += 1
        conn.execute(_SQL_CLOSE_WINDOW, (event_type, reason))
        if current:
            conn.execute(
                _SQL_KEEP_QUOTA,
                (event_type, reason, int(started_us), int(window_s), int(stored), row[12]),
            )
    return emitted


def _summary_raw(conn: Connection, row: tuple[Any, ...]) -> bytes | None:
    try:
        first = parse_event(bytes(row[6]))
    except (ContractViolation, ValueError, TypeError):
        return None
    salt = conn.execute(_SQL_FIRST_BOOT).fetchone()
    # El ``event_id`` es determinista (INV-04) y una fuente puede calcularlo, así que se
    # prueba el siguiente candidato hasta dar con uno libre: para tapar el ``k``-ésimo la
    # fuente tiene que guardar ``k`` eventos, y los ids ocupados son finitos (ADV-0005-50 y
    # ADV-0005-59). El bucle siempre termina.
    attempt = 0
    while True:
        name = f"{salt[0] if salt else ''}:{first.event_id}:{attempt}"
        event_id = str(uuid5(_SUMMARY_NAMESPACE, name))
        if conn.execute(_SQL_ID_TAKEN, (event_id, event_id, event_id)).fetchone() is None:
            return serialize_event(_summary(first, row, event_id))
        attempt += 1


def _summary(first: GuardianEvent, row: tuple[Any, ...], event_id: str) -> GuardianEvent:
    started_us, window_s, aggregated = row[2], row[3], row[5]
    first_us, last_us, sensors, others = row[7], row[8], row[9], row[10]
    payload = dict(first.payload)
    aggregate: dict[str, Any] = {
        "count": int(aggregated),
        "first_occurred_at": format_utc(_instant(int(first_us))),
        "last_occurred_at": format_utc(_instant(int(last_us))),
        "window_started_at": format_utc(_instant(int(started_us))),
        "window_s": int(window_s),
    }
    if "sensor_id" in payload:
        aggregate["sensor_ids"] = json.loads(sensors)
        aggregate["other_sensor_events"] = int(others)
    payload["aggregate"] = aggregate
    return first.model_copy(
        update={"event_id": event_id, "schema_version": SUMMARY_VERSION, "payload": payload}
    )


def _store_summary(conn: Connection, raw: bytes) -> None:
    summary = parse_event(raw)
    conn.execute(
        _SQL_INSERT_SUMMARY,
        (
            str(summary.event_id),
            summary.device_id,
            DEVICE_EPOCH,
            summary.sequence,
            raw,
            hashlib.sha256(raw).hexdigest(),
        ),
    )
    add_usage(conn, bucket_of(RetentionClass.FLOOD), len(raw))


def _first_vehicle(raw: bytes | None) -> tuple[str, str] | None:
    if raw is None:
        return None
    try:
        first = parse_event(bytes(raw))
    except (ContractViolation, ValueError, TypeError):
        return None
    return (first.tenant_id, first.vehicle_id)


def open_windows(conn: Connection) -> list[FloodWindow]:
    """Ventanas abiertas, por ``(event_type, reason)``."""
    return [
        FloodWindow(
            str(r[0]),
            str(r[1]),
            _instant(int(r[2])),
            int(r[4]),
            int(r[5]),
            tuple(str(x) for x in json.loads(r[9])),
            _first_vehicle(r[6]),
        )
        for r in conn.execute(_SQL_WINDOWS).fetchall()
    ]


# ---------- compactación ----------


def compact(conn: Connection, policy: RetentionPolicy, boot_id: UUID) -> int:
    """Compacta todos los latidos del journal; devuelve cuántos. Un latido que ya no se
    puede leer queda como está (lo verá el replay).

    La fila del latido se borra (ADV-0005-09: una lápida por fila no liberaba disco). Lo
    que queda por cada tramo de posiciones borradas es una fila de ``journal_gaps`` con la
    cadena del journal al final del tramo, así la cadena de las filas que siguen se sigue
    verificando, y un rango de secuencias por dispositivo en ``compacted_ranges`` para que
    una re-entrega no vuelva a entrar. Las dos tablas crecen con los tramos, no con los
    latidos: un tramo termina donde hay una fila que no es latido.
    """
    window_us = policy.heartbeat_window_s * _SECOND_US
    compacted = freed = 0
    rows_before = int(conn.execute(_SQL_COMPACTION_ROWS).fetchone()[0])
    outbox = conn.execute(_SQL_HAS_OUTBOX).fetchone() is not None
    for position, epoch, raw, digest in conn.execute(_SQL_HEARTBEATS).fetchall():
        event = _readable(bytes(raw), str(digest))
        if event is None:
            continue
        at = _occurred_us(event)
        _merge_heartbeat(conn, event, int(epoch), at - at % window_us, at)
        if outbox:
            _outbox.drop(conn, int(position))
        _record_gap(conn, int(position))
        _mark_compacted(conn, (event.device_id, int(epoch), event.sequence))
        compacted += 1
        freed += len(raw)
    if compacted:
        free_usage(conn, bucket_of(RetentionClass.TELEMETRY), freed)
        number = int(conn.execute(_SQL_LAST_COMPACTION).fetchone()[0]) + 1
        conn.execute(_SQL_LOG_COMPACTION, (number, str(boot_id), compacted, freed))
        # Las filas nuevas de la compactación entran al presupuesto (CX-02). Fundir rangos
        # puede dejar menos filas que antes: la diferencia se devuelve.
        rows = int(conn.execute(_SQL_COMPACTION_ROWS).fetchone()[0]) - rows_before
        if rows > 0:
            add_usage(conn, COMPACTION_BUCKET, ROW_COST * rows)
        elif rows < 0:
            free_usage(conn, COMPACTION_BUCKET, -ROW_COST * rows)
    return compacted


def _record_gap(conn: Connection, position: int) -> None:
    # Las posiciones se borran en orden: el tramo que sigue a la última fila que queda
    # antes de ``position`` (si existe) es el de este latido.
    kept = int(conn.execute(_SQL_KEPT_BEFORE, (position,)).fetchone()[0])
    chain = str(conn.execute(_SQL_DELETE_ROW, (position,)).fetchone()[0])
    gap = conn.execute(_SQL_GAP_AFTER, (kept, position)).fetchone()
    if gap is None:
        conn.execute(_SQL_INSERT_GAP, (position, position, chain))
    else:
        conn.execute(_SQL_EXTEND_GAP, (position, chain, int(gap[0])))


def _mark_compacted(conn: Connection, key: tuple[str, int, int]) -> None:
    device, epoch, sequence = key
    below = conn.execute(_SQL_COMPACTED_BELOW, (device, epoch, sequence - 1)).fetchone()
    above = conn.execute(_SQL_COMPACTED_ABOVE, (device, epoch, sequence + 1)).fetchone()
    low = sequence if below is None else int(below[0])
    high = sequence if above is None else int(above[0])
    if below is not None:
        conn.execute(_SQL_DELETE_COMPACTED, (device, epoch, low))
    if above is not None:
        conn.execute(_SQL_DELETE_COMPACTED, (device, epoch, sequence + 1))
    conn.execute(_SQL_INSERT_COMPACTED, (device, epoch, low, high))


def compacted_slot(conn: Connection, key: tuple[str, int, int]) -> bool:
    """``True`` si la secuencia es de un latido compactado."""
    row = conn.execute(_SQL_COMPACTED_AT, key).fetchone()
    return row is not None and int(row[0]) >= key[2]


def _readable(raw: bytes, digest: str) -> GuardianEvent | None:
    if hashlib.sha256(raw).hexdigest() != digest:
        return None
    try:
        return parse_event(raw)
    except ContractViolation:
        return None


def _merge_heartbeat(
    conn: Connection, event: GuardianEvent, epoch: int, window: int, at: int
) -> None:
    key = (event.device_id, epoch, window)
    row = conn.execute(_SQL_SUMMARY_ROW, key).fetchone()
    seq = event.sequence
    if row is None:
        count, first_seq, last_seq, first_us, last_us = 0, seq, seq, at, at
        states: dict[str, set[str]] = {f: set() for f in _STATE_FIELDS}
    else:
        count, first_seq, last_seq, first_us, last_us = (int(v) for v in row[:5])
        states = {f: set(v) for f, v in json.loads(row[5]).items()}
    for field in _STATE_FIELDS:
        states[field].add(str(event.payload[field]))
    conn.execute(
        _SQL_UPSERT_HEARTBEAT_SUMMARY,
        (
            *key,
            count + 1,
            min(first_seq, seq),
            max(last_seq, seq),
            min(first_us, at),
            max(last_us, at),
            json.dumps({f: sorted(v) for f, v in states.items()}, sort_keys=True),
        ),
    )


def heartbeat_summaries(conn: Connection) -> list[HeartbeatSummary]:
    """Resúmenes de latidos por ``(device_id, window_start)``."""
    out = []
    for device, window, count, first_seq, last_seq, first_us, last_us, states in conn.execute(
        _SQL_HEARTBEAT_SUMMARIES
    ).fetchall():
        decoded = {str(f): tuple(str(s) for s in v) for f, v in json.loads(states).items()}
        out.append(
            HeartbeatSummary(
                str(device),
                _instant(int(window)),
                int(count),
                int(first_seq),
                int(last_seq),
                _instant(int(first_us)),
                _instant(int(last_us)),
                MappingProxyType(decoded),
            )
        )
    return out


def compactions(conn: Connection) -> list[Compaction]:
    """Compactaciones registradas, en orden."""
    return [
        Compaction(UUID(str(b)), int(n), int(f))
        for b, n, f in conn.execute(_SQL_COMPACTIONS).fetchall()
    ]
