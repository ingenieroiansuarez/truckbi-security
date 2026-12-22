"""CLI ``guardian``.

Códigos de salida: 0 todo válido, determinista, con el journal sano y las expectativas
cumplidas; 1 escenario inválido, no determinista, con pérdidas, duplicados, desorden o
base no íntegra en el journal, o con una expectativa (``expect``) que no se cumple
(desde el Sprint 3); 2 uso incorrecto o escenario no encontrado.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from collections.abc import Sequence
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import TextIO

from guardian_adapters.cloud import DeviceCredential, open_transport
from guardian_contracts import ContractViolation, Scenario, load_scenario
from guardian_edge.runner import EDGE_DEVICE_ID, RunReport, run_scenario
from guardian_edge.sync import Transport

__all__ = ["EXIT_FAILED", "EXIT_OK", "EXIT_USAGE", "main"]

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
# La llave privada: 32 bytes en base64url sin relleno, con salto de línea final opcional.
_DEVICE_KEY = re.compile(rb"([A-Za-z0-9_-]{43})\n?")
_SCENARIO_ID = re.compile(r"^S[0-9]{2}$")


class _UsageError(Exception):
    pass


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="guardian", description="TruckBI Guardian (Fase 1)")
    commands = parser.add_subparsers(dest="command", required=True)
    scenario = commands.add_parser("scenario", help="escenarios deterministas")
    actions = scenario.add_subparsers(dest="action", required=True)

    validate = actions.add_parser("validate", help="valida escenarios contra el schema")
    validate.add_argument("paths", nargs="+", type=Path)

    run = actions.add_parser("run", help="reproduce un escenario en el reloj virtual")
    run.add_argument("target", help="ID (SNN) o ruta a un archivo de escenario")
    run.add_argument("--replays", type=int, default=3)
    run.add_argument("--json", action="store_true", help="salida JSON")
    run.add_argument("--scenarios-dir", type=Path, default=Path("scenarios"))
    run.add_argument("--cloud-url", help="sincroniza con esta nube (con --device-key)")
    run.add_argument("--device-key", type=Path, help="archivo con la llave privada del edge")
    return parser


def _print_violation(where: str, exc: ContractViolation, out: TextIO) -> None:
    print(f"inválido: {where}", file=out)
    for issue in exc.issues:
        print(f"  {issue.path}: {issue.message}", file=out)


def _cmd_validate(paths: Sequence[Path], out: TextIO) -> int:
    # Un archivo inexistente es un error de uso (2), como en ``run`` (ADV-0002-06); los
    # demás archivos se validan igual y el 2 tiene prioridad sobre el 1.
    status = EXIT_OK
    missing = False
    for path in paths:
        if not path.is_file():
            print(f"error: no existe el archivo de escenario {path}", file=sys.stderr)
            missing = True
            continue
        try:
            scenario = load_scenario(path)
        except ContractViolation as exc:
            _print_violation(str(path), exc, out)
            status = EXIT_FAILED
        else:
            print(f"ok: {path} ({scenario.id}, {len(scenario.events)} eventos)", file=out)
    return EXIT_USAGE if missing else status


def _resolve(target: str, scenarios_dir: Path) -> Path:
    if _SCENARIO_ID.match(target):
        matches = sorted(scenarios_dir.glob(f"{target}_*.json"))
        if len(matches) != 1:
            found = "ninguno" if not matches else ", ".join(m.name for m in matches)
            raise _UsageError(f"se esperaba un archivo {target}_*.json en {scenarios_dir}: {found}")
        return matches[0]
    path = Path(target)
    if not path.is_file():
        raise _UsageError(f"no existe el archivo de escenario {path}")
    return path


def _report_dict(report: RunReport) -> dict[str, object]:
    return {
        "scenario_id": report.scenario_id,
        "deterministic": report.deterministic,
        "sequence_hashes": list(report.sequence_hashes),
        "pending": list(report.pending),
        "faults_applied": list(report.faults_applied),
        "journal_hashes": list(report.journal_hashes),
        "journal_checks": {
            "lost": report.journal_checks.lost,
            "duplicated": report.journal_checks.duplicated,
            "in_sequence_order": report.journal_checks.in_sequence_order,
            "integrity_ok": report.journal_checks.integrity_ok,
        },
        "journal_conflicts": report.journal_checks.conflicts,
        "passed": report.passed,
        "state_hashes": list(report.state_hashes),
        "live_state_hash": report.live_state_hash,
        "live_health": None if report.live_health is None else str(report.live_health),
        "final_state": _final_dict(report),
        "cloud": _cloud_dict(report),
        "expectations": [
            {"name": e.name, "ok": e.ok, "detail": e.detail} for e in report.expectations
        ],
        "transitions": [
            {
                "at_seconds": t.at_seconds,
                "dimension": t.dimension,
                "from": t.from_state,
                "to": t.to_state,
                "rule_id": t.rule_id,
                "cause_event_ids": [str(c) for c in t.cause_event_ids],
            }
            for t in report.transitions
        ],
        "incidents": [
            {
                "incident_id": str(i.incident_id),
                "kind": i.kind,
                "severity": i.severity,
                "status": str(i.status),
                "rule_id": i.rule_id,
                "source_event_ids": [str(e) for e in i.source_event_ids],
            }
            for i in report.incidents
        ],
        "journal": [e.model_dump(mode="json") for e in report.journal],
        "delivered": [e.model_dump(mode="json") for e in report.delivered],
    }


def _cloud_dict(report: RunReport) -> dict[str, int] | None:
    cloud = report.cloud
    if cloud is None:
        return None
    return {
        "attempts": cloud.attempts,
        "failed_attempts": cloud.failed_attempts,
        "synced": cloud.synced,
        "lost": cloud.lost,
        "duplicated": cloud.duplicated,
    }


def _final_dict(report: RunReport) -> dict[str, str]:
    final = report.final_state
    if final is None:
        return {}
    return {
        "security": str(final.security),
        "connectivity": str(final.connectivity),
        "power": str(final.power),
        "health": str(final.health),
    }


def _print_text(report: RunReport, out: TextIO) -> None:
    print(f"escenario {report.scenario_id}: {len(report.delivered)} eventos entregados", file=out)
    for event in report.delivered:
        print(
            f"  #{event.sequence} {event.occurred_at} {event.event_type} "
            f"source={event.source} event_id={event.event_id}",
            file=out,
        )
    verdict = "idénticas" if report.deterministic else "DISTINTAS"
    print(f"replays: {len(report.sequence_hashes)}, secuencias {verdict}", file=out)
    for i, digest in enumerate(report.sequence_hashes, start=1):
        print(f"  replay {i}: sha256 {digest}", file=out)
    for item in report.faults_applied:
        print(f"falla inyectada: {item}", file=out)
    checks = report.journal_checks
    edge = sum(e.device_id == EDGE_DEVICE_ID for e in report.journal)
    print(
        f"journal: {len(report.journal) - edge} eventos de entrada y {edge} del edge, "
        f"perdidos={checks.lost}, "
        f"duplicados={checks.duplicated}, conflictos={checks.conflicts}, "
        f"en_orden={checks.in_sequence_order}, integro={checks.integrity_ok}",
        file=out,
    )
    health = "-" if report.live_health is None else str(report.live_health)
    print(f"estado vivo: hash={report.live_state_hash}, salud={health}", file=out)
    final = _final_dict(report)
    print("estado final: " + ", ".join(f"{k}={v}" for k, v in final.items()), file=out)
    for t in report.transitions:
        print(
            f"  t={t.at_seconds} {t.dimension}: {t.from_state} -> {t.to_state} ({t.rule_id})",
            file=out,
        )
    if report.cloud is not None:
        cloud = report.cloud
        print(
            f"nube: {cloud.synced} sincronizados, perdidos={cloud.lost}, "
            f"duplicados={cloud.duplicated}, intentos={cloud.attempts} "
            f"({cloud.failed_attempts} fallidos), nuevos={cloud.new}",
            file=out,
        )
    for e in report.expectations:
        print(f"expect.{e.name}: {'ok' if e.ok else 'FALLA'} ({e.detail})", file=out)
    for item in report.pending:
        print(f"pendiente: {item}", file=out)


def _read_key(path: Path) -> bytes:
    """Los 32 bytes de la llave. Ningún error muestra lo que tiene el archivo."""
    try:
        with path.open("rb") as handle:
            raw = handle.read(64)
    except OSError as exc:
        raise _UsageError(f"no se pudo leer --device-key ({exc.strerror})") from None
    match = _DEVICE_KEY.fullmatch(raw)
    if match is None:
        raise _UsageError("--device-key no tiene una llave de 32 bytes en base64url")
    return base64.urlsafe_b64decode(match.group(1) + b"=")


def _cloud(url: str | None, key: Path | None) -> AbstractContextManager[Transport | None]:
    """El transporte de ``--cloud-url`` y ``--device-key``, que van juntos o no van."""
    if url is None and key is None:
        return nullcontext()
    if url is None or key is None:
        raise _UsageError("--cloud-url y --device-key van juntos")
    credential = DeviceCredential(EDGE_DEVICE_ID, _read_key(key))
    try:
        return open_transport(url, credential)
    except ValueError as exc:
        raise _UsageError(f"--cloud-url: {exc}") from None


def _cmd_run(args: argparse.Namespace, out: TextIO) -> int:
    if args.replays < 1:
        raise _UsageError("--replays debe ser >= 1")
    path = _resolve(args.target, args.scenarios_dir)
    session = _cloud(args.cloud_url, args.device_key)
    try:
        scenario: Scenario = load_scenario(path)
        with session as cloud:
            report = run_scenario(scenario, replays=args.replays, cloud=cloud)
    except ContractViolation as exc:
        _print_violation(str(path), exc, out)
        return EXIT_FAILED
    if args.json:
        print(json.dumps(_report_dict(report), ensure_ascii=False, indent=2), file=out)
    else:
        _print_text(report, out)
    ok = report.deterministic and report.journal_checks.ok and report.passed
    return EXIT_OK if ok else EXIT_FAILED


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    """Punto de entrada de la CLI. Devuelve el código de salida."""
    stream = out if out is not None else sys.stdout
    args = _parser().parse_args(argv)
    try:
        if args.action == "validate":
            return _cmd_validate(args.paths, stream)
        return _cmd_run(args, stream)
    except _UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
