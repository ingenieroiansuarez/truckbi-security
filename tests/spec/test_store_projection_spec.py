"""Especificación de las lecturas nuevas del store para la proyección viva.

Fuente: SPRINT-03-PLAN §6.4:

- `journal_since(position: int = 0) -> Iterator[JournalEntry]`: filas del journal con
  `position > position`, en orden de `position` (orden de commit), revalidadas como
  `replay()`. `JournalEntry(position: int, event: GuardianEvent)`.
- `p0_conflict_marks() -> tuple[ConflictMark, ...]`: los eventos P0 de `p0_conflicts()` con
  `after_position`, la última `position` del journal cuando se registró la anomalía, y
  `reduce_after`, la posición tras la que se reduce: `after_position` si el inbox estaba
  vacío; si no, `None` mientras la última fila que llegó antes que ella siga en el inbox, y
  la última posición asignada cuando esa fila pasa al journal (o a la cuarentena)
  (ADV-0011-01). Migración 6: columnas `after_position`, `after_arrival` y `reduce_after`;
  las filas viejas quedan con la última `position` del journal al migrar (ADV-0011-12).
- `has_event(event_id: UUID) -> bool`: el `event_id` está en el journal o en el inbox.
  `event(event_id) -> GuardianEvent | None`: ese evento, revalidado.
- `last_position() -> int`, `rolled_back` y `journal_rows(position)` (como `journal_since`,
  también con la base vuelta atrás; ADV-0011-02).

Y ADR-0017 decisión 1 (orden de commit, no por dispositivo), ADR-0014 y ADR-0003.

La base de la versión 5 (`fixtures/store_v5/`) la generó el código del PR A con
`fixtures/store_v5/regenerate.py`; todo su contenido es sintético.

Las ambigüedades se marcan con `AMBIGÜEDAD S3B-NN` (lista en el informe del especificador).
Escrito por el especificador desde la documentación, sin mirar la implementación.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from guardian_adapters import sqlite_store
from guardian_contracts import serialize_event

pytestmark = pytest.mark.spec

SqliteEventStore = sqlite_store.SqliteEventStore
JournalCorrupted = sqlite_store.JournalCorrupted
FIXTURE_V5 = Path(__file__).resolve().parent / "fixtures" / "store_v5"


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "journal.db"


@pytest.fixture
def store(db: Path, spec: SimpleNamespace) -> Iterator[Any]:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as opened:
        yield opened


def _ev(spec: SimpleNamespace, n: int, **kwargs: Any) -> Any:
    return spec.journal_event(n, **kwargs)


def _panic(spec: SimpleNamespace, n: int, sequence: int) -> Any:
    return spec.journal_event(n, sequence=sequence, event_type="panic.pressed")


def _drain(store: Any) -> None:
    while store.process_inbox():
        pass


def _entries(store: Any, position: int | None = None) -> list[Any]:
    if position is None:
        return list(store.journal_since())
    return list(store.journal_since(position))


# ---------------------------------------------------------------------------
# Migración 6
# ---------------------------------------------------------------------------


# SPRINT-04-PLAN §4.2 añade la migración 7 (`outbox`): la versión exacta del esquema la fija
# `test_outbox_spec.py`; aquí se comprueba que la migración 6 sigue en su sitio y que una base
# nueva o migrada llega a la última versión (ninguna migración aplicada se reescribe, ADR-0014).


def test_migration_6_adds_the_conflict_positions() -> None:
    assert sqlite_store.LATEST_VERSION > 6
    migration = sqlite_store.MIGRATIONS[5]
    assert migration.version == 6
    for column in ("after_position", "after_arrival", "reduce_after"):
        assert column in migration.sql


def test_new_store_is_at_the_latest_version(store: Any) -> None:
    assert store.schema_version() == sqlite_store.LATEST_VERSION
    assert store.p0_conflict_marks() == ()


def _copy_v5(target: Path) -> Path:
    target.mkdir(parents=True, mode=0o700)
    for name in ("journal.db", "journal.db.writer"):
        shutil.copyfile(FIXTURE_V5 / name, target / name)
        os.chmod(target / name, 0o600)
    return target / "journal.db"


def test_fixture_is_a_version_5_store() -> None:
    """Sanidad: la base de prueba existe y es la del PR A (no se regeneró con código nuevo)."""
    assert (FIXTURE_V5 / "journal.db").is_file()
    assert (FIXTURE_V5 / "journal.db.writer").is_file()


def test_migration_6_marks_old_conflicts_after_the_last_position(
    tmp_path: Path, spec: SimpleNamespace
) -> None:
    path = _copy_v5(tmp_path / "data")
    with SqliteEventStore.open(path, boot_id=spec.boot_uuid(9)) as migrated:
        assert migrated.schema_version() == sqlite_store.LATEST_VERSION
        entries = _entries(migrated)
        assert [e.event.sequence for e in entries] == [0, 1, 2]
        last = entries[-1].position
        marks = migrated.p0_conflict_marks()
        # Los dos pánicos en conflicto, en orden de detección; el `door.opened` no es P0.
        assert [m.event.event_id for m in marks] == [
            UUID("00000000-0000-4000-8000-00000000e001"),
            UUID("00000000-0000-4000-8000-00000000e004"),
        ]
        assert [m.after_position for m in marks] == [last, last]
        # Cuarta pasada (§6.4, ADV-0011-12): al final del orden.
        assert [m.reduce_after for m in marks] == [last, last]
        assert [m.event for m in marks] == list(migrated.p0_conflicts().events)
        assert migrated.p0_conflicts().rolled_back is False


def test_migration_6_keeps_data_and_new_conflicts_get_their_position(
    tmp_path: Path, spec: SimpleNamespace
) -> None:
    path = _copy_v5(tmp_path / "data")
    with SqliteEventStore.open(path, boot_id=spec.boot_uuid(9)) as migrated:
        before = [serialize_event(e) for e in migrated.replay()]
        migrated.receive(_ev(spec, 50, sequence=3))
        _drain(migrated)
        newest = _entries(migrated)[-1].position
        migrated.receive(_panic(spec, 51, 3))
        marks = migrated.p0_conflict_marks()
        assert len(marks) == 3
        assert marks[-1].after_position == newest
        assert marks[0].after_position < newest
    with SqliteEventStore.open(path, boot_id=spec.boot_uuid(10)) as reopened:
        assert reopened.schema_version() == sqlite_store.LATEST_VERSION
        assert [serialize_event(e) for e in reopened.replay()][:3] == before
        assert [m.after_position for m in reopened.p0_conflict_marks()] == [
            m.after_position for m in marks
        ]


# ---------------------------------------------------------------------------
# journal_since
# ---------------------------------------------------------------------------


def test_journal_since_empty_store(store: Any) -> None:
    assert _entries(store) == []
    assert _entries(store, 0) == []


def test_journal_since_is_lazy_iterator(store: Any, spec: SimpleNamespace) -> None:
    store.receive(_ev(spec, 0))
    _drain(store)
    result = store.journal_since()
    assert iter(result) is result
    assert len(list(result)) == 1


def test_journal_entry_fields_and_immutability(store: Any, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3B-09: se asume `JournalEntry` inmutable, como el resto de los valores."""
    event = _ev(spec, 0)
    store.receive(event)
    _drain(store)
    (entry,) = _entries(store)
    assert isinstance(entry, sqlite_store.JournalEntry)
    assert entry.event == event
    assert isinstance(entry.position, int)
    assert not isinstance(entry.position, bool)
    assert entry.position > 0
    with pytest.raises((dataclasses.FrozenInstanceError, AttributeError, TypeError)):
        entry.position = 99  # type: ignore[misc]


