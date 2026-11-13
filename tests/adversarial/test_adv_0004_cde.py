"""Reproducciones adversariales del PR #4 (rama fix/sprint-02-adv58-r21; enfoques C, D y E).

Rama adv/0004-cde. No modifica código de producción. Datos 100 % sintéticos.

Los tests ``test_adv0004_NN_*`` FALLAN hoy (cada uno reproduce un hallazgo). Los tests
``test_adv58_*`` y ``test_r21_*`` son controles en verde: el primero reemplaza a
``tests/adversarial/test_adv_0003_cde.py::test_adv58_reused_sequence_does_not_hide_a_panic``
contra el contrato decidido por ian el 2026-11-13 (la fuente numera, ADR-0011; un P0 en
conflicto sale por ``p0_conflicts``, ADR-0014 §4).
"""

from __future__ import annotations

import ast
import importlib.util
import os
import shutil
import sqlite3
from pathlib import Path
from types import ModuleType
from uuid import UUID

import pytest

from _support.events import BOOT, make_event
from guardian_adapters.simulated import SIMULATION_IDENTITY, SimulatedSensorSource
from guardian_adapters.sqlite_store import (
    JournalCorrupted,
    PriorityEvidence,
    ReceiptStatus,
    SqliteEventStore,
    StoreLocked,
    UnsafePath,
)
from guardian_contracts import parse_event, serialize_event
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator
from guardian_edge.runner import EPOCH

ROOT = Path(__file__).resolve().parents[2]
PANIC = {"input_id": "panic-1", "mode": "silent"}
BOOT2 = UUID(int=2, version=4)
BOOT3 = UUID(int=3, version=4)
DEVICE = "sim-device-01"


def _panic(sequence: int, eid: int) -> object:
    return make_event(
        sequence, eid=eid, event_type="panic.pressed", payload=PANIC, source="simulation"
    )


def _wal(db: Path) -> Path:
    return db.with_name(db.name + "-wal")


