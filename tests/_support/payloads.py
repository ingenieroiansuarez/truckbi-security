"""Payloads válidos y sintéticos por tipo de evento de entrada (compartidos por los tests)."""

from __future__ import annotations

# Un payload válido por cada tipo de entrada (datos sintéticos).
PAYLOADS: dict[str, dict[str, object]] = {
    "door.opened": {"door": "driver", "sensor_id": "door-driver-1"},
    "door.closed": {"door": "cargo", "sensor_id": "door-cargo-1"},
    "identity.authenticated": {
        "driver_ref": "drv-" + "0" * 32,
        "method": "nfc_pin",
        "session_id": "00000000-0000-4000-8000-000000000001",
    },
    "identity.failed": {"method": "nfc_pin", "reason": "bad_pin", "attempt_count": 1},
    "panic.pressed": {"input_id": "panic-1", "mode": "silent"},
    "tamper.detected": {"sensor_id": "enclosure-1", "kind": "enclosure_open"},
    "power.main_lost": {"main_voltage_mv": 0, "backup_soc_pct": 90},
    "power.main_restored": {"main_voltage_mv": 24000, "backup_soc_pct": 89},
    "power.low_battery": {"main_voltage_mv": None, "backup_soc_pct": 10},
    "connectivity.cellular_lost": {"link": "cellular", "signal_dbm": None},
    "connectivity.gnss_lost": {"link": "gnss"},
    "connectivity.restored": {"link": "gnss", "signal_dbm": -90},
    "motion.changed": {"moving": True, "speed_kph": 42.5},
    "ignition.changed": {"ignition_on": False},
    "camera.person_detected": {
        "camera_id": "cam-cabin-1",
        "confidence": 0.91,
        "bbox": [0.1, 0.1, 0.5, 0.9],
        "model_id": "detector-sim@0123456789ab",
    },
    "incident.action": {
        "incident_id": "00000000-0000-4000-8000-000000000002",
        "action": "acknowledge",
        "actor_kind": "driver",
        "actor_ref": "drv-" + "1" * 32,
        "session_id": "00000000-0000-4000-8000-000000000003",
        "channel": "local",
    },
    "maintenance.window_opened": {
        "window_id": "00000000-0000-4000-8000-000000000004",
        "authorized_by": "opr-" + "2" * 32,
        "expires_at": "2026-01-01T08:00:00Z",
        "reason": "inspection",
    },
    "maintenance.window_closed": {
        "window_id": "00000000-0000-4000-8000-000000000004",
        "reason": "expired",
    },
    "config.applied": {"config_version": 2, "sha256": "f" * 64, "signed_by": "key-sim-1"},
    "clock.tick": {"due_at": "2026-01-01T00:02:00Z"},
}
