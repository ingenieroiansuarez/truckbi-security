"""Especificación de `validate_scenario`, `load_scenario` y del modelo `Scenario`
(SPRINT-01-PLAN §4.3, ESCENARIOS.md §1, `scenario.v1.schema.json`).

Cubre: cada escenario del repo es válido y su modelo conserva los datos; cada
escenario inválido de ejemplo falla con la ruta de su `.expect`; la regla que el
schema no puede expresar (`incidents.count >= len(kinds)`); un escenario no puede
inyectar eventos derivados; fuente por tipo; payloads validados con `format`;
INV-01 (`vehicle_actuator_commands: 0`) e INV-02 (escenarios de pérdida de señal);
errores de archivo como `ContractViolation`; inmutabilidad.
"""

from __future__ import annotations

import contextlib
import copy
import json
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from guardian_contracts import (
    DERIVED_EVENT_TYPES,
    ContractViolation,
    Issue,
    Scenario,
    load_scenario,
    validate_scenario,
)

pytestmark = pytest.mark.spec


def _base(spec: SimpleNamespace) -> dict[str, Any]:
    data: dict[str, Any] = spec.load_json(spec.s06_path)
    return data


def _violation(obj: object) -> ContractViolation:
    with pytest.raises(ContractViolation) as info:
        validate_scenario(obj)
    assert info.value.issues
    for issue in info.value.issues:
        assert isinstance(issue, Issue)
        assert issue.path.startswith("$")
    return info.value


def _paths(exc: ContractViolation) -> set[str]:
    return {i.path for i in exc.issues}


def _non_signal_loss(spec: SimpleNamespace) -> dict[str, Any]:
    """Escenario válido que no es de pérdida de señal (id libre de la regla INV-02)."""
    obj = _base(spec)
    obj["id"] = "S03"
    obj["name"] = "unauthorized_entry_parked"
    obj["invariants"] = ["INV-01", "INV-03"]
    obj["context"] = {"parked": True, "maintenance_window": False, "driver_authenticated": False}
    obj["events"] = [
        {
            "at_seconds": 5,
            "event_type": "door.opened",
            "payload": {"door": "driver", "sensor_id": "door-driver"},
        }
    ]
    obj["expect"] = {
        "final": {"security": "ALERT"},
        "security_never": ["INCIDENT"],
        "incidents": {"count": 1, "kinds": ["unauthorized_entry"]},
        "vehicle_actuator_commands": 0,
    }
    return obj


# ---------------------------------------------------------------------------
# Escenarios del repo
# ---------------------------------------------------------------------------


def test_repo_scenario_loads_and_validates(spec: SimpleNamespace, scenario_path: Path) -> None:
    raw = spec.load_json(scenario_path)
    from_file = load_scenario(scenario_path)
    from_obj = validate_scenario(copy.deepcopy(raw))
    assert isinstance(from_file, Scenario)
    for scenario in (from_file, from_obj):
        assert scenario.id == raw["id"]
        assert scenario.name == raw["name"]
        assert scenario.seed == raw["seed"]
        assert list(scenario.invariants) == raw["invariants"]
        assert spec.to_plain(scenario.expect) == raw["expect"]
        assert spec.to_plain(scenario.raw) == raw
        assert isinstance(scenario.events, tuple)
        assert len(scenario.events) == len(raw["events"])


def test_repo_scenario_file_name_matches_id_and_name(scenario_path: Path) -> None:
    scenario = load_scenario(scenario_path)
    assert scenario_path.name == f"{scenario.id}_{scenario.name}.json"


