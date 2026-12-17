"""L6: el verificador de licencias (G17) acepta la lista permitida y rechaza copyleft."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_licenses", ROOT / "tools/check_licenses.py")
assert spec is not None
assert spec.loader is not None
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


@pytest.mark.parametrize(
    "text",
    [
        "MIT",
        "MIT License",
        "BSD License",
        "BSD-3-Clause",
        "Apache-2.0",
        "Apache-2.0 OR BSD-2-Clause",
        "Mozilla Public License 2.0 (MPL 2.0)",
        "PSF-2.0",
        "ISC",
        "MIT-0",
    ],
)
def test_allowed(text: str) -> None:
    assert tool.verdict("x", text) is None


@pytest.mark.parametrize(
    "text",
    [
        "GPL-3.0",
        "GNU Lesser General Public License v3 (LGPLv3)",
        "AGPL-3.0",
        "MIT OR GPL-2.0",
        "UNKNOWN",
        "",
        "Proprietary",
        "MIT-0 OR GPL-3.0",
        "MIT-0-modified",
    ],
)
def test_rejected(text: str) -> None:
    assert tool.verdict("x", text) is not None


def test_own_packages_only_with_exact_ref() -> None:
    assert tool.verdict("guardian-domain", "LicenseRef-Proprietary") is None
    assert tool.verdict("guardian-mock-cloud", "LicenseRef-Proprietary") is None
    assert tool.verdict("guardian-evil", "LicenseRef-Proprietary") is not None
    assert tool.verdict("other", "LicenseRef-Proprietary") is not None
