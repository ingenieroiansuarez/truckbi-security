"""INV-07 en el contrato: ningún evento lleva PIN, UID crudo de NFC, biometría, nombre
ni documento del conductor (METODOLOGIA §9, PROTOCOLO §1).

El schema solo mitiga: `additionalProperties: false` en todo payload y en el sobre,
y `driver_ref` = `drv-` + 32 hex. Estos tests verifican que `validate_event` y
`validate_scenario` aplican esa mitigación en todos los tipos.

Todos los valores "sensibles" son obviamente sintéticos (ceros) y se arman en
ejecución. Limitación documentada (PROTOCOLO §1): un valor sensible dentro de un
`id` libre (p. ej. `sensor_id`) no lo detecta el schema; no se prueba aquí.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from guardian_contracts import ContractViolation, validate_event, validate_scenario

pytestmark = pytest.mark.spec

SENSITIVE_KEYS = [
    "pin",
    "PIN",
    "pin_code",
    "nfc_uid",
    "card_uid",
    "uid",
    "driver_name",
    "name",
    "document",
    "document_number",
    "biometric",
    "fingerprint",
]


def _paths(exc: pytest.ExceptionInfo[ContractViolation]) -> set[str]:
    return {i.path for i in exc.value.issues}


def _sensitive_values(spec: SimpleNamespace) -> list[str]:
    return [spec.synthetic_pin(), *spec.synthetic_nfc_uids()]


@pytest.mark.parametrize("key", SENSITIVE_KEYS)
def test_sensitive_key_in_any_payload_is_rejected(
    spec: SimpleNamespace, any_event_type: str, key: str
) -> None:
    for value in _sensitive_values(spec):
        obj = spec.make_event(any_event_type, payload_overrides={key: value})
        with pytest.raises(ContractViolation) as info:
            validate_event(obj)
        assert "$.payload" in _paths(info)


@pytest.mark.parametrize("key", SENSITIVE_KEYS)
def test_sensitive_key_in_envelope_is_rejected(spec: SimpleNamespace, key: str) -> None:
    obj = spec.make_event(**{key: spec.synthetic_pin()})
    with pytest.raises(ContractViolation) as info:
        validate_event(obj)
    assert "$" in _paths(info)


def _non_pseudonym_driver_refs(spec: SimpleNamespace) -> list[str]:
    pin = spec.synthetic_pin()
    uids = spec.synthetic_nfc_uids()
    hex32 = "0" * 31 + "1"
    return [
        *uids,
        *(u.upper() for u in uids),
        ":".join(uids[1][i : i + 2] for i in range(0, len(uids[1]), 2)),
        pin,
        "drv-" + pin,
        "drv-" + uids[1],
        "drv-" + hex32[:-1],  # 31 hex
        "drv-" + hex32 + "0",  # 33 hex
        "drv-" + hex32.upper().replace("1", "A"),
        "DRV-" + hex32,
        "opr-" + hex32,
        "drv_" + hex32,
        "drv-" + hex32 + "\n",
        "drv-" + hex32 + " " + pin,
        " drv-" + hex32,
        "drv-" + "g" * 32,
        "",
    ]


def test_driver_ref_must_be_a_pseudonym(spec: SimpleNamespace) -> None:
    for value in _non_pseudonym_driver_refs(spec):
        assert not spec.matches_driver_ref(value)
        obj = spec.make_event("identity.authenticated", payload_overrides={"driver_ref": value})
        with pytest.raises(ContractViolation) as info:
            validate_event(obj)
        assert "$.payload.driver_ref" in _paths(info), value


def test_driver_actor_ref_must_be_a_pseudonym(spec: SimpleNamespace) -> None:
    for value in _non_pseudonym_driver_refs(spec):
        obj = spec.make_event(
            "incident.action",
            payload_overrides={
                "action": "acknowledge",
                "actor_kind": "driver",
                "actor_ref": value,
                "channel": "local",
            },
        )
        with pytest.raises(ContractViolation) as info:
            validate_event(obj)
        assert "$.payload.actor_ref" in _paths(info), value


def test_operator_refs_must_be_pseudonyms(spec: SimpleNamespace) -> None:
    for raw in [*spec.synthetic_nfc_uids(), spec.synthetic_pin(), "opr-" + "0" * 31]:
        obj = spec.make_event("incident.action", payload_overrides={"actor_ref": raw})
        with pytest.raises(ContractViolation) as info:
            validate_event(obj)
        assert "$.payload.actor_ref" in _paths(info)
        obj = spec.make_event("maintenance.window_opened", payload_overrides={"authorized_by": raw})
        with pytest.raises(ContractViolation) as info:
            validate_event(obj)
        assert "$.payload.authorized_by" in _paths(info)


def test_valid_pseudonym_is_accepted(spec: SimpleNamespace) -> None:
    event = validate_event(spec.make_event("identity.authenticated"))
    assert spec.to_plain(event.payload)["driver_ref"] == spec.driver_ref


def test_rejection_does_not_echo_sensitive_values(spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD A-13: la API no dice si `Issue.message` puede citar el valor rechazado.

    Interpretación asumida (INV-07: ningún log contiene PIN ni UID): el texto de la
    violación, que normalmente acaba en un log, no repite el valor sensible. jsonschema
    sí lo repite por defecto ("'…' does not match …").
    """
    for value in _sensitive_values(spec):
        cases = [
            spec.make_event("identity.authenticated", payload_overrides={"driver_ref": value}),
            spec.make_event("identity.failed", payload_overrides={"pin": value}),
        ]
        for obj in cases:
            with pytest.raises(ContractViolation) as info:
                validate_event(obj)
            text = " ".join(
                [str(info.value), repr(info.value)] + [i.message for i in info.value.issues]
            )
            text += " ".join(i.path for i in info.value.issues)
            assert value not in text, text