def test_journal_since_is_commit_order_not_sequence_order(
    store: Any, spec: SimpleNamespace
) -> None:
    events = [_ev(spec, n, sequence=s) for n, s in ((0, 2), (1, 0), (2, 1))]
    store.receive_many(events)
    _drain(store)
    assert [e.event.sequence for e in _entries(store)] == [2, 0, 1]
    assert [e.sequence for e in store.replay()] == [0, 1, 2]


def test_journal_since_interleaves_devices_by_commit(store: Any, spec: SimpleNamespace) -> None:
    a0 = _ev(spec, 0, sequence=0, device_id="sim-device-02")
    b0 = _ev(spec, 1, sequence=0, device_id="sim-device-01")
    a1 = _ev(spec, 2, sequence=1, device_id="sim-device-02")
    for event in (a0, b0, a1):
        store.receive(event)
        _drain(store)
    assert [e.event.event_id for e in _entries(store)] == [a0.event_id, b0.event_id, a1.event_id]


def test_journal_since_positions_increase_and_filter(store: Any, spec: SimpleNamespace) -> None:
    store.receive_many([_ev(spec, n) for n in range(5)])
    _drain(store)
    entries = _entries(store)
    positions = [e.position for e in entries]
    assert positions == sorted(positions)
    assert len(set(positions)) == 5
    for i, entry in enumerate(entries):
        assert _entries(store, entry.position) == entries[i + 1 :]
    assert _entries(store, positions[-1]) == []
    assert _entries(store, positions[-1] + 1000) == []
    assert _entries(store, 0) == entries


