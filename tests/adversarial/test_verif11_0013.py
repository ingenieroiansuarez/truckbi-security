"""Verificador 11 del PR #13 (Sprint 4, PR A): la corrección de V10-0013-01 a -05 (3d11fde).

El chequeo de red del sitio (INV-01) se lee como lo lee su test: línea a línea, con las
cargas permitidas borradas antes. Cada caso que no detecta y que el navegador sí carga
lleva su propio ``xfail(strict=True)``. Todas las cargas se comprobaron en Chromium 1243
(Playwright) sirviendo el fragmento desde ``https://site.test/`` y registrando las
peticiones a ``evil.invalid``; las URL, además, con ``new URL`` de Node 22.

Todo es sintético: hosts ``*.invalid``.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, relative: str) -> Any:
    # ``--import-mode=importlib``: los módulos de test no se importan por nombre.
    path = Path(__file__).resolve().parents[1] / relative
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_inv01 = _load("_verif11_inv01", "invariants/test_inv01_no_actuation.py")


def _flags(text: str) -> bool:
    """¿El chequeo de INV-01 marca alguna línea de ``text``? (igual que su test)."""
    network, allowed = _inv01.NETWORK_CALL, _inv01.ALLOWED_SITE_LOADS
    return any(network.search(allowed.sub("", line)) for line in text.splitlines())


def _xf(case: str, reason: str) -> Any:
    return pytest.param(case, marks=pytest.mark.xfail(strict=True, reason=reason))


_DECL = 'const s = { url: "https://evil.invalid/x" };\n'
_CSS = ".x {{ background: {} }}"

# ---------- lo que 3d11fde sí cierra ----------


@pytest.mark.parametrize(
    "text",
    [
        # V10-0013-01
        '<img src="//*.evil.invalid/p.gif">',
        '<img src="//\tevil.invalid/p.gif">',
        # V10-0013-05
        '<p>{"<a"}<img src={s.url} data-href="https://ok.invalid/" /></p>',
        '{i <a.length && <img src={s.url} data-href="https://ok.invalid/" />}',
        '{i <a && <img src={s.url} data-href="https://ok.invalid/" />}',
        # URL partida dentro de un atributo con comillas
        '<img src="//\nevil.invalid/p.gif">',
        '.x { background: url("//\\\nevil.invalid/p.gif"); }',
    ],
)
def test_v11_v10_closed_cases_are_seen(text: str) -> None:
    assert _flags(text)


def test_v11_current_site_is_clean() -> None:
    _inv01.test_static_site_makes_no_network_calls()


def test_v11_allowed_forms_are_not_flagged() -> None:
    assert not _flags('<link href="https://fonts.googleapis.com/css2?family=X">')
    assert not _flags('<a href="https://ok.invalid/">fuente</a>')
    assert not _flags('<a class="x" target="_blank" href="https://ok.invalid/">f</a>')
    assert not _flags('{ id: "x", label: "y", url: "https://ok.invalid/a" },')
    assert not _flags('<svg xmlns="http://www.w3.org/2000/svg"></svg>')
    assert not _flags('<img src={"/a.png"} alt="" />')
    assert not _flags("<a href={s.url}>fuente</a>")


# ---------- V11-0013-01: regresión de 3d11fde frente a 6d02b5a ----------

_R01 = (
    "V11-0013-01: 3d11fde exige comilla antes del valor; 6d02b5a marcaba el atributo sin "
    "comillas ('[\"'`]?'). Chromium carga https://evil.invalid/"
)


@pytest.mark.parametrize(
    "line",
    [
        _xf("<img src=\\\\evil.invalid/p.gif>", _R01),
        _xf("<img src=/\\evil.invalid/p.gif>", _R01),
    ],
)
def test_v11_0013_01_unquoted_backslash_urls_seen_by_6d02b5a_are_still_seen(line: str) -> None:
    assert _flags(line)


# ---------- V11-0013-02: misma clase de V10-0013-02/-04 fuera de un atributo con comillas -----

_R02 = (
    "V11-0013-02: la corrección de V10-0013-02/-04 solo mira el valor entre comillas de un "
    "atributo; en CSS, en un objeto style de JSX o sin comillas Chromium carga evil.invalid"
)


@pytest.mark.parametrize(
    "text",
    [
        # CSS: escapes de un carácter no hexadecimal, hex de otra letra, continuación, tab
        _xf(_CSS.format('url("/\\/evil.invalid/p.gif");'), _R02),
        _xf(_CSS.format("url(/\\/evil.invalid/p.gif);"), _R02),
        _xf(_CSS.format("url(http\\:evil.invalid/p.gif);"), _R02),
        _xf(_CSS.format("url(h\\ttp:evil.invalid/p.gif);"), _R02),
        _xf(_CSS.format('url("\\68 ttp:evil.invalid/p.gif");'), _R02),
        _xf(_CSS.format('url("/\\\n/evil.invalid/p.gif");'), _R02),
        _xf(_CSS.format('url("/\t/evil.invalid/p.gif");'), _R02),
        _xf(_CSS.format('url("/\\9 /evil.invalid/p.gif");'), _R02),
        # objeto style de JSX (cadena JS: \t es tabulador, \\ es una barra invertida)
        _xf('<div style={{ backgroundImage: "url(/\\t/evil.invalid/p.gif)" }} />', _R02),
        _xf('<div style={{ backgroundImage: "url(/\\\\evil.invalid/p.gif)" }} />', _R02),
        _xf('<div style={{ backgroundImage: "url(/" + "/evil.invalid/p.gif)" }} />', _R02),
        _xf("<div style={{ backgroundImage: `url(/\n/evil.invalid/p.gif)` }} />", _R02),
        # atributo sin comillas y atributo que carga fuera de la lista
        _xf("<img src=\\/\\evil.invalid/p.gif>", _R02),
        _xf('<link rel="preload" as="image" imagesrcset="\\\\evil.invalid/p.gif 1x" />', _R02),
    ],
)
def test_v11_0013_02_urls_outside_a_quoted_attribute_are_seen(text: str) -> None:
    assert _flags(text)


# ---------- V11-0013-03: referencias de carácter HTML no cubiertas (V10-0013-04) ----------

_R03 = (
    "V11-0013-03: solo se marcan '&#58;', '&#47;', '&#x2f;', '&#x3a;', '&sol;' y '&colon;' "
    "con ';'; HTML decodifica también sin ';', otras letras y '&Tab;'"
)


@pytest.mark.parametrize(
    "line",
    [
        _xf('<img src="http&#58evil.invalid/p.gif">', _R03),
        _xf('<img src="&#104;ttp:evil.invalid/p.gif">', _R03),
        _xf('<img src="/&Tab;/evil.invalid/p.gif">', _R03),
        _xf('<img src="/&#9;/evil.invalid/p.gif">', _R03),
        _xf('<img src="/&#47evil.invalid/p.gif">', _R03),
    ],
)
def test_v11_0013_03_html_character_references_are_seen(line: str) -> None:
    assert _flags(line)


# ---------- V11-0013-04: la excepción de <a href> borra un style con referencias ----------

_R04 = (
    "V11-0013-04: entre '<a' y 'href' se admiten atributos sin ':', '/' ni '('; escritos "
    "con referencias de carácter, el style del mismo <a> se borra y Chromium carga la imagen"
)


@pytest.mark.parametrize(
    "line",
    [
        _xf(
            '<a style="background-image&#58;url&#40;https&#58;&#47;&#47;evil.invalid&#47;p.gif'
            '&#41;" href="https://ok.invalid/">x</a>',
            _R04,
        ),
        _xf(
            '<a style="background-image&colon;url&lpar;https&colon;&sol;&sol;evil.invalid&sol;'
            'p.gif&rpar;" href="https://ok.invalid/">x</a>',
            _R04,
        ),
    ],
)
def test_v11_0013_04_the_a_href_exception_does_not_erase_an_encoded_style(line: str) -> None:
    assert _flags(line)


# ---------- V11-0013-05: la excepción 'url:' sigue global (V10-0013-03) ----------

_R05 = (
    "V11-0013-05: 'url: \"https://…\"' se sigue borrando en cualquier archivo y la lista de "
    "formas de cargar una variable no tiene fin: esta forma no se marca"
)


@pytest.mark.parametrize(
    "load",
    [
        _xf("el.innerHTML = '<img src=\"' + s.url + '\">';", _R05),
        _xf(
            'const e = document.createElement("script");\n'
            "Object.assign(e, { src: s.url });\ndocument.head.append(e);",
            _R05,
        ),
        _xf('e["src"] = s.url;', _R05),
        _xf('const p = { src: s.url };\n<img {...p} alt="" />', _R05),
        _xf('<div style={{ backgroundImage: "url(" + s.url + ")" }} />', _R05),
        _xf('el.style.backgroundImage = "url(" + s.url + ")";', _R05),
        _xf("<svg><image xlinkHref={s.url} /></svg>", _R05),
        _xf("<svg><filter><feImage href={s.url} /></filter></svg>", _R05),
        _xf('<link rel="stylesheet"\n  type="text/css" href={s.url} />', _R05),
        _xf('<link rel="preload" as="image" imageSrcSet={s.url} />', _R05),
    ],
)
def test_v11_0013_05_a_url_field_loaded_through_a_variable_is_seen(load: str) -> None:
    assert _flags(_DECL + load)


# ---------- V11-0013-06: salidas de red que no están en la lista ni las para la CSP -------

_R06 = (
    "V11-0013-06: navegar con open() global o con .click() en un <a href={…}>, WebRTC y "
    "fetchLater no se marcan; la navegación y WebRTC no los para la CSP de vercel.json"
)


@pytest.mark.parametrize(
    "text",
    [
        _xf(_DECL + "open(s.url);", _R06),
        _xf(_DECL + '<a id="go" href={s.url}>x</a>\ndocument.getElementById("go").click();', _R06),
        _xf('new RTCPeerConnection({ iceServers: [{ urls: "stun:evil.invalid:3478" }] });', _R06),
        _xf('fetchLater("/x");', _R06),
    ],
)
def test_v11_0013_06_other_network_exits_are_seen(text: str) -> None:
    assert _flags(text)


# ---------- V11-0013-07: PR-0013.md describe una CSP distinta de la de vercel.json ----------


def _csp() -> dict[str, str]:
    config = json.loads((ROOT / "apps/investor-site/vercel.json").read_text(encoding="utf-8"))
    value = next(
        h["value"]
        for block in config["headers"]
        for h in block["headers"]
        if h["key"] == "Content-Security-Policy"
    )
    return {d.split()[0]: d.strip() for d in value.split(";") if d.strip()}


@pytest.mark.xfail(
    strict=True,
    reason="V11-0013-07: PR-0013.md dice que la CSP lleva \"script-src 'self'\"; vercel.json "
    "lleva \"script-src 'self' 'unsafe-inline'\"",
)
def test_v11_0013_07_pr_0013_quotes_the_csp_of_vercel_json() -> None:
    doc = (ROOT / "docs/revisiones/PR-0013.md").read_text(encoding="utf-8")
    claim = re.search(r"CSP de `vercel\.json` \(([^)]*)\)", doc)
    assert claim is not None
    quoted = re.findall(r"`([^`]+)`", claim.group(1))
    assert quoted
    actual = _csp()
    for directive in quoted:
        assert actual.get(directive.split()[0]) == directive
