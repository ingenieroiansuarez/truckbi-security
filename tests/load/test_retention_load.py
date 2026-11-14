"""L7 (humo, G19): costo de la retención de ADR-0012 (PR B del Sprint 2).

Mide, sin umbral vinculante (U-11): la relación entre bytes lógicos del presupuesto y bytes
reales de la base, para dimensionar ``total_bytes`` a partir del SSD; el ritmo de una
inundación de ``identity.failed`` agregada; y el costo de compactar latidos. Lo que sí
se exige: nada se pierde y una inundación no crece en disco como los eventos guardados.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path

from _support.events import BOOT, make_event
from guardian_adapters.sqlite_store import ReceiptStatus, SqliteEventStore
from guardian_domain.retention import RetentionPolicy

FLOOD = 5_000
HEARTBEATS = 2_000


class _Clock:
    def now(self) -> datetime:
        return datetime(2026, 1, 1, tzinfo=UTC)


def _disk(db: Path) -> int:
    return sum(p.stat().st_size for p in db.parent.iterdir() if p.name.startswith(db.name))


def _wal(db: Path) -> int:
    wal = db.with_name(db.name + "-wal")
    return wal.stat().st_size if wal.exists() else 0


def _heartbeat(seq: int) -> object:
    payload = {
        "uptime_s": seq,
        "security_state": "NORMAL",
        "connectivity_state": "OFFLINE",
        "power_state": "MAIN",
        "health_state": "HEALTHY",
        "config_version": 1,
        "outbox_backlog": 0,
    }
    return make_event(seq, event_type="device.heartbeat", payload=payload, source="edge")


def test_flood_rate_and_footprint(tmp_path: Path) -> None:
    db = tmp_path / "flood" / "journal.sqlite3"
    payload = {"method": "nfc_pin", "reason": "locked_out", "attempt_count": 1}
    events = [
        make_event(s, event_type="identity.failed", payload=payload, source="edge")
        for s in range(FLOOD)
    ]
    with SqliteEventStore.open(db, boot_id=BOOT, clock=_Clock()) as store:
        start = time.perf_counter()
        for i in range(0, FLOOD, 50):
            receipts = store.receive_many(events[i : i + 50])
            assert all(r.status is not ReceiptStatus.REFUSED for r in receipts)
        elapsed = time.perf_counter() - start
        store.process_inbox()
        state = store.budget()
    result = {
        "flood_events": FLOOD,
        "events_per_s": round(FLOOD / elapsed),
        "aggregated": state.aggregated,
        "logical_bytes": state.used_bytes,
        "disk_bytes": _disk(db),
    }
    print(json.dumps(result))
    assert state.aggregated == FLOOD - RetentionPolicy().flood_individual_limit
    # Lo guardado son 20 eventos: el disco no crece como 5 000 eventos (≈ 2 MB).
    assert result["disk_bytes"] < 1_500_000, result


def test_logical_to_disk_ratio_and_compaction(tmp_path: Path) -> None:
    db = tmp_path / "beats" / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT, clock=_Clock()) as store:
        for i in range(0, HEARTBEATS, 100):
            store.receive_many([_heartbeat(s) for s in range(i, i + 100)])  # type: ignore[misc]
        store.process_inbox()
        logical = store.budget().used_bytes
        disk = _disk(db)
        main = db.stat().st_size
        wal = _wal(db)
        start = time.perf_counter()
        compacted = store.compact_heartbeats()
        elapsed = time.perf_counter() - start
        after_state = store.budget()
        after = after_state.used_bytes
    result = {
        "heartbeats": HEARTBEATS,
        "logical_bytes": logical,
        "disk_bytes": disk,
        "main_bytes": main,
        "wal_bytes": wal,
        "main_per_logical": round(main / logical, 2),
        "disk_per_logical": round(disk / logical, 2),
        "compaction_s": round(elapsed, 3),
        "logical_after": after,
    }
    print(json.dumps(result))
    assert compacted == HEARTBEATS
    # Solo quedan las filas de la compactación (CX-02), y son una fracción de lo liberado.
    assert after == after_state.by_class["compaction"]
    assert after < logical // 100, result
    # El WAL no se achica solo (sin ``journal_size_limit``): se informa aparte.
    assert result["main_per_logical"] < 4, result