def test_journal_since_only_journal_not_inbox(store: Any, spec: SimpleNamespace) -> None:
    store.receive_many([_ev(spec, n) for n in range(3)])
    store.process_inbox(limit=2)
    assert [e.event.sequence for e in _entries(store)] == [0, 1]
    _drain(store)
    assert [e.event.sequence for e in _entries(store)] == [0, 1, 2]


def test_journal_since_positions_survive_reopen(db: Path, spec: SimpleNamespace) -> None:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as first:
        first.receive_many([_ev(spec, n) for n in range(3)])
        _drain(first)
        before = [(e.position, serialize_event(e.event)) for e in _entries(first)]
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as second:
        assert [(e.position, serialize_event(e.event)) for e in _entries(second)] == before
        second.receive(_ev(spec, 3))
        _drain(second)
        last = _entries(second)[-1]
        assert last.position > before[-1][0]
        assert _entries(second, before[-1][0]) == [last]


def test_journal_since_skips_compacted_heartbeats(store: Any, spec: SimpleNamespace) -> None:
    beats = [
        _ev(spec, n, event_type="device.heartbeat", occurred_at=f"2026-01-01T00:0{n}:00Z")
        for n in range(3)
    ]
    other = _ev(spec, 3, sequence=3)
    store.receive_many([*beats, other])
    _drain(store)
    before = _entries(store)
    assert store.compact_heartbeats() == 3
    after = _entries(store)
    assert [e.event.event_id for e in after] == [other.event_id]
    assert after[0].position == before[-1].position


def test_journal_since_rejects_a_rolled_back_store(
    db: Path, spec: SimpleNamespace, tmp_path: Path
) -> None:
    """Revalidado "como `replay()`": una base que volvió atrás es `JournalCorrupted`."""
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as first:
        first.receive(_ev(spec, 0))
        _drain(first)
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    files = [p for p in db.parent.iterdir() if p.name.startswith(db.name) and p.suffix != ".writer"]
    saved = {p.name: shutil.copy2(p, snapshot / p.name) for p in files}
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as second:
        second.receive(_ev(spec, 1))
        _drain(second)
    for p in db.parent.iterdir():
        if p.name.startswith(db.name) and p.suffix != ".writer":
            p.unlink()
    for name, copy in saved.items():
        shutil.copy2(copy, db.parent / name)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(3)) as third:
        assert third.p0_conflicts().rolled_back is True
        with pytest.raises(JournalCorrupted):
            list(third.journal_since())
        with pytest.raises(JournalCorrupted):
            list(third.replay())


def test_journal_since_round_trips_every_event_type(
    store: Any, spec: SimpleNamespace, any_event_type: str
) -> None:
    event = _ev(spec, 0, event_type=any_event_type)
    store.receive(event)
    _drain(store)
    (entry,) = _entries(store)
    assert serialize_event(entry.event) == serialize_event(event)


# ---------------------------------------------------------------------------
# p0_conflict_marks
# ---------------------------------------------------------------------------


