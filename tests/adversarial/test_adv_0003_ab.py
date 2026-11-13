"""Tests adversariales del PR #3, enfoques A (corrección) y B (calidad de los tests).

Escritos por el adversario A/B (ADV-0003-NN) contra ``feat/sprint-02-journal-inbox-replay``
en dd4aaed. Cada test marcado ``ROJO`` falla hoy y reproduce un hallazgo: la aserción
dice el comportamiento que pide la documentación (SPRINT-02-PLAN §4, ADR-0014, ADR-0003).
Datos 100 % sintéticos.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import os
import signal
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from _support.events import BOOT, make_event
from guardian_adapters import sqlite_store
from guardian_adapters.sqlite_store import (
    MIGRATIONS,
    JournalCorrupted,
    MigrationError,
    Receipt,
    SqliteEventStore,
    StoreLocked,
    UnsafePath,
)
from guardian_contracts import validate_scenario
from guardian_edge.ingest import IngestPipeline
from guardian_edge.runner import run_scenario

PANIC = {"input_id": "panic-under-dash", "mode": "silent"}


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteEventStore]:
    with SqliteEventStore.open(tmp_path / "j.sqlite3", boot_id=BOOT) as s:
        yield s


# ---------------------------------------------------------------------------
# ADV-0003-01 (ROJO): un callback ``on_persisted`` que lanza mata el hilo escritor sin
# dejar rastro: ``error`` sigue en None y ``offer`` sigue devolviendo True para eventos
# que nadie va a persistir.
# ---------------------------------------------------------------------------


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_adv_0003_01_callback_exception_kills_writer_silently(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=100, batch_size=1)
    raised = threading.Event()

    def boom(_: Receipt) -> None:
        raised.set()
        raise RuntimeError("callback de la fuente roto")

    pipeline.start()
    try:
        assert pipeline.offer(make_event(0), boom)
        assert raised.wait(5)
        acks: list[Receipt] = []
        acked = threading.Event()

        def ack(r: Receipt) -> None:
            acks.append(r)
            acked.set()

        accepted = pipeline.offer(make_event(1, event_type="panic.pressed", payload=PANIC), ack)
        if accepted:
            acked.wait(5)
    finally:
        pipeline.stop()
    # Contrato (SPRINT-02-PLAN §4.4, docstring de ``error``): o el pánico aceptado se
    # persiste con ACK (callback aislado), o ``offer`` lo rechaza y ``error`` dice por qué.
    # Hoy: ``offer`` devuelve True, nunca llega el ACK y ``error`` sigue en None.
    assert (accepted and acks) or (not accepted and pipeline.error is not None), (
        f"accepted={accepted}, acks={acks}, error={pipeline.error!r}"
    )


# ---------------------------------------------------------------------------
# ADV-0003-02 (ROJO): una sola fila del inbox con un byte cambiado (falla del medio)
# bloquea para siempre el paso al journal de todo lo que llegue después, incluido un
# ``panic.pressed``, y mata el pipeline (las ofertas siguientes se rechazan).
# ---------------------------------------------------------------------------


def _flip_inbox_row(db: Path) -> None:
    raw = sqlite3.connect(db)
    try:
        (blob,) = raw.execute("SELECT raw FROM inbox ORDER BY arrival LIMIT 1").fetchone()
        tampered = bytes(blob).replace(b"sim-tenant", b"sim-tenanu")
        assert tampered != bytes(blob)
        raw.execute("UPDATE inbox SET raw = ? WHERE arrival = 1", (tampered,))
        raw.commit()
    finally:
        raw.close()


def test_adv_0003_02_one_corrupt_inbox_row_blocks_every_later_event(tmp_path: Path) -> None:
    db = tmp_path / "j.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))  # queda en el inbox
        _flip_inbox_row(db)
        pipeline = IngestPipeline(store, capacity=10, batch_size=1)
        pipeline.start()
        acks: list[Receipt] = []
        try:
            for seq, kind, payload in ((1, "panic.pressed", PANIC), (2, None, None)):
                done = threading.Event()

                def ack(r: Receipt, done: threading.Event = done) -> None:
                    acks.append(r)
                    done.set()

                event = (
                    make_event(seq, event_type=kind, payload=payload) if kind else make_event(seq)
                )
                if pipeline.offer(event, ack):
                    done.wait(5)
        finally:
            pipeline.stop()
        journal = [e.sequence for e in store.replay()]
    # Un pánico confirmado llega al journal con ACK aunque otra fila del inbox esté dañada,
    # y el pipeline (antes de ``stop``) sigue aceptando. Hoy el primer ``process_inbox``
    # lanza JournalCorrupted, el escritor muere y ni el pánico ni el siguiente tienen ACK.
    assert len(acks) == 2, f"ACK recibidos: {len(acks)}, error={pipeline.error!r}"
    assert {1, 2} <= set(journal), f"journal={journal}"


def test_adv_0003_02b_store_process_inbox_is_stuck_forever(tmp_path: Path) -> None:
    db = tmp_path / "j.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        _flip_inbox_row(db)
        store.receive(make_event(1, event_type="panic.pressed", payload=PANIC))
    with SqliteEventStore.open(db, boot_id=UUID(int=2, version=4)) as store:
        # Tras reiniciar, varias pasadas de ``process_inbox``: el pánico tiene que llegar al
        # journal. Hoy cada pasada lanza JournalCorrupted y nada avanza nunca.
        for _ in range(3):
            with contextlib.suppress(JournalCorrupted):
                store.process_inbox()
        journal = [e.sequence for e in store.replay()]
    assert 1 in journal, "el pánico nunca pasa al journal mientras la fila dañada exista"
    assert 0 not in journal, "la fila dañada no puede entrar al journal"


# ---------------------------------------------------------------------------
# ADV-0003-03 (ROJO): ``_translate`` compara el código extendido de SQLite
# (``sqlite_errorcode`` es ``sqlite3_extended_errcode``) con códigos primarios. Las
# variantes extendidas de CORRUPT y BUSY caen en el ``StoreError`` genérico.
# ---------------------------------------------------------------------------


def _err(code: int) -> sqlite3.Error:
    exc = sqlite3.DatabaseError("x")
    exc.sqlite_errorcode = code  # type: ignore[attr-defined]
    return exc


def test_adv_0003_03_sqlite_errorcode_is_extended() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t (x UNIQUE)")
    conn.execute("INSERT INTO t VALUES (1)")
    with pytest.raises(sqlite3.IntegrityError) as info:
        conn.execute("INSERT INTO t VALUES (1)")
    # 2067 = SQLITE_CONSTRAINT_UNIQUE: el atributo trae el código extendido, no el primario.
    assert info.value.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (sqlite3.SQLITE_CORRUPT_INDEX, JournalCorrupted),
        (sqlite3.SQLITE_CORRUPT_SEQUENCE, JournalCorrupted),
        (sqlite3.SQLITE_BUSY_SNAPSHOT, StoreLocked),
        (sqlite3.SQLITE_BUSY_RECOVERY, StoreLocked),
    ],
)
def test_adv_0003_03_extended_codes_are_translated(code: int, expected: type) -> None:
    assert isinstance(sqlite_store._translate(_err(code)), expected)


# ---------------------------------------------------------------------------
# ADV-0003-04 (ROJO): dos ``out_of_order`` seguidos. SPRINT-02-PLAN §4.5: "el evento se
# entrega justo después del siguiente". Con faltas en 0 y 1, el 0 debe ir justo después
# del 1. Hoy se entrega [2, 0, 1]: el 0 llega antes que el 1.
# ---------------------------------------------------------------------------


def test_adv_0003_04_consecutive_out_of_order_follows_the_plan(s06: dict[str, Any]) -> None:
    data = copy.deepcopy(s06)
    data["events"] = [
        {"at_seconds": 1, "event_type": "connectivity.gnss_lost", "payload": {"link": "gnss"}},
        {"at_seconds": 2, "event_type": "connectivity.restored", "payload": {"link": "gnss"}},
        {"at_seconds": 3, "event_type": "connectivity.gnss_lost", "payload": {"link": "gnss"}},
    ]
    data["events"][0]["fault"] = "out_of_order"
    data["events"][1]["fault"] = "out_of_order"
    order = [e.sequence for e in run_scenario(validate_scenario(data), replays=1).delivered]
    assert order.index(0) == order.index(1) + 1, order


# ---------------------------------------------------------------------------
# ADV-0003-05 (ROJO): carrera ``offer``/``stop``. Una oferta que pasa el chequeo de
# ``_thread`` y encola después del ``_STOP`` devuelve True y nunca se persiste ni se
# rechaza: descarte silencioso (contradice "nunca descarta en silencio").
# ---------------------------------------------------------------------------


def test_adv_0003_05_offer_racing_stop_is_silently_dropped(store: SqliteEventStore) -> None:
    pipeline = IngestPipeline(store, capacity=10, batch_size=1)
    pipeline.start()
    real_queue = pipeline._queue

    class _Interleave:
        """Ejecuta ``stop()`` completo entre el chequeo de ``offer`` y su ``put_nowait``."""

        def __getattr__(self, name: str) -> Any:
            return getattr(real_queue, name)

        def put_nowait(self, item: object) -> None:
            pipeline._queue = real_queue
            stopper = threading.Thread(target=pipeline.stop)
            stopper.start()
            stopper.join(5)
            real_queue.put_nowait(item)

    pipeline._queue = _Interleave()  # type: ignore[assignment]
    acks: list[Receipt] = []
    accepted = pipeline.offer(make_event(0), acks.append)
    assert accepted is False or acks or store.inbox_pending() + store.journal_count() == 1, (
        "offer devolvió True y el evento no se persistió ni se rechazó"
    )


# ---------------------------------------------------------------------------
# ADV-0003-06 (ROJO): migraciones no consecutivas en la base. Si la base tiene la 2 pero
# no la 1, ``_migrate`` aplica la 1 *después* de la 2 en vez de dar ``MigrationError``
# (SPRINT-02-PLAN §4.2: versiones consecutivas; ADR-0014: nunca se reescribe el orden).
# ---------------------------------------------------------------------------


def test_adv_0003_06_migration_gap_is_rejected(tmp_path: Path) -> None:
    db = tmp_path / "j.sqlite3"
    m2 = MIGRATIONS[1]
    raw = sqlite3.connect(db)
    raw.execute(sqlite_store._SQL_CREATE_MIGRATIONS)
    raw.execute(m2.sql)
    raw.execute(sqlite_store._SQL_RECORD_MIGRATION, (m2.version, m2.name, m2.sha256, str(BOOT)))
    raw.commit()
    raw.close()
    with pytest.raises(MigrationError):
        SqliteEventStore.open(db, boot_id=BOOT).close()


# ---------------------------------------------------------------------------
# ADV-0003-07 (ROJO): MODELO_AMENAZAS T29 da el digest sha256 por fila como mitigación de
# "fila editada ... para borrar o colar un evento". El digest no tiene clave: quien edita
# la fila recalcula la huella y el replay devuelve el evento falso sin error; borrar una
# fila tampoco deja rastro (``integrity_check`` ok, replay sin error).
# ---------------------------------------------------------------------------


def _journal_with_three(tmp_path: Path) -> Path:
    db = tmp_path / "j.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(s) for s in range(3)])
        store.process_inbox()
    return db


def _tamper(db: Path, *statements: tuple[str, tuple[object, ...]]) -> None:
    raw = sqlite3.connect(db)
    try:
        for sql, params in statements:
            raw.execute(sql, params)
        raw.commit()
    finally:
        raw.close()


def _reopen_and_replay(db: Path) -> list[Any]:
    # La detección puede ocurrir al abrir o durante el replay: las dos valen.
    with SqliteEventStore.open(db, boot_id=UUID(int=3, version=4)) as store:
        return list(store.replay())


def test_adv_0003_07_unkeyed_digest_does_not_detect_deliberate_edit(tmp_path: Path) -> None:
    db = _journal_with_three(tmp_path)
    raw = sqlite3.connect(db)
    (blob,) = raw.execute("SELECT raw FROM journal WHERE sequence = 1").fetchone()
    raw.close()
    forged = bytes(blob).replace(b'"tenant_id":"sim-tenant"', b'"tenant_id":"sim-tenanu"')
    assert forged != bytes(blob)
    _tamper(
        db,
        (
            "UPDATE journal SET raw = ?, raw_sha256 = ? WHERE sequence = 1",
            (forged, hashlib.sha256(forged).hexdigest()),
        ),
    )
    # Lo que T29 promete: la fila editada (con huella recalculada) se detecta.
    with pytest.raises(JournalCorrupted):
        _reopen_and_replay(db)


def test_adv_0003_07b_deleted_journal_row_is_not_detected(tmp_path: Path) -> None:
    db = _journal_with_three(tmp_path)
    _tamper(db, ("DELETE FROM journal WHERE sequence = 1", ()))
    # Lo que T29 promete para "borrar ... un evento": el borrado se detecta.
    with pytest.raises(JournalCorrupted):
        _reopen_and_replay(db)


# ---------------------------------------------------------------------------
# ADV-0003-08 (ROJO): el escritor único y el WAL dependen del *nombre* del archivo
# (``<base>.writer``, ``<base>-wal``), no del inodo. Un enlace duro a la misma base:
# (a) con el escritor vivo, el segundo ``open`` no da ``StoreLocked`` sino un
#     ``StoreError`` genérico (SQLITE_IOERR_SHORT_READ);
# (b) tras un kill -9 con WAL sin checkpoint, el alias abre sin error, ve un journal vacío
#     (``next_sequence`` 0 con 40 eventos confirmados) y acepta un evento cuyo ACK se pierde
#     al reabrir por el nombre original. ``integrity_check`` sigue en ``ok``.
# ---------------------------------------------------------------------------

CHILD = Path(__file__).resolve().parents[1] / "_support" / "crash_child.py"


def test_adv_0003_08a_hardlink_alias_with_live_writer_is_store_locked(tmp_path: Path) -> None:
    db = tmp_path / "j.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as first:
        first.receive(make_event(0))
        alias = tmp_path / "alias.sqlite3"
        os.link(db, alias)
        # Rechazo explícito y tipado: ``StoreLocked`` (ADR-0014 §2) o ``UnsafePath`` (la base
        # tiene más de un nombre). Hoy: ``StoreError`` genérico (SQLITE_IOERR_SHORT_READ).
        with pytest.raises((StoreLocked, UnsafePath)):
            SqliteEventStore.open(alias, boot_id=UUID(int=4, version=4)).close()


def test_adv_0003_08b_hardlink_alias_after_crash_loses_an_acked_event(tmp_path: Path) -> None:
    db = tmp_path / "j.sqlite3"
    result = subprocess.run(
        [sys.executable, str(CHILD), str(db), "50", "1", "--suicide-after", "40"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == -signal.SIGKILL
    alias = tmp_path / "alias.sqlite3"
    os.link(db, alias)
    other = make_event(0, eid=999, device_id="sim-device-02")
    try:
        with SqliteEventStore.open(alias, boot_id=UUID(int=4, version=4)) as store:
            seen = store.next_sequence("sim-device-01")
            acked = store.receive(other)
    except (StoreLocked, UnsafePath):
        rejected = True
    else:
        rejected = False
    with SqliteEventStore.open(db, boot_id=UUID(int=5, version=4)) as store:
        store.process_inbox()
        assert store.next_sequence("sim-device-01") == 40, "se perdieron eventos confirmados"
        kept = [e.event_id for e in store.replay("sim-device-02")]
    if rejected:
        return  # el alias se rechazó con un error tipado: correcto
    # Si el alias abre, tiene que ver los 40 confirmados y su ACK tiene que sobrevivir.
    assert seen == 40, f"el alias vio next_sequence={seen} con 40 eventos confirmados"
    assert acked.event_id in kept, "un evento con ACK se perdió"