def test_s06_events_are_exposed_in_file_order(spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD A-14: `index` se asume base 0 (como `$.events[0]`) y en orden de archivo."""
    scenario = load_scenario(spec.s06_path)
    first, second = scenario.events
    assert (first.index, second.index) == (0, 1)
    assert (first.at_seconds, second.at_seconds) == (10, 12)
    assert (first.event_type, second.event_type) == (
        "connectivity.gnss_lost",
        "connectivity.cellular_lost",
    )
    assert spec.to_plain(first.payload) == {"link": "gnss", "signal_dbm": None}
    assert first.source is None
    assert first.fault is None


def test_events_keep_file_order_even_if_unsorted(spec: SimpleNamespace) -> None:
    """El orden por `at_seconds` lo aplica el runner (§4.5), no el modelo (A-14)."""
    obj = _base(spec)
    obj["events"].reverse()
    scenario = validate_scenario(obj)
    assert [e.at_seconds for e in scenario.events] == [12, 10]
    assert [e.index for e in scenario.events] == [0, 1]


def test_source_and_fault_are_exposed(spec: SimpleNamespace) -> None:
    obj = _base(spec)
    obj["events"][0]["source"] = "teltonika"
    obj["events"][1]["fault"] = "duplicate"
    obj["events"][1]["at_seconds"] = 12.5
    scenario = validate_scenario(obj)
    assert scenario.events[0].source == "teltonika"
    assert scenario.events[0].fault is None
    assert scenario.events[1].source is None
    assert scenario.events[1].fault == "duplicate"
    assert scenario.events[1].at_seconds == 12.5


# ---------------------------------------------------------------------------
# Escenarios inválidos de ejemplo
# ---------------------------------------------------------------------------


def test_invalid_scenario_example_fails_with_expected_path(
    spec: SimpleNamespace, invalid_scenario_path: Path
) -> None:
    raw = spec.load_json(invalid_scenario_path)
    expected_path, _ = spec.expect_for(invalid_scenario_path)
    exc = _violation(raw)
    assert expected_path in _paths(exc), (expected_path, exc.issues)
    with pytest.raises(ContractViolation):
        load_scenario(invalid_scenario_path)


# ---------------------------------------------------------------------------
# count >= len(kinds) (lo que el schema no puede expresar)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("count", "kinds", "valid"),
    [
        (0, None, True),
        (0, [], True),
        (1, ["unauthorized_entry"], True),
        (2, ["unauthorized_entry"], True),
        (3, None, True),
        (2, ["unauthorized_entry", "tamper"], True),
        (4, ["panic", "unauthorized_entry", "tamper", "power_cut"], True),
        (1, ["unauthorized_entry", "tamper"], False),
        (3, ["panic", "unauthorized_entry", "tamper", "power_cut"], False),
        (0, ["panic"], False),
    ],
)
def test_incident_count_must_cover_kinds(
    spec: SimpleNamespace, count: int, kinds: list[str] | None, valid: bool
) -> None:
    obj = _non_signal_loss(spec)
    obj["expect"]["incidents"] = {"count": count}
    if kinds is not None:
        obj["expect"]["incidents"]["kinds"] = kinds
    if valid:
        scenario = validate_scenario(obj)
        assert spec.to_plain(scenario.expect)["incidents"]["count"] == count
    else:
        exc = _violation(obj)
        assert any(p.startswith("$.expect.incidents") for p in _paths(exc)), exc.issues


def test_count_rule_also_applies_to_load_scenario(spec: SimpleNamespace, tmp_path: Path) -> None:
    obj = _non_signal_loss(spec)
    obj["expect"]["incidents"] = {"count": 1, "kinds": ["panic", "tamper"]}
    path = tmp_path / "S03_unauthorized_entry_parked.json"
    path.write_text(json.dumps(obj), encoding="utf-8")
    with pytest.raises(ContractViolation):
        load_scenario(path)


# ---------------------------------------------------------------------------
# Eventos del escenario
# ---------------------------------------------------------------------------


def test_scenario_cannot_inject_derived_event(
    spec: SimpleNamespace, derived_event_type: str
) -> None:
    assert derived_event_type in DERIVED_EVENT_TYPES
    obj = _base(spec)
    obj["events"].append(
        {
            "at_seconds": 20,
            "event_type": derived_event_type,
            "payload": spec.valid_payloads[derived_event_type],
            "source": "edge",
        }
    )
    exc = _violation(obj)
    assert "$.events[2].event_type" in _paths(exc)


def test_scenario_source_must_be_allowed_for_type(
    spec: SimpleNamespace, input_event_type: str, any_source: str
) -> None:
    obj = _non_signal_loss(spec)
    obj["events"] = [
        {
            "at_seconds": 1,
            "event_type": input_event_type,
            "payload": spec.valid_payloads[input_event_type],
            "source": any_source,
        }
    ]
    if any_source in spec.schema_allowed_sources[input_event_type]:
        assert validate_scenario(obj).events[0].source == any_source
    else:
        exc = _violation(obj)
        assert "$.events[0].source" in _paths(exc)


def test_scenario_accepts_every_input_type_without_source(
    spec: SimpleNamespace, input_event_type: str
) -> None:
    obj = _non_signal_loss(spec)
    obj["events"] = [
        {
            "at_seconds": 0,
            "event_type": input_event_type,
            "payload": spec.valid_payloads[input_event_type],
        }
    ]
    event = validate_scenario(obj).events[0]
    assert event.event_type == input_event_type
    assert event.source is None
    assert spec.to_plain(event.payload) == spec.valid_payloads[input_event_type]


def test_scenario_payload_is_validated_with_format(spec: SimpleNamespace) -> None:
    obj = _non_signal_loss(spec)
    payload = dict(spec.valid_payloads["maintenance.window_opened"])
    payload["expires_at"] = "2026-02-30T00:00:00Z"
    obj["events"] = [
        {"at_seconds": 0, "event_type": "maintenance.window_opened", "payload": payload}
    ]
    exc = _violation(obj)
    assert "$.events[0].payload.expires_at" in _paths(exc)


def test_scenario_payload_follows_event_rules(spec: SimpleNamespace) -> None:
    obj = _non_signal_loss(spec)
    obj["events"] = [
        {"at_seconds": 0, "event_type": "connectivity.cellular_lost", "payload": {"link": "gnss"}}
    ]
    assert "$.events[0].payload.link" in _paths(_violation(obj))
    obj = _non_signal_loss(spec)
    driver_close = dict(spec.valid_payloads["incident.action"])
    driver_close.update({"actor_kind": "driver", "actor_ref": spec.driver_ref, "channel": "local"})
    obj["events"] = [{"at_seconds": 0, "event_type": "incident.action", "payload": driver_close}]
    assert "$.events[0].payload.action" in _paths(_violation(obj))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("at_seconds", -1),
        ("at_seconds", -0.001),
        ("at_seconds", True),
        ("at_seconds", "10"),
        ("at_seconds", None),
        ("fault", "kill_engine"),
        ("source", "cloud"),
        ("extra", 1),
    ],
)
def test_event_field_limits(spec: SimpleNamespace, field: str, value: Any) -> None:
    obj = _base(spec)
    obj["events"][0][field] = value
    exc = _violation(obj)
    assert any(p.startswith("$.events[0]") for p in _paths(exc)), exc.issues


def test_at_seconds_zero_and_fraction_are_valid(spec: SimpleNamespace) -> None:
    obj = _base(spec)
    obj["events"][0]["at_seconds"] = 0
    obj["events"][1]["at_seconds"] = 0.25
    scenario = validate_scenario(obj)
    assert [e.at_seconds for e in scenario.events] == [0, 0.25]


def test_at_seconds_nan_is_rejected(spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD A-11 (igual que en eventos): `NaN` de Python se rechaza."""
    obj = _base(spec)
    obj["events"][0]["at_seconds"] = float("nan")
    _violation(obj)


def test_empty_events_is_rejected(spec: SimpleNamespace) -> None:
    obj = _base(spec)
    obj["events"] = []
    assert "$.events" in _paths(_violation(obj))


# ---------------------------------------------------------------------------
# Campos de nivel superior
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "field",
    [
        "scenario_version",
        "id",
        "name",
        "description",
        "seed",
        "invariants",
        "initial",
        "context",
        "events",
        "expect",
    ],
)
def test_missing_required_top_level_field(spec: SimpleNamespace, field: str) -> None:
    obj = _base(spec)
    del obj[field]
    assert "$" in _paths(_violation(obj))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("scenario_version", "2.0"),
        ("scenario_version", "1.0\n"),
        ("id", "S6"),
        ("id", "S100"),
        ("id", "s06"),
        ("id", "S06\n"),
        ("name", "Dual"),
        ("name", "ab"),
        ("name", "dual signal"),
        ("description", "corta"),
        ("seed", -1),
        ("seed", True),
        ("seed", 1.5),
        ("seed", "123"),
        ("invariants", []),
        ("invariants", ["INV-08"]),
        ("invariants", ["INV-02", "INV-02"]),
        ("invariants", ["INV-2"]),
        ("unknown", 1),
    ],
)
def test_top_level_field_limits(spec: SimpleNamespace, field: str, value: Any) -> None:
    obj = _base(spec)
    obj[field] = value
    exc = _violation(obj)
    assert f"$.{field}" in _paths(exc) or "$" in _paths(exc), exc.issues