def test_conflict_mark_with_empty_journal_is_after_position_zero(
    store: Any, spec: SimpleNamespace
) -> None:
    """AMBIGÜEDAD S3B-10: con el journal vacío no hay "última position"; se fija 0 (el valor
    por defecto de `journal_since`, que entonces pone la marca antes de toda fila)."""
    store.receive(_ev(spec, 0))  # en el inbox, aún no en el journal
    panic = _panic(spec, 1, 0)
    assert store.receive(panic).status == sqlite_store.ReceiptStatus.CONFLICT
    (mark,) = store.p0_conflict_marks()
    assert mark.event == panic
    assert mark.after_position == 0
    # Cuarta pasada (§6.4): con el inbox no vacío la marca espera a esa fila.
    assert mark.reduce_after is None
    _drain(store)
    (mark,) = store.p0_conflict_marks()
    assert mark.after_position == 0
    assert mark.reduce_after == _entries(store)[-1].position


def test_conflict_mark_after_position_is_the_last_journal_row(
    store: Any, spec: SimpleNamespace
) -> None:
    store.receive_many([_ev(spec, n) for n in range(3)])
    store.process_inbox(limit=2)  # dos filas en el journal, una en el inbox
    second = _entries(store)[-1].position
    first_panic = _panic(spec, 10, 0)
    store.receive(first_panic)
    _drain(store)
    third = _entries(store)[-1].position
    second_panic = _panic(spec, 11, 2)
    store.receive(second_panic)
    marks = store.p0_conflict_marks()
    assert isinstance(marks, tuple)
    assert [(m.event.event_id, m.after_position) for m in marks] == [
        (first_panic.event_id, second),
        (second_panic.event_id, third),
    ]


def test_conflict_marks_are_the_p0_conflicts_in_detection_order(
    store: Any, spec: SimpleNamespace
) -> None:
    store.receive_many([_ev(spec, n) for n in range(4)])
    _drain(store)
    intruders = [
        spec.journal_event(20, sequence=1, event_type="tamper.detected"),
        spec.journal_event(21, sequence=0, event_type="door.opened"),  # P1: no es marca
        spec.journal_event(22, sequence=3, event_type="panic.pressed"),
        spec.journal_event(23, sequence=2, event_type="identity.failed"),
    ]
    for intruder in intruders:
        store.receive(intruder)
    marks = store.p0_conflict_marks()
    assert [m.event for m in marks] == list(store.p0_conflicts().events)
    assert [m.event.event_id for m in marks] == [
        intruders[0].event_id,
        intruders[2].event_id,
        intruders[3].event_id,
    ]


def test_conflict_mark_for_a_reused_event_id(store: Any, spec: SimpleNamespace) -> None:
    """`event_id_reused` también es un P0 en conflicto (`p0_conflicts`)."""
    original = _ev(spec, 0)
    store.receive(original)
    _drain(store)
    reused = spec.journal_event(
        0, sequence=5, event_type="panic.pressed", event_id=str(original.event_id)
    )
    assert store.receive(reused).status == sqlite_store.ReceiptStatus.CONFLICT
    (mark,) = store.p0_conflict_marks()
    assert mark.event == reused
    assert mark.after_position == _entries(store)[-1].position


def test_conflict_mark_is_immutable(store: Any, spec: SimpleNamespace) -> None:
    store.receive(_ev(spec, 0))
    store.receive(_panic(spec, 1, 0))
    (mark,) = store.p0_conflict_marks()
    assert isinstance(mark, sqlite_store.ConflictMark)
    with pytest.raises((dataclasses.FrozenInstanceError, AttributeError, TypeError)):
        mark.after_position = 7  # type: ignore[misc]


def test_conflict_mark_ids_are_distinct_and_stable(db: Path, spec: SimpleNamespace) -> None:
    """§6.5 (53a061c): `ConflictMark.mark_id` es el `id` de la anomalía y entra en el ID de
    los derivados del conflicto; dos marcas tienen `mark_id` distintos y al reabrir no
    cambian."""
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as first:
        first.receive(_ev(spec, 0))
        _drain(first)
        first.receive(_panic(spec, 1, 0))
        first.receive(_panic(spec, 2, 0))
        ids = [m.mark_id for m in first.p0_conflict_marks()]
    assert len(ids) == len(set(ids)) == 2
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as second:
        assert [m.mark_id for m in second.p0_conflict_marks()] == ids


