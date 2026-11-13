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
- **Compactación.** Un latido compactado queda como lápida: conserva su huella y su
  eslabón (la cadena y la marca de agua no cambian, ADR-0014 §10), pierde los bytes y
  sale del replay. Su conteo y sus estados quedan en ``heartbeat_summaries``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any, Protocol
from uuid import UUID, uuid5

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
SUMMARY_VERSION = "1.1"
_TOTAL_AGGREGATED = "aggregated"
_TOTAL_REFUSED = "refused"
_HEARTBEAT = "device.heartbeat"
_STATE_FIELDS = ("security_state", "connectivity_state", "power_state", "health_state")
# Espacio de nombres del ``event_id`` del resumen: determinista a partir del primer agregado.
_SUMMARY_NAMESPACE = UUID("6b0e7a52-1f8e-4c1a-9d3b-2a7c5e4f1b90")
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
_SQL_WINDOWS = (
    "SELECT event_type, reason, started_us, window_s, stored, aggregated, first_raw, "
    "first_occurred_us, last_occurred_us FROM flood_windows ORDER BY event_type, reason"
)
_SQL_WINDOW = "SELECT started_us, stored FROM flood_windows WHERE event_type = ? AND reason = ?"
_SQL_OPEN_WINDOW = (
    "INSERT INTO flood_windows (event_type, reason, started_us, window_s, stored, aggregated) "
    "VALUES (?, ?, ?, ?, 0, 0)"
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
    "WHERE event_type = 'device.heartbeat' AND compacted = 0 ORDER BY position"
)
_SQL_TOMBSTONE = "UPDATE journal SET raw = X'', compacted = 1 WHERE position = ?"
_SQL_SUMMARY_ROW = (
    "SELECT count, first_sequence, last_sequence, first_occurred_us, last_occurred_us, states "
    "FROM heartbeat_summaries WHERE device_id = ? AND device_epoch = ? AND window_start_us = ?"
)
_SQL_UPSERT_HEARTBEAT_SUMMARY = (
    "INSERT OR REPLACE INTO heartbeat_summaries (device_id, device_epoch, window_start_us, "
    "count, first_sequence, last_sequence, first_occurred_us, last_occurred_us, states) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_SQL_LOG_COMPACTION = "INSERT INTO compactions (boot_id, heartbeats, freed_bytes) VALUES (?, ?, ?)"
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
    el espacio general está agotado o un resumen no cupo."""

    policy: RetentionPolicy
    used_bytes: int
    by_class: Mapping[str, int]
    refused: int
    aggregated: int
    degraded: bool


@dataclass(frozen=True, slots=True)
class FloodWindow:
    """Ventana abierta de un ``(event_type, motivo)``."""

    event_type: str
    reason: str
    started_at: datetime
    stored: int
    aggregated: int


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


def count_refused(conn: Connection) -> None:
    """Un ``REFUSED`` más (se confirma aunque el evento no entre)."""
    conn.execute(_SQL_ADD_TOTAL, (_TOTAL_REFUSED,))


def total(conn: Connection, name: str) -> int:
    """Contador monótono ``aggregated`` o ``refused``."""
    return int(conn.execute(_SQL_TOTAL, (name,)).fetchone()[0])


def budget(conn: Connection, policy: RetentionPolicy, now: datetime) -> BudgetState:
    """Estado del presupuesto en este momento."""
    by_class = dict.fromkeys([c.value for c in RetentionClass] + [ANOMALIES_BUCKET], 0)
    for bucket, size in conn.execute(_SQL_USAGE).fetchall():
        by_class[str(bucket)] = int(size)
    used_bytes = sum(by_class.values())
    general = policy.limit(RetentionClass.CONTEXT)
    now_us = micros(now)
    blocked = any(
        row[5] > 0 and not _within(now_us, int(row[2]), int(row[3]))
        for row in conn.execute(_SQL_WINDOWS).fetchall()
    )
    return BudgetState(
        policy,
        used_bytes,
        MappingProxyType(by_class),
        total(conn, _TOTAL_REFUSED),
        total(conn, _TOTAL_AGGREGATED),
        blocked or (general is not None and used_bytes >= general),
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
    """Abre la ventana de ``(event_type, reason)`` si no hay; devuelve cuántos guardó."""
    row = conn.execute(_SQL_WINDOW, (event_type, reason)).fetchone()
    if row is None:
        conn.execute(_SQL_OPEN_WINDOW, (event_type, reason, micros(now), policy.flood_window_s))
        return 0
    return int(row[1])


def count_stored(conn: Connection, event_type: str, reason: str) -> None:
    """El evento se guardó uno a uno: cuenta para N."""
    conn.execute(_SQL_COUNT_STORED, (event_type, reason))


def count_aggregated(
    conn: Connection, event: GuardianEvent, raw: bytes, digest: str, key: tuple[str, int, int]
) -> None:
    """Suma el evento al contador de su ventana y guarda su recibo para deduplicar."""
    at = _occurred_us(event)
    conn.execute(_SQL_COUNT_AGGREGATED, (raw, at, at, at, at, event.event_type, reason_of(event)))
    conn.execute(_SQL_INSERT_RECEIPT, (str(event.event_id), *key, digest))
    conn.execute(_SQL_PRUNE_RECEIPTS, (AGGREGATED_RECEIPTS,))
    _mark_range(conn, key)
    conn.execute(_SQL_ADD_TOTAL, (_TOTAL_AGGREGATED,))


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


def close_windows(
    conn: Connection,
    policy: RetentionPolicy,
    now: datetime,
    boot_id: UUID,
    *,
    every: bool = False,
) -> int:
    """Cierra las ventanas vencidas (todas con ``every``, al arrancar) y deja un resumen por
    cada una con agregados. Devuelve cuántos resúmenes dejó. Un resumen que no cabe (o
    cuyo primer agregado ya no se puede leer) deja su ventana abierta: sigue contando."""
    now_us = micros(now)
    emitted = 0
    for row in conn.execute(_SQL_WINDOWS).fetchall():
        event_type, reason, started_us, window_s, _, aggregated = row[:6]
        if not every and _within(now_us, int(started_us), int(window_s)):
            continue
        if int(aggregated):
            try:
                summary = _summary(row)
            except (ContractViolation, ValueError):
                continue
            raw = serialize_event(summary)
            if not fits(conn, policy, RetentionClass.PROTECTED, len(raw), boot_id):
                continue
            _store_summary(conn, summary, raw)
            emitted += 1
        conn.execute(_SQL_CLOSE_WINDOW, (event_type, reason))
    return emitted


def _summary(row: tuple[Any, ...]) -> GuardianEvent:
    _, _, started_us, window_s, _, aggregated, first_raw, first_us, last_us = row
    first = parse_event(bytes(first_raw))
    payload = dict(first.payload)
    payload["aggregate"] = {
        "count": int(aggregated),
        "first_occurred_at": format_utc(_instant(int(first_us))),
        "last_occurred_at": format_utc(_instant(int(last_us))),
        "window_started_at": format_utc(_instant(int(started_us))),
        "window_s": int(window_s),
    }
    return first.model_copy(
        update={
            "event_id": str(uuid5(_SUMMARY_NAMESPACE, str(first.event_id))),
            "schema_version": SUMMARY_VERSION,
            "payload": payload,
        }
    )


def _store_summary(conn: Connection, summary: GuardianEvent, raw: bytes) -> None:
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
    add_usage(conn, bucket_of(RetentionClass.PROTECTED), len(raw))


def open_windows(conn: Connection) -> list[FloodWindow]:
    """Ventanas abiertas, por ``(event_type, reason)``."""
    return [
        FloodWindow(str(r[0]), str(r[1]), _instant(int(r[2])), int(r[4]), int(r[5]))
        for r in conn.execute(_SQL_WINDOWS).fetchall()
    ]


# ---------- compactación ----------


def compact(conn: Connection, policy: RetentionPolicy, boot_id: UUID) -> int:
    """Compacta todos los latidos del journal; devuelve cuántos. Un latido que ya no se
    puede leer queda como está (lo verá el replay)."""
    window_us = policy.heartbeat_window_s * _SECOND_US
    compacted = freed = 0
    for position, epoch, raw, digest in conn.execute(_SQL_HEARTBEATS).fetchall():
        event = _readable(bytes(raw), str(digest))
        if event is None:
            continue
        at = _occurred_us(event)
        _merge_heartbeat(conn, event, int(epoch), at - at % window_us, at)
        conn.execute(_SQL_TOMBSTONE, (position,))
        compacted += 1
        freed += len(raw)
    if compacted:
        free_usage(conn, bucket_of(RetentionClass.TELEMETRY), freed)
        conn.execute(_SQL_LOG_COMPACTION, (str(boot_id), compacted, freed))
    return compacted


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
