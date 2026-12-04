"""Verificador 10 del PR #13 (Sprint 4, PR A): la corrección de V9-0013-01 a -04 (6d02b5a).

El chequeo de red del sitio (INV-01) se lee como lo lee su test: línea a línea, con las
cargas permitidas borradas antes. Los casos que no detecta y que el navegador sí carga
están ``xfail(strict=True)`` con su motivo. Las formas de URL siguen el estándar WHATWG
URL (el parser de los navegadores; comprobado con ``new URL(u, "https://s.invalid/")`` de
Node 22): ``\\`` vale como ``/`` en esquemas especiales, el esquema no distingue
mayúsculas, se quitan los tabuladores y saltos de línea de toda la URL y ``*`` no es un
carácter prohibido de host.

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


_inv01 = _load("_verif10_inv01", "invariants/test_inv01_no_actuation.py")


def _flags(text: str) -> bool:
    """¿El chequeo de INV-01 marca alguna línea de ``text``? (igual que su test)."""
    network, allowed = _inv01.NETWORK_CALL, _inv01.ALLOWED_SITE_LOADS
    return any(network.search(allowed.sub("", line)) for line in text.splitlines())


# ---------- lo que la corrección sí cierra ----------


@pytest.mark.parametrize(
    "text",
    [
        '<img src="https://%65vil.invalid/p.gif">',
        '<img src="https://ëvil.invalid/p.gif">',
        '<link rel="stylesheet" href="//_x.evil.invalid/s.css">',
        '<a style="background-image:url(https://evil.invalid/p.gif)" href="https://ok.invalid/">',
        '<img src="\\\\evil.invalid/p.gif">',
        '<img src="/\\evil.invalid/p.gif">',
        '<img src="http:evil.invalid/p.gif">',
        '<img src="https:/\t/evil.invalid/p.gif">',
        '<img src="https:/\n/evil.invalid/p.gif">',
        "<img src={`https://${host}/p.gif`} />",
        'const s = { url: "https://evil.invalid/t.js" };\n<script src={s.url}></script>',
        '<link href="http://fonts.gstatic.com/x">',
        '<img src={"\\/\\/evil.invalid/p.gif"} />',
    ],
)
def test_v10_v9_closed_cases_are_seen(text: str) -> None:
    assert _flags(text)


def test_v10_v9_current_site_is_clean() -> None:
    _inv01.test_static_site_makes_no_network_calls()


def test_v10_v9_allowed_forms_are_not_flagged() -> None:
    assert not _flags('<link href="https://fonts.googleapis.com/css2?family=X">')
    assert not _flags('<a href="https://ok.invalid/">fuente</a>')
    assert not _flags('<a class="x" href="https://ok.invalid/">fuente</a>')
    assert not _flags('{ id: "x", label: "y", url: "https://ok.invalid/a" },')
    assert not _flags('<svg xmlns="http://www.w3.org/2000/svg"></svg>')
    assert not _flags('<img src={"/a.png"} alt="" />')
    assert not _flags("<a href={s.url}>fuente</a>")


# ---------- V10-0013-01: regresión que sigue abierta (V9-0013-01) ----------


@pytest.mark.xfail(
    strict=True,
    reason="V10-0013-01: '//[^\\s/*]' no marca '//' seguido de '*' ni de un tabulador; el "
    "navegador carga https://*.evil.invalid y quita el tabulador. Antes de 7281428 los dos "
    "se veían (regresión de V9-0013-01 que sigue abierta)",
)
@pytest.mark.parametrize(
    "line",
    [
        '<img src="//*.evil.invalid/p.gif">',
        '<img src="//\tevil.invalid/p.gif">',
    ],
)
def test_v10_0013_01_hosts_seen_before_7281428_are_still_seen(line: str) -> None:
    assert _flags(line)


# ---------- V10-0013-02: URL sin '//' literal ni 'http(s):' en minúsculas (V9-0013-03) ----


@pytest.mark.xfail(
    strict=True,
    reason="V10-0013-02: la corrección de V9-0013-03 se apoya en 'http(s):' en minúsculas y "
    "en '//' literal; el navegador carga '/<TAB>/host', '/' + salto + '/host', 'h' + salto + "
    "'ttp:host', 'HTTP:host', 'HTTPS:\\\\host', '\\/\\host', '/\\host' dentro de srcset o "
    "de una expresión JSX que empieza por '/'",
)
@pytest.mark.parametrize(
    "text",
    [
        '<img src="/\t/evil.invalid/p.gif">',
        '<img src="/\n/evil.invalid/p.gif">',
        '<img src="h\nttp:evil.invalid/p.gif">',
        '<img src="HTTP:evil.invalid/p.gif">',
        '<img src="HTTPS:\\\\evil.invalid/p.gif">',
        '<img src="\\/\\evil.invalid/p.gif">',
        '<img srcset="/a.png 1x, \\\\evil.invalid/p.gif 2x">',
        '<img src={"/\\\\evil.invalid/p.gif"} />',
        '<img src={"/\\/evil.invalid/p.gif"} />',
        '<img src={"/" + "/evil.invalid/p.gif"} />',
    ],
)
def test_v10_0013_02_urls_without_a_lowercase_scheme_or_double_slash_are_seen(
    text: str,
) -> None:
    assert _flags(text)


# ---------- V10-0013-03: la excepción 'url:' sigue global (V9-0013-04) ----------


@pytest.mark.xfail(
    strict=True,
    reason="V10-0013-03: 'url: \"https://…\"' sigue borrándose en cualquier archivo; la "
    "corrección de V9-0013-04 solo marca src/srcset/poster/data/background={…} en "
    "minúsculas y <link href={…}> en una línea. srcSet (JSX), <base href>, <image href>, "
    "style con url(${…}), e.src = …, un <link> partido y un spread cargan la URL",
)
@pytest.mark.parametrize(
    "load",
    [
        "<img srcSet={s.url} alt='' />",
        "<base href={s.url} />",
        "<svg><image href={s.url} /></svg>",
        "<div style={{ backgroundImage: `url(${s.url})` }} />",
        'const e = document.createElement("script");\ne.src = s.url;\ndocument.head.append(e);',
        '<link rel="stylesheet"\n  href={s.url} />',
        "<img {...{ src: s.url }} alt='' />",
    ],
)
def test_v10_0013_03_a_url_field_loaded_through_a_variable_is_seen(load: str) -> None:
    component = 'const s = { url: "https://evil.invalid/t.js" };\n' + load
    assert _flags(component)


# ---------- V10-0013-04: escapes que se decodifican antes de cargar ----------


@pytest.mark.xfail(
    strict=True,
    reason="V10-0013-04 (PLAUSIBLE): el chequeo lee el texto fuente sin decodificar; el "
    "escape CSS '\\2f' y la referencia HTML '&#58;' dan '//' o ':' al navegador",
)
@pytest.mark.parametrize(
    "text",
    [
        '.x { background: url("\\2f\\2f evil.invalid/p.gif"); }',
        '<img src="http&#58;evil.invalid/p.gif">',
    ],
)
def test_v10_0013_04_escaped_urls_are_seen(text: str) -> None:
    assert _flags(text)


# ---------- V10-0013-05: la excepción de <a href> puede borrar otra etiqueta (V9-0013-02) ---


@pytest.mark.xfail(
    strict=True,
    reason="V10-0013-05: entre '<a' y 'href' la excepción admite '<', '{', '}', '=' y "
    "comillas, así que borra una etiqueta entera si antes en la línea hay un '<a' sin '>' "
    "(texto JSX o una comparación 'i <a.length') y el 'href' es otro atributo (data-href)",
)
@pytest.mark.parametrize(
    "line",
    [
        '<p>{"<a"}<img src={s.url} data-href="https://ok.invalid/" /></p>',
        '{i <a.length && <img src={s.url} data-href="https://ok.invalid/" />}',
    ],
)
def test_v10_0013_05_the_a_href_exception_does_not_erase_other_tags(line: str) -> None:
    assert _flags(line)