def test_conflict_marks_survive_reopen(db: Path, spec: SimpleNamespace) -> None:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as first:
        first.receive(_ev(spec, 0))
        _drain(first)
        first.receive(_panic(spec, 1, 0))
        marks = first.p0_conflict_marks()
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as second:
        assert second.p0_conflict_marks() == marks


def test_conflict_mark_position_ignores_later_rows(store: Any, spec: SimpleNamespace) -> None:
    store.receive(_ev(spec, 0))
    _drain(store)
    store.receive(_panic(spec, 1, 0))
    at = store.p0_conflict_marks()[0].after_position
    store.receive_many([_ev(spec, n) for n in range(2, 6)])
    _drain(store)
    assert store.p0_conflict_marks()[0].after_position == at


# ---------------------------------------------------------------------------
# has_event
# ---------------------------------------------------------------------------


def test_has_event_in_inbox_and_journal(store: Any, spec: SimpleNamespace) -> None:
    first, second = _ev(spec, 0), _ev(spec, 1)
    assert store.has_event(first.event_id) is False
    store.receive(first)
    assert store.has_event(first.event_id) is True  # inbox
    _drain(store)
    assert store.has_event(first.event_id) is True  # journal
    assert store.has_event(second.event_id) is False


def test_has_event_is_false_for_a_conflict(store: Any, spec: SimpleNamespace) -> None:
    """Un P0 en conflicto queda como anomalía, no en el journal ni en el inbox."""
    store.receive(_ev(spec, 0))
    panic = _panic(spec, 1, 0)
    store.receive(panic)
    assert store.has_event(panic.event_id) is False


def test_has_event_survives_reopen(db: Path, spec: SimpleNamespace) -> None:
    event = _ev(spec, 0)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as first:
        first.receive(event)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as second:
        assert second.has_event(event.event_id) is True
        _drain(second)
        assert second.has_event(event.event_id) is True