_declared_payload_keys: set[str] = set()


def _declared(spec: SimpleNamespace) -> set[str]:
    if not _declared_payload_keys:
        for name, schema in spec.event_schema["$defs"].items():
            if name.startswith("payload_"):
                _declared_payload_keys.update(schema.get("properties", {}))
    return _declared_payload_keys


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(data=st.data(), key=st.text(min_size=1, max_size=30), value=st.text(max_size=30))
def test_property_any_undeclared_payload_key_is_rejected(
    spec: SimpleNamespace, data: st.DataObject, key: str, value: str
) -> None:
    event_type = data.draw(st.sampled_from(spec.event_types))
    if key in spec.valid_payloads[event_type] or key in _declared(spec):
        return
    obj = spec.make_event(event_type, payload_overrides={key: value})
    with pytest.raises(ContractViolation):
        validate_event(obj)


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    value=st.one_of(
        st.text(max_size=48),
        st.from_regex(re.compile(r"\Adrv-[0-9a-fA-F]{28,36}\s?\Z")),
        st.from_regex(re.compile(r"\A[0-9a-f]{8,20}\Z")),
    )
)
def test_property_driver_ref_accepts_only_the_pseudonym_format(
    spec: SimpleNamespace, value: str
) -> None:
    obj = spec.make_event("identity.authenticated", payload_overrides={"driver_ref": value})
    if spec.matches_driver_ref(value):
        validate_event(obj)
    else:
        with pytest.raises(ContractViolation):
            validate_event(obj)


def test_scenario_payload_rejects_sensitive_key_and_raw_uid(spec: SimpleNamespace) -> None:
    obj = spec.load_json(spec.s06_path)
    obj["events"][0]["payload"]["pin"] = spec.synthetic_pin()
    with pytest.raises(ContractViolation) as info:
        validate_scenario(obj)
    assert "$.events[0].payload" in _paths(info)

    obj = spec.load_json(spec.s06_path)
    obj["invariants"] = ["INV-02", "INV-07"]
    obj["events"].append(
        {
            "at_seconds": 20,
            "event_type": "identity.authenticated",
            "payload": {
                "driver_ref": spec.synthetic_nfc_uids()[1],
                "method": "nfc_pin",
                "session_id": spec.synth_uuid(9),
            },
        }
    )
    with pytest.raises(ContractViolation) as info:
        validate_scenario(obj)
    assert "$.events[2].payload.driver_ref" in _paths(info)


def test_schema_payloads_are_all_closed(spec: SimpleNamespace) -> None:
    """Guardia del propio schema: si alguien abre un payload, INV-07 pierde su mitigación."""
    assert spec.event_schema["additionalProperties"] is False
    for name, schema in spec.event_schema["$defs"].items():
        if name.startswith("payload_"):
            assert schema.get("additionalProperties") is False, name