def test_large_seed_is_accepted(spec: SimpleNamespace) -> None:
    obj = _base(spec)
    obj["seed"] = 2**64 + 1
    assert validate_scenario(obj).seed == 2**64 + 1


@pytest.mark.parametrize(
    ("section", "change"),
    [
        ("initial", {"security": "PANIC"}),
        ("initial", {"health": None}),
        ("context", {"parked": "yes"}),
        ("context", {"engine_cut": True}),
    ],
)
def test_initial_and_context_limits(
    spec: SimpleNamespace, section: str, change: dict[str, Any]
) -> None:
    obj = _base(spec)
    obj[section].update(change)
    assert any(p.startswith(f"$.{section}") for p in _paths(_violation(obj)))


@pytest.mark.parametrize("missing", ["security", "connectivity", "power", "health"])
def test_initial_requires_all_four_dimensions(spec: SimpleNamespace, missing: str) -> None:
    obj = _base(spec)
    del obj["initial"][missing]
    assert "$.initial" in _paths(_violation(obj))


@pytest.mark.parametrize("missing", ["parked", "maintenance_window", "driver_authenticated"])
def test_context_is_complete(spec: SimpleNamespace, missing: str) -> None:
    obj = _base(spec)
    del obj["context"][missing]
    assert "$.context" in _paths(_violation(obj))