def test_has_event_requires_a_uuid(store: Any, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3B-11: la firma dice `UUID`; se fija `TypeError` para otro tipo, como
    `boot_id` en `open`."""
    event = _ev(spec, 0)
    store.receive(event)
    with pytest.raises(TypeError):
        store.has_event(str(event.event_id))  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Cuarta pasada (plan después de la revisión adversarial): reduce_after, last_position,
# event, rolled_back y journal_rows
# ---------------------------------------------------------------------------


def _mark_places(store: Any) -> list[tuple[UUID, int | None]]:
    return [(m.event.event_id, m.reduce_after) for m in store.p0_conflict_marks()]


def test_reduce_after_is_after_position_with_an_empty_inbox(
    store: Any, spec: SimpleNamespace
) -> None:
    store.receive(_ev(spec, 0))
    _drain(store)
    panic = _panic(spec, 1, 0)
    assert store.receive(panic).status == sqlite_store.ReceiptStatus.CONFLICT
    (mark,) = store.p0_conflict_marks()
    assert mark.reduce_after == mark.after_position == _entries(store)[-1].position
    store.receive_many([_ev(spec, n) for n in range(2, 5)])
    _drain(store)
    (mark,) = store.p0_conflict_marks()
    assert mark.reduce_after == mark.after_position


def test_reduce_after_waits_for_the_last_row_that_arrived_before(
    store: Any, spec: SimpleNamespace
) -> None:
    """§6.4 (ADV-0011-01): la marca espera a la última fila que llegó antes que ella; una
    fila que llega después no la mueve."""
    x, y = _ev(spec, 0, sequence=0), _ev(spec, 1, sequence=1)
    store.receive_many([x, y])
    panic = _panic(spec, 2, 0)
    assert store.receive(panic).status == sqlite_store.ReceiptStatus.CONFLICT
    z = _ev(spec, 3, sequence=2)
    store.receive(z)
    assert _mark_places(store) == [(panic.event_id, None)]
    assert store.process_inbox(limit=1)  # x
    assert _mark_places(store) == [(panic.event_id, None)]
    assert store.process_inbox(limit=1)  # y: la última que llegó antes
    y_position = _entries(store)[-1].position
    assert _entries(store)[-1].event == y
    assert _mark_places(store) == [(panic.event_id, y_position)]
    _drain(store)  # z
    assert _mark_places(store) == [(panic.event_id, y_position)]
    (mark,) = store.p0_conflict_marks()
    assert mark.after_position == 0


def test_reduce_after_in_the_same_batch_is_the_row_before(
    store: Any, spec: SimpleNamespace
) -> None:
    """ADV-0011-01: un P0 en conflicto que llega en el mismo lote detrás de otras filas.
    AMBIGÜEDAD S3B-44: "la última posición asignada en ese momento" se lee como la de la
    fila que llegó antes, aunque el mismo `process_inbox` confirme después otras filas."""
    x, y, z = (_ev(spec, n, sequence=n) for n in range(3))
    panic = _panic(spec, 10, 0)
    receipts = store.receive_many([x, y, panic, z])
    assert [r.status for r in receipts][2] == sqlite_store.ReceiptStatus.CONFLICT
    _drain(store)
    positions = {e.event.event_id: e.position for e in _entries(store)}
    assert _mark_places(store) == [(panic.event_id, positions[y.event_id])]


def _quarantine_next(db: Path, event_id: UUID) -> None:
    """Daña el digest de una fila del inbox: `process_inbox` la manda a la cuarentena
    (ADR-0014 decisión 5)."""
    import sqlite3

    with sqlite3.connect(db) as con:
        changed = con.execute(
            "UPDATE inbox SET raw_sha256 = ? WHERE event_id = ?", ("0" * 64, str(event_id))
        ).rowcount
    assert changed == 1


def test_reduce_after_when_the_row_before_goes_to_quarantine(
    db: Path, store: Any, spec: SimpleNamespace
) -> None:
    """§6.4: si la fila que llegó antes va a la cuarentena, `reduce_after` es la última
    posición asignada en ese momento. AMBIGÜEDAD S3B-45: la cuarentena no asigna posición;
    se espera la de la última fila del journal."""
    a = _ev(spec, 0, sequence=0)
    store.receive(a)
    _drain(store)
    a_position = _entries(store)[-1].position
    b = _ev(spec, 1, sequence=1)
    store.receive(b)
    panic = _panic(spec, 2, 0)
    assert store.receive(panic).status == sqlite_store.ReceiptStatus.CONFLICT
    assert _mark_places(store) == [(panic.event_id, None)]
    _quarantine_next(db, b.event_id)
    _drain(store)
    assert len(store.quarantined()) == 1
    assert [e.event.event_id for e in _entries(store)] == [a.event_id]
    assert _mark_places(store) == [(panic.event_id, a_position)]
    assert store.last_position() == a_position


def test_reduce_after_quarantine_with_an_empty_journal(
    db: Path, store: Any, spec: SimpleNamespace
) -> None:
    b = _ev(spec, 1, sequence=0)
    store.receive(b)
    panic = _panic(spec, 2, 0)
    store.receive(panic)
    _quarantine_next(db, b.event_id)
    _drain(store)
    assert _entries(store) == []
    assert _mark_places(store) == [(panic.event_id, 0)]


def test_reduce_after_survives_reopen(db: Path, spec: SimpleNamespace) -> None:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as first:
        first.receive(_ev(spec, 0, sequence=0))
        first.receive(_panic(spec, 1, 0))
        pending = _mark_places(first)
        assert pending[0][1] is None
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as second:
        assert _mark_places(second) == pending
        _drain(second)
        placed = _mark_places(second)
        assert placed[0][1] == _entries(second)[-1].position
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(3)) as third:
        assert _mark_places(third) == placed


def test_last_position_follows_the_journal(store: Any, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3B-46: con el journal vacío `last_position()` es 0 (como S3B-10); el
    inbox no asigna posición."""
    assert store.last_position() == 0
    store.receive_many([_ev(spec, n) for n in range(3)])
    assert store.last_position() == 0
    store.process_inbox(limit=2)
    assert store.last_position() == _entries(store)[-1].position
    _drain(store)
    last = store.last_position()
    assert isinstance(last, int)
    assert not isinstance(last, bool)
    assert last == _entries(store)[-1].position
    assert _entries(store, last) == []


def test_last_position_survives_reopen(db: Path, spec: SimpleNamespace) -> None:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as first:
        first.receive_many([_ev(spec, n) for n in range(2)])
        _drain(first)
        last = first.last_position()
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as second:
        assert second.last_position() == last


def test_event_returns_the_revalidated_journal_event(store: Any, spec: SimpleNamespace) -> None:
    """AMBIGÜEDAD S3B-47: se fija el journal y un `event_id` desconocido; un P0 en conflicto
    solo es anomalía (como `has_event`), así que `event` da `None`."""
    event = _ev(spec, 0)
    store.receive(event)
    _drain(store)
    got = store.event(event.event_id)
    assert got == event
    assert serialize_event(got) == serialize_event(event)
    assert store.event(UUID("00000000-0000-4000-8000-00000000beef")) is None
    panic = _panic(spec, 1, 0)
    store.receive(panic)
    assert store.event(panic.event_id) is None


def _rolled_back(db: Path, spec: SimpleNamespace, tmp_path: Path) -> list[Any]:
    """Una copia vieja de la base repuesta: devuelve los eventos que tenía la copia."""
    kept = [_ev(spec, 0)]
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as first:
        first.receive(kept[0])
        _drain(first)
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    files = [p for p in db.parent.iterdir() if p.name.startswith(db.name) and p.suffix != ".writer"]
    saved = {p.name: shutil.copy2(p, snapshot / p.name) for p in files}
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(2)) as second:
        second.receive(_ev(spec, 1))
        _drain(second)
    for p in db.parent.iterdir():
        if p.name.startswith(db.name) and p.suffix != ".writer":
            p.unlink()
    for name, copy in saved.items():
        shutil.copy2(copy, db.parent / name)
    return kept


