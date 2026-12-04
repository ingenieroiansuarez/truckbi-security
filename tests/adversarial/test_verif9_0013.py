"""Verificador 9 del PR #13 (Sprint 4, PR A): la corrección de V8-0013-01 a -03 (7281428).

El chequeo de red del sitio (INV-01) se lee como lo lee su test: línea a línea, con las
cargas permitidas borradas antes. Los casos que no detecta y que el navegador sí carga
están ``xfail(strict=True)`` con su motivo. Las formas de URL siguen el estándar WHATWG
URL (el parser de los navegadores): ``\\`` vale como ``/`` en esquemas especiales, se
ignoran los tabuladores y saltos de línea, el host se decodifica de ``%XX`` y admite
Unicode (IDNA) y ``_``.

Todo es sintético: hosts ``*.invalid``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest


def _load(name: str, relative: str) -> Any:
    # ``--import-mode=importlib``: los módulos de test no se importan por nombre.
    path = Path(__file__).resolve().parents[1] / relative
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_inv01 = _load("_verif9_inv01", "invariants/test_inv01_no_actuation.py")


def _flags(text: str) -> bool:
    """¿El chequeo de INV-01 marca alguna línea de ``text``? (igual que su test)."""
    network, allowed = _inv01.NETWORK_CALL, _inv01.ALLOWED_SITE_LOADS
    return any(network.search(allowed.sub("", line)) for line in text.splitlines())


# ---------- lo que la corrección sí cierra ----------


@pytest.mark.parametrize(
    "line",
    [
        '<a href="/">Inicio</a><link rel="stylesheet" href="https://evil.invalid/s.css">',
        '<img src={"https://evil.invalid/p.gif"} alt="" />',
        'srcset="/a.png 1x, https://evil.invalid/b.png 2x"',
        'background-image: image-set("https://evil.invalid/a.png" 1x)',
        'new Audio("https://evil.invalid/a.mp3")',
        'new Worker("https://evil.invalid/w.js")',
        '<script>location.replace("https://evil.invalid/")</script>',
        '<body background="https://evil.invalid/p.gif">',
        '<img src="https:///evil.invalid/p.gif" alt="" />',
        '<a href="https://ok.invalid/"><img src="https://evil.invalid/p.gif"></a>',
        '<a href="https://ok.invalid/" style="background:url(https://evil.invalid/p.gif)">x</a>',
        "<link href='https://fonts.googleapis.com\\evil.invalid/s.css'>",
        '<iframe src="HTTPS://EVIL.INVALID/"></iframe>',
    ],
)
def test_v9_v8_02_absolute_loads_are_seen(line: str) -> None:
    assert _flags(line)


def test_v9_v8_02_current_site_is_clean() -> None:
    _inv01.test_static_site_makes_no_network_calls()


def test_v9_v8_02_allowed_forms_are_not_flagged() -> None:
    assert not _flags('<link href="https://fonts.googleapis.com/css2?family=X">')
    assert not _flags('<a href="https://ok.invalid/">fuente</a>')
    assert not _flags('{ id: "x", label: "y", url: "https://ok.invalid/a" },')
    assert not _flags('<svg xmlns="http://www.w3.org/2000/svg"></svg>')


# ---------- V9-0013-01: regresión, URL absolutas que antes se veían ----------


@pytest.mark.xfail(
    strict=True,
    reason="V9-0013-01: la lista positiva exige [A-Za-z0-9[] tras '//' y quitó las reglas "
    "de src=/href= que antes marcaban cualquier '//': un host con %XX, Unicode o '_' ya no "
    "se ve (antes de 7281428 sí)",
)
@pytest.mark.parametrize(
    "line",
    [
        '<img src="https://%65vil.invalid/p.gif" alt="" />',
        '<img src="https://ëvil.invalid/p.gif" alt="" />',
        '<link rel="stylesheet" href="//_x.evil.invalid/s.css">',
    ],
)
def test_v9_0013_01_hosts_seen_before_7281428_are_still_seen(line: str) -> None:
    assert _flags(line)


# ---------- V9-0013-02: la excepción de <a href> borra otros atributos ----------


@pytest.mark.xfail(
    strict=True,
    reason="V9-0013-02: ALLOWED_SITE_LOADS borra desde '<a' hasta el href ('[^>]*?'), así "
    "que una carga automática en un atributo anterior al href (style con url()) desaparece "
    "(antes de 7281428 se veía)",
)
def test_v9_0013_02_a_style_url_before_href_is_seen() -> None:
    assert _flags(
        '<a style="background-image:url(https://evil.invalid/p.gif)" href="https://ok.invalid/">'
        "x</a>"
    )


# ---------- V9-0013-03: URL que el navegador carga sin '//' literal ----------


@pytest.mark.xfail(
    strict=True,
    reason="V9-0013-03: la lista positiva solo reconoce '//' literal; el parser de URL del "
    "navegador acepta '\\\\', 'http:host', tabuladores y saltos de línea dentro de la URL, y "
    "una plantilla '//${...}'",
)
@pytest.mark.parametrize(
    "text",
    [
        '<img src="\\\\evil.invalid/p.gif" alt="" />',
        '<img src="/\\evil.invalid/p.gif" alt="" />',
        '<img src="https:\\\\evil.invalid/p.gif" alt="" />',
        '<img src="http:evil.invalid/p.gif" alt="" />',
        '<img src="https:/\t/evil.invalid/p.gif" alt="" />',
        '<img alt="" src="https:/\n/evil.invalid/p.gif" />',
        "<img src={`https://${host}/p.gif`} alt='' />",
    ],
)
def test_v9_0013_03_urls_without_a_literal_double_slash_are_seen(text: str) -> None:
    assert _flags(text)


# ---------- V9-0013-04: la excepción ``url:`` vale en cualquier archivo ----------


@pytest.mark.xfail(
    strict=True,
    reason="V9-0013-04: 'url: \"https://…\"' se borra en cualquier archivo y contexto, no solo "
    "en los datos de citas: un componente puede declarar ahí la URL y cargarla por variable "
    "(src={s.url}) sin que ninguna línea se marque",
)
def test_v9_0013_04_a_url_field_loaded_through_a_variable_is_seen() -> None:
    component = (
        'const s = { url: "https://evil.invalid/t.js" };\n'
        "export const Tracker = () => <script src={s.url}></script>;\n"
    )
    assert _flags(component)