# ---------------------------------------------------------------------------
# Invariantes en el schema de escenarios
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [1, -1, None, "0", True])
def test_vehicle_actuator_commands_must_be_zero_inv01(spec: SimpleNamespace, value: Any) -> None:
    obj = _base(spec)
    obj["expect"]["vehicle_actuator_commands"] = value
    assert "$.expect.vehicle_actuator_commands" in _paths(_violation(obj))


def test_vehicle_actuator_commands_is_required_inv01(spec: SimpleNamespace) -> None:
    obj = _base(spec)
    del obj["expect"]["vehicle_actuator_commands"]
    assert "$.expect" in _paths(_violation(obj))


@pytest.mark.parametrize("scenario_id", ["S04", "S05", "S06", "S15", "S20"])
def test_signal_loss_scenarios_must_declare_inv02(spec: SimpleNamespace, scenario_id: str) -> None:
    obj = _base(spec)
    obj["id"] = scenario_id
    obj["invariants"] = ["INV-01", "INV-04"]
    assert "$.invariants" in _paths(_violation(obj))


@pytest.mark.parametrize("scenario_id", ["S04", "S05", "S06", "S15", "S20"])
@pytest.mark.parametrize("final", ["SUSPICIOUS", "ALERT", "INCIDENT", "RECOVERY"])
def test_signal_loss_scenarios_must_end_normal_inv02(
    spec: SimpleNamespace, scenario_id: str, final: str
) -> None:
    obj = _base(spec)
    obj["id"] = scenario_id
    obj["expect"]["final"]["security"] = final
    assert "$.expect.final.security" in _paths(_violation(obj))


@pytest.mark.parametrize(
    "never", [["ALERT"], ["INCIDENT"], ["SUSPICIOUS"], ["SUSPICIOUS", "ALERT"]]
)
def test_any_inv02_scenario_must_forbid_alert_and_incident(
    spec: SimpleNamespace, never: list[str]
) -> None:
    obj = _non_signal_loss(spec)
    obj["invariants"] = ["INV-01", "INV-02"]
    obj["expect"]["security_never"] = never
    assert "$.expect.security_never" in _paths(_violation(obj))


def test_inv02_scenario_with_both_forbidden_is_valid(spec: SimpleNamespace) -> None:
    obj = _non_signal_loss(spec)
    obj["invariants"] = ["INV-01", "INV-02"]
    obj["expect"]["final"] = {"security": "NORMAL"}
    obj["expect"]["security_never"] = ["ALERT", "INCIDENT", "SUSPICIOUS"]
    obj["expect"]["incidents"] = {"count": 0}
    validate_scenario(obj)


def test_final_must_include_security(spec: SimpleNamespace) -> None:
    obj = _non_signal_loss(spec)
    obj["expect"]["final"] = {"connectivity": "ONLINE"}
    assert "$.expect.final" in _paths(_violation(obj))


