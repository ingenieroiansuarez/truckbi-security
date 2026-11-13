"""Reproducciones adversariales del PR #3 (enfoques C, D y E). Cada test FALLA hoy.

Rama adv/3-cde. No modifica código de producción. Numeración ADV-0003-51 en adelante.
Datos 100 % sintéticos.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sqlite3
import stat
import threading
import time
from pathlib import Path
from uuid import UUID

import pytest

from _support.events import BOOT, make_event
from guardian_adapters.simulated import SIMULATION_IDENTITY, SimulatedSensorSource
from guardian_adapters.sqlite_store import (
    JournalCorrupted,
    ReceiptStatus,
    SqliteEventStore,
    StoreError,
    StoreLocked,
    UnsafePath,
    _translate,
)
from guardian_contracts import parse_event, serialize_event
from guardian_domain.clock import VirtualClock
from guardian_domain.ids import DeterministicIdGenerator
from guardian_edge.ingest import IngestPipeline
from guardian_edge.runner import EPOCH

ROOT = Path(__file__).resolve().parents[2]
PANIC = {"input_id": "panic-1", "mode": "silent"}
BOOT2 = UUID(int=2, version=4)


def _panic(sequence: int, eid: int) -> object:
    return make_event(
        sequence, eid=eid, event_type="panic.pressed", payload=PANIC, source="simulation"
    )


# ---------------------------------------------------------------- ADV-0003-51 (T29)


def test_adv51_deleted_p0_row_in_journal_is_detected(tmp_path: Path) -> None:
    """T29 dice que el digest por fila mitiga "borrar o colar un evento". Un digest sha256
    sin clave junto a la fila no detecta un borrado ni una fila nueva con su huella."""
    db = tmp_path / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(0), _panic(1, 500), make_event(2)])
        store.process_inbox()
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM journal WHERE event_type = 'panic.pressed'")
    conn.commit()
    conn.close()
    with SqliteEventStore.open(db, boot_id=BOOT2) as store, pytest.raises(JournalCorrupted):
        list(store.replay())  # hoy: devuelve [0, 2] sin error ni anomalía


def test_adv51_forged_row_with_recomputed_digest_is_detected(tmp_path: Path) -> None:
    db = tmp_path / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        store.process_inbox()
    forged = _panic(7, 900)
    raw = serialize_event(forged)  # type: ignore[arg-type]
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO journal (event_id, device_id, device_epoch, sequence, event_type, "
        "priority, raw, raw_sha256) VALUES (?, ?, 0, 7, 'panic.pressed', 'P0', ?, ?)",
        (str(forged.event_id), forged.device_id, raw, hashlib.sha256(raw).hexdigest()),  # type: ignore[attr-defined]
    )
    conn.commit()
    conn.close()
    with SqliteEventStore.open(db, boot_id=BOOT2) as store, pytest.raises(JournalCorrupted):
        list(store.replay())  # hoy: el pánico colado sale en el replay


# ---------------------------------------------------------------- ADV-0003-52


def test_adv52_one_corrupt_inbox_row_does_not_block_later_p0(tmp_path: Path) -> None:
    """Una sola fila dañada en el inbox hace fallar cada ``process_inbox`` (rollback de
    todo el lote): ningún evento posterior, tampoco un ``panic.pressed``, llega nunca al
    journal, y el writer de ``IngestPipeline`` muere en el primer intento."""
    db = tmp_path / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive(make_event(0))
        # Falla del medio sobre la fila ya confirmada (el store sigue abierto).
        side = sqlite3.connect(db)
        side.execute("UPDATE inbox SET raw_sha256 = '00' WHERE sequence = 0")
        side.commit()
        side.close()
        store.receive(_panic(1, 501))
        for _ in range(3):
            try:
                store.process_inbox()
            except JournalCorrupted:
                pass
        moved = [e.event_type for e in store.replay()]
    assert "panic.pressed" in moved, "el P0 quedó atascado detrás de la fila dañada"


# ---------------------------------------------------------------- ADV-0003-53


def test_adv53_callback_error_is_not_silent(tmp_path: Path) -> None:
    """Si ``on_persisted`` lanza, el hilo escritor muere sin fijar ``error``; ``offer``
    sigue devolviendo ``True`` y los eventos quedan en una cola que nadie consume."""
    with SqliteEventStore.open(tmp_path / "j.sqlite3", boot_id=BOOT) as store:
        pipeline = IngestPipeline(store, capacity=8, batch_size=1)
        pipeline.start()

        def boom(_receipt: object) -> None:
            raise RuntimeError("callback")

        hook = threading.excepthook
        threading.excepthook = lambda _args: None  # no ensuciar la salida del test
        try:
            assert pipeline.offer(make_event(0), boom)
            deadline = time.monotonic() + 5
            while pipeline._thread is not None and pipeline._thread.is_alive():
                if time.monotonic() > deadline:
                    break
                time.sleep(0.01)
            acks: list[object] = []
            accepted = pipeline.offer(make_event(1), acks.append)
            time.sleep(0.2)
        finally:
            threading.excepthook = hook
            pipeline.stop()
        # O el error queda expuesto y la oferta se rechaza, o el evento se persiste.
        assert pipeline.error is not None or not accepted or acks, (
            "offer aceptó un evento que nunca se va a persistir ni rechazar"
        )


# ---------------------------------------------------------------- ADV-0003-54


def test_adv54_open_does_not_chmod_an_existing_non_database(tmp_path: Path) -> None:
    """``_prepare`` hace ``touch`` y ``chmod 0600`` sobre la ruta y crea ``.writer`` al
    lado **antes** de saber que es una base SQLite. Apuntar el store a un archivo ajeno
    (configuración, ``/etc/...`` como root) le cambia los permisos aunque luego falle."""
    victim = tmp_path / "config.yaml"
    victim.write_text("no soy una base\n")
    victim.chmod(0o644)
    with pytest.raises(StoreError):
        SqliteEventStore.open(victim, boot_id=BOOT)
    assert stat.S_IMODE(victim.stat().st_mode) == 0o644, "el store cambió permisos ajenos"
    assert not victim.with_name("config.yaml.writer").exists()


def test_adv54_kernel_pseudo_file_is_unsafe_path(tmp_path: Path) -> None:
    """Un archivo de ``/proc`` (o ``/sys``) es S_ISREG: pasa ``_check_paths`` y el error
    que sale es un ``PermissionError`` crudo, no un ``StoreError``."""
    target = Path(f"/proc/{os.getpid()}/comm")
    if not target.is_file():
        pytest.skip("sin /proc")
    with pytest.raises(UnsafePath):
        SqliteEventStore.open(target, boot_id=BOOT)


# ---------------------------------------------------------------- ADV-0003-55


def test_adv55_symlinked_ancestor_is_rejected(tmp_path: Path) -> None:
    """ADR-0014 §7: "se rechazan rutas con enlaces simbólicos". Solo se mira el padre
    inmediato: un enlace dos niveles arriba se acepta."""
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real, target_is_directory=True)
    with pytest.raises(UnsafePath):
        SqliteEventStore.open(tmp_path / "link" / "sub" / "j.sqlite3", boot_id=BOOT).close()


def test_adv55_existing_directory_is_restricted_to_0700(tmp_path: Path) -> None:
    """ADR-0014 §7 y T29: "directorio 0700". Un directorio existente 0777 se usa tal cual."""
    data = tmp_path / "data"
    data.mkdir()
    data.chmod(0o777)
    try:
        SqliteEventStore.open(data / "j.sqlite3", boot_id=BOOT).close()
    except UnsafePath:
        return  # rechazarlo también es correcto
    assert stat.S_IMODE(data.stat().st_mode) == 0o700


# ---------------------------------------------------------------- ADV-0003-56 (INV-01 a)


def _audit_module() -> object:
    path = ROOT / "tests" / "invariants" / "test_inv01_runtime_audit.py"
    spec = importlib.util.spec_from_file_location("_adv_audit", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_adv56_runtime_audit_sees_sqlite_writes_outside_the_run() -> None:
    """R18 y el docstring del audit: "cualquier otra ruta, incluido un nodo /dev, se
    reporta". La conexión abierta dentro de ``guardian-run-*`` pasa el hook; un ``ATTACH``
    (o ``VACUUM INTO``) abre y escribe otro archivo desde C, sin evento de auditoría. Hoy
    solo lo frena el autorizador del store, que el hook no verifica."""
    audit = _audit_module()
    outside = f"/tmp/adv56-{os.getpid()}.db"  # noqa: S108 - archivo de prueba, se borra
    code = (
        "import os, sqlite3, tempfile; d = tempfile.mkdtemp(prefix='guardian-run-')\n"
        "    c = sqlite3.connect(os.path.join(d, 'j.db'))\n"
        f"    c.execute(\"ATTACH '{outside}' AS x\"); c.execute('CREATE TABLE x.t (v)'); c.close()"
    )
    anchor = "CONTROL = None  # el test de control reemplaza esta línea"
    probe = audit._PROBE.replace(anchor, code)  # type: ignore[attr-defined]
    assert probe != audit._PROBE  # type: ignore[attr-defined]
    try:
        seen = audit._run(probe)  # type: ignore[attr-defined]
        assert Path(outside).exists(), "el control no escribió fuera del run"
    finally:
        Path(outside).unlink(missing_ok=True)
    assert seen, "el hook no vio una base SQLite escrita fuera de guardian-run-*"


# ---------------------------------------------------------------- ADV-0003-57


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (779, JournalCorrupted),  # SQLITE_CORRUPT_INDEX
        (523, JournalCorrupted),  # SQLITE_CORRUPT_SEQUENCE
        (261, StoreLocked),  # SQLITE_BUSY_RECOVERY
        (517, StoreLocked),  # SQLITE_BUSY_SNAPSHOT
    ],
)
def test_adv57_extended_result_codes_are_classified(code: int, expected: type) -> None:
    """``sqlite_errorcode`` es el código **extendido** (una UNIQUE real da 2067); comparar
    con ``== SQLITE_CORRUPT`` deja cada variante extendida como ``StoreError`` genérico."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t (v UNIQUE)")
    conn.execute("INSERT INTO t VALUES (1)")
    with pytest.raises(sqlite3.IntegrityError) as real:
        conn.execute("INSERT INTO t VALUES (1)")
    assert real.value.sqlite_errorcode == 2067  # evidencia: Python expone el extendido
    exc = sqlite3.DatabaseError("x")
    exc.sqlite_errorcode = code  # type: ignore[misc]
    assert isinstance(_translate(exc), expected)