def _load_inv01() -> ModuleType:
    path = ROOT / "tests" / "invariants" / "test_inv01_no_actuation.py"
    spec = importlib.util.spec_from_file_location("_adv4_inv01", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stale_wal(db: Path, keep: Path, *, before: int, after: int) -> None:
    """Escritor vivo: ``before`` eventos con ACK, copia del WAL, ``after`` eventos más con
    ACK y cierre LIMPIO (sin crash: SQLite hace checkpoint y borra el WAL)."""
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        for n in range(before):
            assert store.receive(make_event(n)).status is ReceiptStatus.ACCEPTED
            store.process_inbox()
        shutil.copyfile(_wal(db), keep)
        for n in range(before, before + after):
            assert store.receive(make_event(n)).status is ReceiptStatus.ACCEPTED
            store.process_inbox()
        assert store.journal_count() == before + after
    assert not _wal(db).exists()  # cierre limpio


# ---------------------------------------------------------------- ADV-0004-01 (R21)


def test_adv0004_01_same_dir_alias_with_stale_wal_after_clean_close_loses_acks(
    tmp_path: Path,
) -> None:
    """ADR-0014 §2 y R21 dicen que dos nombres en el mismo directorio con WAL con datos son
    ``UnsafePath`` y que el residual es solo "un enlace duro en otro directorio ... después
    de que el escritor murió". Mismo directorio y cierre limpio: el WAL del nombre original
    ya no existe, la regla de "dos nombres" no ve nada y el alias reaplica el WAL viejo."""
    db = tmp_path / "data" / "journal.sqlite3"
    keep = tmp_path / "wal.copy"  # fuera del directorio de la base mientras tanto
    _stale_wal(db, keep, before=40, after=5)
    alias = db.with_name("alias.sqlite3")  # MISMO directorio
    os.link(db, alias)
    shutil.copyfile(keep, _wal(alias))
    try:
        store = SqliteEventStore.open(alias, boot_id=BOOT2)
    except (UnsafePath, StoreLocked, JournalCorrupted):
        return  # comportamiento aceptable: se rechaza o se detecta
    with store:
        replayed = list(store.replay())  # hoy: 40 eventos, sin error
        assert len(replayed) == 45, (
            f"5 ACK perdidos sin rastro: journal {len(replayed)}, "
            f"next_sequence {store.next_sequence(DEVICE)}"
        )


# ---------------------------------------------------------------- ADV-0004-02 (T29)


def test_adv0004_02_restored_stale_wal_truncates_the_tail_without_trace(tmp_path: Path) -> None:
    """T29 y ADR-0014 §5: "para borrar la cola sin dejar rastro le bastan tres sentencias
    SQL". Basta copiar un WAL viejo sobre ``<base>-wal`` (cero SQL, sin enlaces duros):
    pasa ``integrity_check``, la cadena y la verificación de la última secuencia."""
    db = tmp_path / "data" / "journal.sqlite3"
    keep = tmp_path / "wal.copy"
    _stale_wal(db, keep, before=40, after=5)
    shutil.copyfile(keep, _wal(db))
    try:
        store = SqliteEventStore.open(db, boot_id=BOOT2)
    except (UnsafePath, JournalCorrupted):
        return
    with store:
        try:
            replayed = list(store.replay())
        except JournalCorrupted:
            return
        assert len(replayed) == 45, f"cola truncada sin rastro: {len(replayed)} de 45"


# ---------------------------------------------------------------- ADV-0004-03 (INV-01)


BYPASS = "import fcntl\nfcntl.flock.__self__.ioctl(3, 0x5401)\n"


def test_adv0004_03_fcntl_static_guard_misses_module_via_dunder_self() -> None:
    """``test_fcntl_is_only_flock`` dice que de ``fcntl`` solo se toma ``flock``. Pero
    ``fcntl.flock.__self__`` ES el módulo ``fcntl``: ``.ioctl`` sale de ahí sin que ningún
    chequeo estático de INV-01 lo vea (ni ``_fcntl_offenses`` ni ``_capability_offenses``
    ni las palabras prohibidas). Se prueba sobre la fuente REAL del store más una línea."""
    import fcntl

    assert fcntl.flock.__self__ is fcntl  # type: ignore[attr-defined]
    inv = _load_inv01()
    source = (ROOT / "packages/adapters/src/guardian_adapters/sqlite_store.py").read_text(
        encoding="utf-8"
    )
    source += "\n\ndef _x(handle):\n    return fcntl.flock.__self__.ioctl(handle, 0x5401)\n"
    tree = inv._with_parents(ast.parse(source))
    caught = (
        inv._fcntl_offenses(tree)
        + [o for _, o in inv._capability_offenses(source)]
        + [n for _, n in inv._identifiers(source) if inv.FORBIDDEN_WORDS.search(n)]
    )
    assert caught, "fcntl.ioctl alcanzable desde el store sin que INV-01 (a) lo vea"


# ---------------------------------------------------------------- ADV-0004-04 (ADV-58)


def test_adv0004_04_deleting_p0_evidence_is_detected(tmp_path: Path) -> None:
    """La decisión de ADV-0003-58 deja la única copia de un pánico en conflicto en
    ``anomalies``, sin cadena, sin cabeza y sin cuenta. Un solo ``DELETE`` (el journal
    exige tres sentencias, N1/N4) lo borra y ``p0_conflicts`` responde "nada que ver",
    con ``damaged == 0``: el reducer no marcaría ``DEGRADED``."""
    db = tmp_path / "data" / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        assert store.receive(_panic(0, 900)).status is ReceiptStatus.CONFLICT  # type: ignore[arg-type]
        store.process_inbox()
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM anomalies")
    conn.commit()
    conn.close()
    try:
        with SqliteEventStore.open(db, boot_id=BOOT2) as store:
            evidence = store.p0_conflicts()
            list(store.replay())
    except JournalCorrupted:
        return
    assert evidence != PriorityEvidence((), 0), "el pánico en conflicto desapareció sin rastro"


# ------------------------------------------------- ADV-0003-58: reemplazo (verde)


def _assert_never_lost(store: SqliteEventStore, panic: object, status: ReceiptStatus) -> None:
    """Un P0 real nunca se pierde en silencio: según su recibo, tiene que estar con sus
    bytes exactos en el journal (o en la cuarentena) o en la evidencia de P0."""
    raw = serialize_event(panic)  # type: ignore[arg-type]
    store.process_inbox()
    journal = [serialize_event(e) for e in store.replay()]
    evidence = store.p0_conflicts()
    assert evidence.damaged == 0
    in_evidence = [serialize_event(e) for e in evidence.events].count(raw)
    if status is ReceiptStatus.CONFLICT:
        assert in_evidence == 1, "un P0 en CONFLICT no está (una vez) en p0_conflicts"
        assert raw not in journal, "un evento en conflicto entró al journal"
    elif status is ReceiptStatus.ACCEPTED:
        assert journal.count(raw) == 1 or any(q.raw == raw for q in store.quarantined())
        assert in_evidence == 0
    else:
        assert status is ReceiptStatus.DUPLICATE
        assert journal.count(raw) == 1


@pytest.mark.parametrize("batch", [False, True], ids=["receive", "receive_many"])
def test_adv58_conflicting_panic_is_never_lost_silently(tmp_path: Path, batch: bool) -> None:
    """Reemplazo de ``test_adv58_reused_sequence_does_not_hide_a_panic`` contra el contrato
    decidido: misma situación (fuente simulada con ``first_sequence`` por defecto que pisa
    secuencias ya aceptadas), pero lo exigido es que el pánico real esté completo en
    ``p0_conflicts`` (nunca en el journal con otra secuencia), una sola vez, en orden,
    después de reabrir con otro arranque y aunque la fuente lo re-entregue."""
    db = tmp_path / "data" / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(s) for s in range(3)])
        store.process_inbox()
        ids = DeterministicIdGenerator(99)
        source = SimulatedSensorSource(SIMULATION_IDENTITY, VirtualClock(EPOCH), ids)
        panic = source.emit("panic.pressed", PANIC, "simulation")
        second = source.emit("panic.pressed", PANIC | {"mode": "audible"}, "simulation")
        if batch:
            receipts = store.receive_many([make_event(3), panic, second])
            statuses = [r.status for r in receipts[1:]]
        else:
            statuses = [store.receive(panic).status, store.receive(second).status]
        assert statuses == [ReceiptStatus.CONFLICT, ReceiptStatus.CONFLICT]
        # La fuente re-entrega (no recibió ACCEPTED): sigue CONFLICT y no se duplica.
        assert store.receive(panic).status is ReceiptStatus.CONFLICT
        _assert_never_lost(store, panic, statuses[0])
        _assert_never_lost(store, second, statuses[1])
        assert store.p0_conflicts().events == (panic, second)
    with SqliteEventStore.open(db, boot_id=BOOT2) as store:
        assert store.p0_conflicts() == PriorityEvidence((panic, second), 0)
        assert [parse_event(serialize_event(e)) for e in store.p0_conflicts().events] == [
            panic,
            second,
        ]


