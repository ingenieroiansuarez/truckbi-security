"""G17: solo licencias de la lista permitida (QUALITY_GATES §1).

Lee la salida JSON de ``pip-licenses`` por la entrada estándar. Permitidas: MIT, BSD,
Apache-2.0, ISC, PSF, MPL-2.0 y MIT-0 (MIT sin atribución; la trae cffi, dependencia de
cryptography, en el Sprint 4). GPL/AGPL/LGPL o cualquier licencia no reconocida fallan
(requieren ADR). Los paquetes propios del workspace son ``LicenseRef-Proprietary``.
"""

from __future__ import annotations

import json
import re
import sys

ALLOWED = re.compile(
    r"^(MIT( License)?|MIT-0|BSD( License)?|BSD-[23]-Clause|Apache-2\.0|Apache Software License|"
    r"ISC( License)?|PSF-2\.0|Python Software Foundation License|MPL-2\.0|"
    r"Mozilla Public License 2\.0 \(MPL 2\.0\))$"
)
COPYLEFT = re.compile(r"GPL|AGPL|LGPL|SSPL|EUPL|CC-BY-SA", re.IGNORECASE)
# Solo los paquetes del workspace (ADV-0002, observación Info del adversario A/B): un
# paquete externo que se llame ``guardian-algo`` no hereda la excepción.
OWN_PACKAGES = frozenset(
    {
        "guardian-domain",
        "guardian-contracts",
        "guardian-adapters",
        "guardian-edge",
        "guardian-mock-cloud",
    }
)


def verdict(name: str, license_text: str) -> str | None:
    """``None`` si se permite; si no, el motivo."""
    if name in OWN_PACKAGES and license_text == "LicenseRef-Proprietary":
        return None
    if COPYLEFT.search(license_text):
        return "copyleft: requiere ADR"
    options = [part.strip() for part in re.split(r"\s+OR\s+|;", license_text) if part.strip()]
    if options and any(ALLOWED.match(option) for option in options):
        return None
    return "licencia no reconocida en la lista permitida"


def main() -> int:
    packages = json.load(sys.stdin)
    failures = [
        f"{p['Name']} {p['Version']}: {p['License']} ({why})"
        for p in packages
        if (why := verdict(p["Name"], p["License"])) is not None
    ]
    for line in failures:
        print(f"::error::G17 {line}")
    print(f"G17: {len(packages)} paquetes revisados, {len(failures)} rechazados")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