@pytest.mark.parametrize(
    "transition",
    [
        {"dimension": "security", "to": "OFFLINE"},
        {"dimension": "connectivity", "to": "NORMAL"},
        {"dimension": "power", "to": "DEGRADED"},
        {"dimension": "health", "to": "MAIN"},
        {"dimension": "brakes", "to": "ON"},
        {"dimension": "security"},
        {"dimension": "security", "to": "ALERT", "at_seconds": -1},
    ],
)
def test_transition_limits(spec: SimpleNamespace, transition: dict[str, Any]) -> None:
    obj = _non_signal_loss(spec)
    obj["expect"]["transitions"] = [transition]
    assert any(p.startswith("$.expect.transitions[0]") for p in _paths(_violation(obj)))


# ---------------------------------------------------------------------------
# Entradas hostiles y archivos
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [None, 0, "S06", [], (), b"{}", object()])
def test_non_object_scenario_is_rejected(bad: object) -> None:
    assert "$" in _paths(_violation(bad))


def test_load_scenario_invalid_json_is_contract_violation(tmp_path: Path) -> None:
    for i, content in enumerate([b"", b"{", b"\xff\xfe", b"NaN", b"[]", b'{"id": "S06",}']):
        path = tmp_path / f"bad{i}.json"
        path.write_bytes(content)
        with pytest.raises(ContractViolation):
            load_scenario(path)


def test_load_scenario_duplicate_keys_are_rejected(spec: SimpleNamespace, tmp_path: Path) -> None:
    """AMBIGÜEDAD A-15: el rechazo de claves duplicadas se documenta para `parse_event`.

    Interpretación asumida: también para escenarios, porque un `security_never`
    duplicado podría ocultar el que exige INV-02.
    """
    text = spec.s06_path.read_text(encoding="utf-8")
    marker = '"security_never": ['
    assert marker in text
    path = tmp_path / "S06_dual_signal_loss_not_theft.json"
    path.write_text(text.replace(marker, '"security_never": ["SUSPICIOUS"],\n    ' + marker, 1))
    with pytest.raises(ContractViolation):
        load_scenario(path)


def test_load_scenario_missing_file(tmp_path: Path) -> None:
    """AMBIGÜEDAD A-16: "errores como ContractViolation" no dice si incluye E/S.

    Se acepta `ContractViolation` o `OSError` (FileNotFoundError, IsADirectoryError).
    """
    with pytest.raises((ContractViolation, OSError)):
        load_scenario(tmp_path / "S99_missing.json")
    with pytest.raises((ContractViolation, OSError)):
        load_scenario(tmp_path)


# ---------------------------------------------------------------------------
# Inmutabilidad
# ---------------------------------------------------------------------------


def test_scenario_is_immutable(spec: SimpleNamespace) -> None:
    scenario = validate_scenario(_base(spec))
    for field, value in (("id", "S99"), ("seed", 1), ("events", ())):
        with pytest.raises((AttributeError, TypeError, ValueError)):
            setattr(scenario, field, value)
    event = scenario.events[0]
    with pytest.raises((AttributeError, TypeError, ValueError)):
        event.at_seconds = 0  # type: ignore[misc]


def test_scenario_does_not_alias_its_input(spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD A-07 aplicada a escenarios: mutar la entrada no cambia el modelo."""
    obj = _base(spec)
    scenario = validate_scenario(obj)
    obj["events"][0]["payload"]["link"] = "cellular"
    obj["expect"]["security_never"].clear()
    obj["seed"] = 0
    assert spec.to_plain(scenario.events[0].payload)["link"] == "gnss"
    assert spec.to_plain(scenario.expect)["security_never"] == ["ALERT", "INCIDENT"]
    assert spec.to_plain(scenario.raw)["seed"] == 123
    assert isinstance(scenario.expect, Mapping)


def test_scenario_payload_cannot_be_mutated_through_model(spec: SimpleNamespace) -> None:
    scenario = validate_scenario(_base(spec))
    payload: Any = scenario.events[0].payload
    raw: Any = scenario.raw
    for attempt in (
        lambda: payload.__setitem__("link", "cellular"),
        lambda: raw.__setitem__("seed", 0),
        lambda: raw["expect"]["security_never"].clear(),  # noqa: PLW0108 - acceso diferido
    ):
        with contextlib.suppress(TypeError, AttributeError, ValueError):
            attempt()
    assert spec.to_plain(scenario.events[0].payload)["link"] == "gnss"
    assert spec.to_plain(scenario.raw)["seed"] == 123
    assert spec.to_plain(scenario.raw)["expect"]["security_never"] == ["ALERT", "INCIDENT"]