# ---------------------------------------------------------------- ADV-0003-58


def test_adv58_reused_sequence_does_not_hide_a_panic(tmp_path: Path) -> None:
    """Primero-gana: si la secuencia de un ``panic.pressed`` ya está ocupada (fuente que
    arranca con ``first_sequence`` por defecto 0, o una fuente que se adelanta), el pánico
    real es ``CONFLICT`` y nunca entra al journal que leerá el reducer."""
    db = tmp_path / "journal.sqlite3"
    with SqliteEventStore.open(db, boot_id=BOOT) as store:
        store.receive_many([make_event(s) for s in range(3)])
        store.process_inbox()
        ids = DeterministicIdGenerator(99)
        source = SimulatedSensorSource(SIMULATION_IDENTITY, VirtualClock(EPOCH), ids)
        panic = source.emit("panic.pressed", PANIC, "simulation")
        receipt = store.receive(panic)
        store.process_inbox()
        journal = [e.event_type for e in store.replay()]
    assert receipt.status is not ReceiptStatus.CONFLICT or "panic.pressed" in journal, (
        "un P0 genuino quedó fuera del journal por una secuencia repetida"
    )


# ---------------------------------------------------------------- ADV-0003-59


def test_adv59_anomalies_are_bounded_for_fresh_event_ids(tmp_path: Path) -> None:
    """``test_repeated_conflicts_do_not_grow_without_bound`` solo prueba el mismo evento.
    Con ``event_id`` nuevos y una secuencia ya usada, cada entrega guarda otra fila
    completa en ``anomalies``, tabla fuera de toda prioridad de ADR-0012."""
    with SqliteEventStore.open(tmp_path / "j.sqlite3", boot_id=BOOT) as store:
        store.receive(make_event(0))
        for n in range(1, 501):
            assert store.receive(make_event(0, eid=10_000 + n)).status is ReceiptStatus.CONFLICT
        assert len(store.anomalies()) <= 100, f"{len(store.anomalies())} anomalías completas"


# ---------------------------------------------------------------- ADV-0003-60


def test_adv60_offer_after_stop_is_not_counted_as_queue_full(tmp_path: Path) -> None:
    """``rejected_full`` se documenta como "ofertas rechazadas por cola llena", pero cuenta
    también las ofertas a un pipeline detenido o con el escritor caído (T31 mide mal)."""
    with SqliteEventStore.open(tmp_path / "j.sqlite3", boot_id=BOOT) as store:
        pipeline = IngestPipeline(store, capacity=8, batch_size=1)
        assert pipeline.offer(make_event(0)) is False
        assert pipeline.rejected_full == 0


def test_adv_helpers_are_valid() -> None:
    # Control: los eventos de prueba cumplen el contrato (el rojo de arriba no es un typo).
    assert parse_event(serialize_event(_panic(1, 1))).event_type == "panic.pressed"  # type: ignore[arg-type]