def test_adv58_panic_reusing_an_event_id_is_never_lost_silently(tmp_path: Path) -> None:
    """La otra vía a ``CONFLICT``: un ``event_id`` ya visto con otro contenido."""
    db = tmp_path / "data" / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0, eid=77))
        panic = _panic(1, 77)
        status = store.receive(panic).status  # type: ignore[arg-type]
        assert status is ReceiptStatus.CONFLICT
        _assert_never_lost(store, panic, status)
        # Un pánico con secuencia libre se acepta y llega al journal (control).
        free = _panic(1, 78)
        status = store.receive(free).status  # type: ignore[arg-type]
        assert status is ReceiptStatus.ACCEPTED
        _assert_never_lost(store, free, status)


# ------------------------------------------------- R21: controles del flock (verde)


def test_r21_inode_lock_stops_a_live_alias_in_another_directory(tmp_path: Path) -> None:
    """El test del autor ``test_hard_link_alias_with_a_live_writer_hits_the_inode_lock``
    acepta ``UnsafePath`` y de hecho lo frena la regla de "dos nombres", no el ``flock``.
    En otro directorio esa regla no mira: aquí solo queda el candado por inodo."""
    db = tmp_path / "a" / "journal.sqlite3"
    other = tmp_path / "b"
    other.mkdir(mode=0o700)
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        alias = other / "journal.sqlite3"
        os.link(db, alias)
        shutil.copyfile(_wal(db), _wal(alias))
        with pytest.raises(StoreLocked, match="misma base"):
            SqliteEventStore.open(alias, boot_id=BOOT3)


def test_r21_live_alias_in_the_same_directory_is_stopped_by_the_flock(
    tmp_path: Path,
) -> None:
    """ADV-0004-05: con el escritor vivo, un alias en el MISMO directorio (con copia del
    WAL) tiene que chocar con el candado por inodo, no con la regla de "dos nombres". En
    882f049 lo frenaba la regla de nombres (``UnsafePath`` "dos nombres") y el ``flock``
    quedaba sin probar por un nombre distinto; este test exige ``StoreLocked``."""
    db = tmp_path / "data" / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        alias = db.with_name("alias.sqlite3")
        os.link(db, alias)
        shutil.copyfile(_wal(db), _wal(alias))
        with pytest.raises(StoreLocked, match="misma base"):
            SqliteEventStore.open(alias, boot_id=BOOT3)
