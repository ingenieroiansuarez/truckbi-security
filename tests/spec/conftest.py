"""Soporte de los tests de especificación de los Sprints 1 y 2 (reloj, IDs, contratos y journal).

Escrito por el especificador a partir de la documentación del repo, sin mirar la
implementación (METODOLOGIA §3.1). El autor no modifica estos tests: si cree que
uno está mal, lo reporta y decide ian.

Todo lo que hay aquí sale de los schemas, los ejemplos y los escenarios del repo.
Ningún valor es real: los identificadores son sintéticos (`sim-*`, UUID con ceros)
y los valores "sensibles" que se usan para probar el rechazo (INV-07) se arman en
tiempo de ejecución para que sean obviamente sintéticos y no disparen gitleaks.

Los helpers se entregan con el fixture de sesión `spec` (un espacio de nombres),
porque con `--import-mode=importlib` los módulos de test no pueden importar este
archivo. Los parámetros por archivo y por tipo de evento se generan con
`pytest_generate_tests` usando nombres de argumento reservados (ver abajo).
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMAS_DIR = REPO_ROOT / "packages" / "contracts" / "schemas"
EXAMPLES_DIR = REPO_ROOT / "packages" / "contracts" / "examples"
SCENARIOS_DIR = REPO_ROOT / "scenarios"
EVENT_SCHEMA_PATH = SCHEMAS_DIR / "guardian-event.v1.schema.json"
SCENARIO_SCHEMA_PATH = SCHEMAS_DIR / "scenario.v1.schema.json"


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


EVENT_SCHEMA: dict[str, Any] = _load_json(EVENT_SCHEMA_PATH)
SCENARIO_SCHEMA: dict[str, Any] = _load_json(SCENARIO_SCHEMA_PATH)

EVENT_TYPES: tuple[str, ...] = tuple(EVENT_SCHEMA["properties"]["event_type"]["enum"])
SOURCES: tuple[str, ...] = tuple(EVENT_SCHEMA["properties"]["source"]["enum"])
SCENARIO_INPUT_TYPES: tuple[str, ...] = tuple(
    SCENARIO_SCHEMA["properties"]["events"]["items"]["properties"]["event_type"]["enum"]
)
DERIVED_TYPES: tuple[str, ...] = tuple(t for t in EVENT_TYPES if t not in SCENARIO_INPUT_TYPES)

# Clasificación de PROTOCOLO_EVENTOS §2 (columna "Clase"), escrita a mano desde el
# documento para contrastarla con el schema.
DOC_DERIVED_TYPES = frozenset(
    {
        "device.sensor_fault",
        "security.state_changed",
        "incident.created",
        "incident.updated",
        "evidence.ready",
        "device.heartbeat",
    }
)


def _schema_allowed_sources() -> dict[str, frozenset[str]]:
    result: dict[str, frozenset[str]] = {}
    for branch in EVENT_SCHEMA["allOf"]:
        event_type = branch["if"]["properties"]["event_type"]["const"]
        result[event_type] = frozenset(branch["then"]["properties"]["source"]["enum"])
    return result


SCHEMA_ALLOWED_SOURCES: dict[str, frozenset[str]] = _schema_allowed_sources()

UTC_PATTERN = re.compile(EVENT_SCHEMA["$defs"]["utc"]["pattern"])
UUID_PATTERN = re.compile(EVENT_SCHEMA["$defs"]["uuid"]["pattern"])
DRIVER_REF_PATTERN = re.compile(EVENT_SCHEMA["$defs"]["driver_ref"]["pattern"])


def matches_utc(value: str) -> bool:
    """Coincidencia completa con el patrón `utc` (semántica ECMA-262: sin `\\n` final)."""
    return UTC_PATTERN.fullmatch(value) is not None


def matches_uuid(value: str) -> bool:
    return UUID_PATTERN.fullmatch(value) is not None


def matches_driver_ref(value: str) -> bool:
    return DRIVER_REF_PATTERN.fullmatch(value) is not None


# ---------------------------------------------------------------------------
# Datos sintéticos
# ---------------------------------------------------------------------------


def synth_uuid(n: int, version: int = 4) -> str:
    """UUID sintético obvio: ceros, versión y variante RFC 9562, y `n` al final."""
    return f"00000000-0000-{version}000-8000-{n:012x}"


EVENT_ID = synth_uuid(1)
BOOT_ID = synth_uuid(2)
SESSION_ID = synth_uuid(3)
INCIDENT_ID = synth_uuid(4)
SOURCE_EVENT_ID = synth_uuid(5)
ACTION_EVENT_ID = synth_uuid(6)
WINDOW_ID = synth_uuid(7)
EVIDENCE_ID = synth_uuid(8)

DRIVER_REF = "drv-" + "0" * 31 + "1"
OPERATOR_REF = "opr-" + "0" * 31 + "2"
HEX64 = "0" * 63 + "1"


def synthetic_pin() -> str:
    """PIN obviamente sintético; se arma en ejecución para no dejar `pin` literal."""
    return "0" * 4


def synthetic_nfc_uids() -> list[str]:
    """UID crudos sintéticos de 4, 7 y 10 bytes (todo ceros salvo el fabricante 0x04)."""
    return ["04" + "00" * 3, "04" + "00" * 6, "04" + "00" * 9]


VALID_PAYLOADS: dict[str, dict[str, Any]] = {
    "door.opened": {"door": "driver", "sensor_id": "door-driver"},
    "door.closed": {"door": "cargo", "sensor_id": "door-cargo"},
    "identity.authenticated": {
        "driver_ref": DRIVER_REF,
        "method": "nfc_pin",
        "session_id": SESSION_ID,
    },
    "identity.failed": {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1},
    "panic.pressed": {"input_id": "panic-under-dash", "mode": "silent"},
    "tamper.detected": {"sensor_id": "enclosure-1", "kind": "enclosure_open"},
    "power.main_lost": {"main_voltage_mv": 0, "backup_soc_pct": 90},
    "power.main_restored": {"main_voltage_mv": 24000, "backup_soc_pct": 90},
    "power.low_battery": {"main_voltage_mv": None, "backup_soc_pct": 5},
    "connectivity.cellular_lost": {"link": "cellular", "signal_dbm": None},
    "connectivity.gnss_lost": {"link": "gnss", "signal_dbm": None},
    "connectivity.restored": {"link": "cellular", "signal_dbm": -80},
    "motion.changed": {"moving": True, "speed_kph": 42.5},
    "ignition.changed": {"ignition_on": True},
    "camera.person_detected": {
        "camera_id": "cam-cabin",
        "confidence": 0.8,
        "bbox": [0.1, 0.1, 0.5, 0.9],
        "model_id": "person-det@0123456789ab",
    },
    "incident.action": {
        "incident_id": INCIDENT_ID,
        "action": "close",
        "actor_kind": "operator",
        "actor_ref": OPERATOR_REF,
        "session_id": SESSION_ID,
        "channel": "remote_signed",
    },
    "maintenance.window_opened": {
        "window_id": WINDOW_ID,
        "authorized_by": OPERATOR_REF,
        "expires_at": "2026-01-01T02:00:00Z",
        "reason": "repair",
    },
    "maintenance.window_closed": {"window_id": WINDOW_ID, "reason": "expired"},
    "config.applied": {"config_version": 1, "sha256": HEX64, "signed_by": "key-sim-config"},
    "device.sensor_fault": {"sensor_id": "door-driver", "fault": "stuck"},
    "security.state_changed": {
        "dimension": "connectivity",
        "from_state": "ONLINE",
        "to_state": "DEGRADED",
        "rule_id": "R-020",
        "rule_version": 1,
        "cause_event_ids": [SOURCE_EVENT_ID],
    },
    "incident.created": {
        "incident_id": INCIDENT_ID,
        "kind": "panic",
        "severity": "critical",
        "status": "open",
        "security_state": "INCIDENT",
        "rule_id": "R-001",
        "rule_version": 1,
        "source_event_ids": [SOURCE_EVENT_ID],
    },
    "incident.updated": {
        "incident_id": INCIDENT_ID,
        "kind": "panic",
        "severity": "critical",
        "status": "closed",
        "security_state": "RECOVERY",
        "source_event_ids": [SOURCE_EVENT_ID, ACTION_EVENT_ID],
        "action_event_id": ACTION_EVENT_ID,
    },
    "evidence.ready": {
        "incident_id": INCIDENT_ID,
        "evidence_id": EVIDENCE_ID,
        "media_type": "video/mp4",
        "size_bytes": 1024,
        "sha256": HEX64,
        "encrypted": True,
        "key_ref": "key-sim-clip",
    },
    "device.heartbeat": {
        "uptime_s": 3600,
        "security_state": "NORMAL",
        "connectivity_state": "ONLINE",
        "power_state": "MAIN",
        "health_state": "HEALTHY",
        "config_version": 1,
        "outbox_backlog": 0,
    },
}


def default_source(event_type: str) -> str:
    allowed = SCHEMA_ALLOWED_SOURCES[event_type]
    for preferred in ("simulation", "edge"):
        if preferred in allowed:
            return preferred
    return sorted(allowed)[0]


DELETE = object()


def make_event(
    event_type: str = "ignition.changed",
    payload: Mapping[str, Any] | None = None,
    *,
    payload_overrides: Mapping[str, Any] | None = None,
    **envelope: Any,
) -> dict[str, Any]:
    """Arma un evento válido (dict) y aplica cambios.

    `payload_overrides` y `envelope` aceptan `DELETE` como valor para quitar la clave.
    """
    body = copy.deepcopy(dict(payload) if payload is not None else VALID_PAYLOADS[event_type])
    for key, value in (payload_overrides or {}).items():
        if value is DELETE:
            body.pop(key, None)
        else:
            body[key] = value
    event: dict[str, Any] = {
        "schema_version": "1.0",
        "event_id": EVENT_ID,
        "tenant_id": "sim-tenant",
        "device_id": "sim-device-01",
        "vehicle_id": "sim-vehicle-01",
        "boot_id": BOOT_ID,
        "sequence": 0,
        "occurred_at": "2026-01-01T00:00:00Z",
        "clock_uncertainty_ms": 0,
        "event_type": event_type,
        "source": default_source(event_type) if event_type in SCHEMA_ALLOWED_SOURCES else "edge",
        "payload": body,
    }
    for key, value in envelope.items():
        if value is DELETE:
            event.pop(key, None)
        else:
            event[key] = value
    return event


def to_plain(value: Any) -> Any:
    """Convierte mapeos y secuencias inmutables a dict/list para comparar con JSON."""
    if isinstance(value, Mapping):
        return {k: to_plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [to_plain(v) for v in value]
    return value


# ---------------------------------------------------------------------------
# Ejemplos y escenarios del repo
# ---------------------------------------------------------------------------


def _read_expect(path: Path) -> tuple[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return lines[0].strip(), (lines[1].strip() if len(lines) > 1 else "")


VALID_EXAMPLES = sorted((EXAMPLES_DIR / "valid").glob("*.json"))
INVALID_EXAMPLES = sorted((EXAMPLES_DIR / "invalid").glob("*.json"))
INVALID_SCENARIOS = sorted((EXAMPLES_DIR / "scenarios-invalid").glob("*.json"))
SCENARIO_FILES = sorted(SCENARIOS_DIR.glob("*.json"))


def expect_for(path: Path) -> tuple[str, str]:
    """(ruta JSON esperada, fragmento de mensaje) del `.expect` hermano."""
    return _read_expect(path.with_suffix(".expect"))


# ---------------------------------------------------------------------------
# Sprint 2: eventos ya validados para el journal (SPRINT-02-PLAN §4)
# ---------------------------------------------------------------------------


def boot_uuid(n: int) -> UUID:
    """`boot_id` sintético (UUID v4 con ceros) para abrir un store."""
    return UUID(synth_uuid(0xB000 + n))


def journal_event(
    n: int,
    *,
    sequence: int | None = None,
    device_id: str = "sim-device-01",
    event_type: str = "ignition.changed",
    payload: Mapping[str, Any] | None = None,
    boot: int = 0,
    event_id: str | None = None,
    **envelope: Any,
) -> Any:
    """`GuardianEvent` válido y sintético; `n` fija el `event_id` y, por defecto, la secuencia.

    Se importa `validate_event` aquí para que el resto de la suite del Sprint 1 no dependa
    de este helper.
    """
    from guardian_contracts import validate_event

    data = make_event(
        event_type,
        payload,
        event_id=event_id if event_id is not None else synth_uuid(0xE000 + n),
        boot_id=synth_uuid(0xB000 + boot),
        device_id=device_id,
        sequence=n if sequence is None else sequence,
        **envelope,
    )
    return validate_event(data)


# ---------------------------------------------------------------------------
# Oráculo independiente: jsonschema con aserción de `format`
# ---------------------------------------------------------------------------


def _build_oracles() -> tuple[Callable[[Any], bool], Callable[[Any], bool]]:
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    resource = Resource.from_contents(EVENT_SCHEMA)
    registry = Registry().with_resources(
        [
            ("guardian-event.v1.schema.json", resource),
            (EVENT_SCHEMA_PATH.as_uri(), resource),
        ]
    )
    checker = Draft202012Validator.FORMAT_CHECKER
    event_validator = Draft202012Validator(EVENT_SCHEMA, format_checker=checker)
    scenario_validator = Draft202012Validator(
        SCENARIO_SCHEMA, format_checker=checker, registry=registry
    )
    return event_validator.is_valid, scenario_validator.is_valid


# ---------------------------------------------------------------------------
# Fixtures y parametrización
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def spec() -> SimpleNamespace:
    oracle_event, oracle_scenario = _build_oracles()
    return SimpleNamespace(
        repo_root=REPO_ROOT,
        event_schema=EVENT_SCHEMA,
        scenario_schema=SCENARIO_SCHEMA,
        event_types=EVENT_TYPES,
        sources=SOURCES,
        scenario_input_types=SCENARIO_INPUT_TYPES,
        derived_types=DERIVED_TYPES,
        doc_derived_types=DOC_DERIVED_TYPES,
        schema_allowed_sources=SCHEMA_ALLOWED_SOURCES,
        valid_payloads=VALID_PAYLOADS,
        make_event=make_event,
        default_source=default_source,
        DELETE=DELETE,
        to_plain=to_plain,
        load_json=_load_json,
        matches_utc=matches_utc,
        matches_uuid=matches_uuid,
        matches_driver_ref=matches_driver_ref,
        synth_uuid=synth_uuid,
        synthetic_pin=synthetic_pin,
        synthetic_nfc_uids=synthetic_nfc_uids,
        driver_ref=DRIVER_REF,
        operator_ref=OPERATOR_REF,
        valid_examples=VALID_EXAMPLES,
        invalid_examples=INVALID_EXAMPLES,
        invalid_scenarios=INVALID_SCENARIOS,
        scenario_files=SCENARIO_FILES,
        expect_for=expect_for,
        oracle_event_valid=oracle_event,
        oracle_scenario_valid=oracle_scenario,
        s06_path=SCENARIOS_DIR / "S06_dual_signal_loss_not_theft.json",
        scenarios_dir=SCENARIOS_DIR,
        journal_event=journal_event,
        boot_uuid=boot_uuid,
    )


def _ids(paths: list[Path]) -> list[str]:
    return [p.stem for p in paths]


_PARAMETRIZED: dict[str, tuple[list[Any], list[str] | None]] = {
    "valid_example_path": (list(VALID_EXAMPLES), _ids(VALID_EXAMPLES)),
    "invalid_example_path": (list(INVALID_EXAMPLES), _ids(INVALID_EXAMPLES)),
    "invalid_scenario_path": (list(INVALID_SCENARIOS), _ids(INVALID_SCENARIOS)),
    "scenario_path": (list(SCENARIO_FILES), _ids(SCENARIO_FILES)),
    "any_event_type": (list(EVENT_TYPES), None),
    "input_event_type": (list(SCENARIO_INPUT_TYPES), None),
    "derived_event_type": (list(DERIVED_TYPES), None),
    "any_source": (list(SOURCES), None),
}


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    for name, (values, ids) in _PARAMETRIZED.items():
        if name in metafunc.fixturenames:
            if not values:
                # Un directorio vacío no puede dar verde en falso (PR-0001 hallazgo 24/52).
                raise pytest.UsageError(f"No hay datos para parametrizar {name}")
            metafunc.parametrize(name, values, ids=ids)
