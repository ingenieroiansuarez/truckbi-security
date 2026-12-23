"""Ingest de un lote ya autenticado (SPRINT-04-PLAN §4.5, PROTOCOLO_EVENTOS §1 y §3).

El sobre ``{"events": [...]}`` se recorre a mano para quedarse con los bytes de cada evento:
así una clave duplicada o un ``NaN`` dentro de un evento lo rechaza solo a él, y una clave
``events`` repetida rechaza el lote entero (frontera JSON, ADR-0013).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from guardian_contracts import ContractViolation, GuardianEvent, parse_event, serialize_event
from guardian_domain.rules import EVIDENCE_TYPES
from guardian_mock_cloud._auth import DeviceRecord
from guardian_mock_cloud._store import Batch, IncidentView

__all__ = ["MAX_EVENTS", "BadEnvelopeError", "ForbiddenError", "ingest", "split_envelope"]

MAX_EVENTS = 500
_WHITESPACE = " \t\n\r"
VERSION = re.compile(r"1\.(0|[1-9][0-9]{0,2})")
_INCIDENTS = frozenset({"incident.created", "incident.updated"})
# INV-02 en la nube (ADR-0010 regla 2): un incidente o una escalada a ALERT/INCIDENT necesita
# al menos una fuente de la lista cerrada de evidencia; lo que es consecuencia de la pérdida
# de enlace (connectivity.*, latidos, sensor_fault missing, ticks, cambios de estado) nunca
# basta (ADV-0013-51/52). Es la misma lista del reducer, no una copia.
_ESCALATED = frozenset({"ALERT", "INCIDENT"})
# Estados del incidente que solo alcanza una acción firmada del operador (ADR-0010 regla 5,
# R-007/R-008). Esa acción llega en el PR C; hasta entonces la nube no los acepta.
_OPERATOR_ONLY = frozenset({"recovery", "closed"})
_OPERATOR_HELD = frozenset({"ALERT", "INCIDENT", "RECOVERY"})
_RANK = {"ALERT": 0, "INCIDENT": 1}
_IDENTITY = ("tenant_id", "vehicle_id", "device_id")


class BadEnvelopeError(Exception):
    """El cuerpo no es un lote: 400."""


class ForbiddenError(Exception):
    """Un evento del lote está fuera de la credencial: 403 para el lote entero."""


@dataclass(frozen=True, slots=True)
class Item:
    data: bytes
    loose: Any  # la lectura permisiva, solo para la autorización y la versión


def split_envelope(body: bytes) -> list[Item]:
    try:
        text = body.decode("utf-8")
        return _scan(text)
    except (ValueError, RecursionError, IndexError):
        raise BadEnvelopeError from None


def _scan(text: str) -> list[Item]:
    decoder = json.JSONDecoder()
    i = _skip(text, 0)
    _expect(text, i, "{")
    i = _skip(text, i + 1)
    key, i = decoder.raw_decode(text, i)
    if key != "events":
        raise ValueError
    i = _skip(text, i)
    _expect(text, i, ":")
    i = _skip(text, i + 1)
    _expect(text, i, "[")
    i = _skip(text, i + 1)
    items: list[Item] = []
    if text[i] == "]":
        i += 1
    else:
        while True:
            value, end = decoder.raw_decode(text, i)
            items.append(Item(text[i:end].encode("utf-8"), value))
            if len(items) > MAX_EVENTS:
                raise ValueError
            i = _skip(text, end)
            if text[i] == "]":
                i += 1
                break
            _expect(text, i, ",")
            i = _skip(text, i + 1)
    i = _skip(text, i)
    _expect(text, i, "}")
    if _skip(text, i + 1) != len(text) or not items:
        raise ValueError
    return items


def _skip(text: str, i: int) -> int:
    while i < len(text) and text[i] in _WHITESPACE:
        i += 1
    return i


def _expect(text: str, i: int, char: str) -> None:
    if text[i] != char:
        raise ValueError


def authorize(items: Sequence[Item], record: DeviceRecord) -> None:
    """ADR-0018: tenant, vehículo y dispositivo de cada evento deben ser de la credencial.

    Se miran todas las apariciones de cada clave de identidad, no solo la última que se
    queda la lectura permisiva: una clave duplicada que nombra a otro es 403 (ADV-0013-58).
    """
    for item in items:
        if not isinstance(item.loose, dict):
            continue
        for key, value in _top_level_pairs(item.data):
            if key in _IDENTITY and isinstance(value, str) and not _owns(record, key, value):
                raise ForbiddenError


def _top_level_pairs(data: bytes) -> list[tuple[str, Any]]:
    pairs: list[tuple[str, Any]] = json.loads(data, object_pairs_hook=list)
    return pairs


def _owns(record: DeviceRecord, key: str, value: str) -> bool:
    if key == "tenant_id":
        return value == record.tenant_id
    if key == "vehicle_id":
        return value == record.vehicle_id
    return value in record.authorized_device_ids


@dataclass(frozen=True, slots=True)
class Ack:
    event_id: str
    status: str
    code: str | None = None
    reason: str | None = None

    def to_json(self) -> dict[str, str]:
        out = {"event_id": self.event_id, "status": self.status}
        if self.code is not None:
            out["code"] = self.code
        if self.reason is not None:
            out["reason"] = self.reason
        return out


class _RejectedError(Exception):
    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


def ingest(  # noqa: PLR0913 - el lote, quién lo manda y la configuración de la nube
    items: Sequence[Item],
    record: DeviceRecord,
    batch: Batch,
    *,
    now: datetime,
    max_minor: int,
    simulation: bool,
) -> list[Ack]:
    authorize(items, record)
    acks = []
    for item in items:
        ack, event = _one(item, batch, max_minor=max_minor, simulation=simulation)
        # Solo cuenta el latido aceptado (un ``duplicate`` no tiene efectos, INV-05) y del
        # propio dispositivo de la credencial, no el de otra fuente autorizada (§7.2).
        if (
            event is not None
            and event.event_type == "device.heartbeat"
            and event.device_id == record.device_id
        ):
            batch.heartbeat(event, now)
        acks.append(ack)
    return acks


def _one(
    item: Item, batch: Batch, *, max_minor: int, simulation: bool
) -> tuple[Ack, GuardianEvent | None]:
    """El ACK y, si se aceptó, el evento."""
    event_id = _loose_id(item.loose)
    try:
        _check_version(item.loose, max_minor)
        try:
            event = parse_event(item.data)
        except ContractViolation:
            raise _RejectedError("invalid", "contract") from None
        event_id = str(event.event_id)
        stored = batch.find(event.event_id)
        if stored is not None and stored.canonical == serialize_event(event):
            return Ack(event_id, "duplicate"), None
        _check_new(event, stored is not None, batch, simulation=simulation)
    except _RejectedError as rejected:
        return Ack(event_id, "rejected", rejected.code, rejected.reason), None
    if batch.sequence_taken(event):
        batch.anomaly("sequence_reused", event)
    batch.add(event)
    return Ack(event_id, "accepted"), event


def _check_new(event: GuardianEvent, reused: bool, batch: Batch, *, simulation: bool) -> None:
    if reused:
        # El mismo event_id con otro contenido: nunca se reemplaza lo guardado (INV-05).
        batch.anomaly("event_id_reused", event)
        raise _RejectedError("invalid", "event_id_reused")
    _check_rules(event, batch, simulation=simulation)


def _loose_id(loose: Any) -> str:
    value = loose.get("event_id") if isinstance(loose, dict) else None
    if isinstance(value, str):
        try:
            return str(UUID(value))
        except ValueError:
            pass
    # Un ACK siempre nombra un event_id; sin uno legible se responde el nulo.
    return str(UUID(int=0))


def _check_version(loose: Any, max_minor: int) -> None:
    version = loose.get("schema_version") if isinstance(loose, dict) else None
    if isinstance(version, str):
        match = VERSION.fullmatch(version)
        if match is not None and int(match.group(1)) > max_minor:
            raise _RejectedError("unsupported_version", "schema_version")


def _check_rules(event: GuardianEvent, batch: Batch, *, simulation: bool) -> None:
    if event.source == "simulation" and not simulation:
        raise _RejectedError("invalid", "simulation_source")
    payload: Mapping[str, Any] = event.payload
    if event.event_type == "camera.person_detected":
        x1, y1, x2, y2 = payload["bbox"]
        if not (x2 > x1 and y2 > y1):
            raise _RejectedError("invalid", "bbox_inverted")
    if event.event_type in _INCIDENTS:
        _check_incident(event, payload, batch)
    elif event.event_type == "security.state_changed" and payload["dimension"] == "security":
        _check_security_change(event, payload, batch)


def _check_security_change(event: GuardianEvent, payload: Mapping[str, Any], batch: Batch) -> None:
    """Todo cambio de seguridad se rastrea hasta causas del vehículo (INV-03, V-0013-02); una
    escalada necesita evidencia de la lista cerrada (INV-02); desde ALERT, INCIDENT o
    RECOVERY solo se sube a ALERT o INCIDENT: bajar lo hace la acción del operador, que llega
    en el PR C (V-0013-03, V2-0013-02). Un incidente siempre declara ALERT o INCIDENT."""
    if payload["from_state"] in _OPERATOR_HELD and payload["to_state"] not in _ESCALATED:
        raise _RejectedError("invalid", "close_not_supported")
    causes = [UUID(c) for c in payload["cause_event_ids"]]
    if payload["to_state"] in _ESCALATED:
        _check_evidence(event, causes, batch)
    else:
        _resolve(event, causes, batch)


def _check_incident(event: GuardianEvent, payload: Mapping[str, Any], batch: Batch) -> None:
    if payload["status"] in _OPERATOR_ONLY or payload["security_state"] not in _ESCALATED:
        # El cierre y su primer paso exigen la acción firmada del operador (ADR-0010 regla 5,
        # ADV-0013-53), que llega en el PR C.
        raise _RejectedError("invalid", "close_not_supported")
    sources = [UUID(s) for s in payload["source_event_ids"]]
    if event.event_id in sources:
        raise _RejectedError("invalid", "self_source")
    if event.causation_id is None or event.causation_id not in sources:
        raise _RejectedError("invalid", "causation_not_in_sources")
    _check_evidence(event, sources, batch)
    _check_continuity(event, payload, batch)


def _check_continuity(event: GuardianEvent, payload: Mapping[str, Any], batch: Batch) -> None:
    """Un incidente no se vuelve a crear ni baja de clase, severidad o estado sin operador
    (la vista es por vehículo: otro no puede ocupar su id, V4-0013-01):
    el reducer solo le suma fuentes o cambia su ``status`` (V3-0013-01). Es lo último que se
    comprueba: si pasa, el evento se acepta y queda la vista del incidente."""
    incident_id = str(payload["incident_id"])
    view = IncidentView(
        event.vehicle_id, payload["kind"], payload["severity"], payload["security_state"]
    )
    stored = batch.incident(event.vehicle_id, incident_id)
    if stored is not None:
        if event.event_type == "incident.created":
            raise _RejectedError("invalid", "incident_id_reused")
        if (stored.kind, stored.severity) != (view.kind, view.severity) or (
            _RANK[view.security_state] < _RANK[stored.security_state]
        ):
            raise _RejectedError("invalid", "incident_lowered")
    # Un ``incident.updated`` sin su ``incident.created`` (el del contrato lo admite) fija la
    # vista desde ahí.
    batch.put_incident(incident_id, view)


def _check_evidence(event: GuardianEvent, refs: Sequence[UUID], batch: Batch) -> None:
    """Cada fuente existe y es del mismo vehículo (ADV-0013-55); al menos una es de la lista
    cerrada de evidencia (INV-02)."""
    if not any(t in EVIDENCE_TYPES for t in _resolve(event, refs, batch)):
        raise _RejectedError("invalid", "inv02_weak_sources")


def _resolve(event: GuardianEvent, refs: Sequence[UUID], batch: Batch) -> list[str]:
    """El tipo de cada referencia; ``missing_source`` si no existe o es de otro vehículo."""
    types = []
    for ref in refs:
        found = batch.find(ref)
        if found is None or found.vehicle_id != event.vehicle_id:
            raise _RejectedError("invalid", "missing_source")
        types.append(found.event_type)
    return types