def test_rolled_back_property(db: Path, spec: SimpleNamespace, tmp_path: Path) -> None:
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(1)) as fresh:
        assert fresh.rolled_back is False
    other = tmp_path / "other" / "journal.db"
    kept = _rolled_back(other, spec, tmp_path)
    with SqliteEventStore.open(other, boot_id=spec.boot_uuid(3)) as third:
        assert third.rolled_back is True
        assert third.p0_conflicts().rolled_back is True
        assert [e.event for e in third.journal_rows()] == kept


def test_journal_rows_is_journal_since_on_a_healthy_store(
    store: Any, spec: SimpleNamespace
) -> None:
    store.receive_many([_ev(spec, n) for n in range(4)])
    _drain(store)
    assert list(store.journal_rows()) == _entries(store)
    for entry in _entries(store):
        assert list(store.journal_rows(entry.position)) == _entries(store, entry.position)


def test_journal_rows_still_reads_a_rolled_back_store(
    db: Path, spec: SimpleNamespace, tmp_path: Path
) -> None:
    """ADV-0011-02: con la base vuelta atrás `journal_since` sigue siendo `JournalCorrupted`
    y `journal_rows` da lo que hay, también lo nuevo."""
    kept = _rolled_back(db, spec, tmp_path)
    with SqliteEventStore.open(db, boot_id=spec.boot_uuid(3)) as third:
        with pytest.raises(JournalCorrupted):
            list(third.journal_since())
        rows = list(third.journal_rows())
        assert [r.event for r in rows] == kept
        newer = _ev(spec, 5, sequence=9)
        third.receive(newer)
        _drain(third)
        assert [r.event for r in third.journal_rows()] == [*kept, newer]
        assert [r.event for r in third.journal_rows(rows[-1].position)] == [newer]
        assert third.last_position() == list(third.journal_rows())[-1].position
