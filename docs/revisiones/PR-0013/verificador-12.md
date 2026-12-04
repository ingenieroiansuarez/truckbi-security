# PR-0013: verificador 12

Verificador independiente. No escribí el código ni encontré los hallazgos. Rama `feat/sprint-04-outbox-sync`, HEAD `74676d8` (`test(inv01): corrige V11-0013-01 y -07 y propone R30`), comparado con `3d11fde` y `6d02b5a`.

Alcance: solo V11-0013-01 y V11-0013-07 (`PR-0013/verificador-11.md`), más regresiones de `74676d8` en `tests/invariants/test_inv01_no_actuation.py` y en el sitio real. V11-0013-02 a -06 siguen abiertos a propósito (propuestos como R30 a ian) y no los reabro.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V11-0013-01 | **VERIFICADO** |
| V11-0013-07 | **VERIFICADO**, con la observación I1 sobre la palabra "conexiones" |

Sin hallazgos nuevos con severidad. Cuatro observaciones (I1 a I4), ninguna bloqueante. No creé `test_verif12_0013.py`: no encontré un defecto que se pueda reproducir con un test que falle.

## Comandos ejecutados y resultados reales

Antes de cada `uv run` ejecuté `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

| Comando | Resultado |
|---|---|
| `git show 74676d8 --stat` | 4 archivos: `PR-0013.md`, `REGISTRO_RIESGOS.md`, `test_verif11_0013.py` (+3 −8), `test_inv01_no_actuation.py` (+3) |
| `git diff 3d11fde 74676d8 -- tests \| grep -E '^[-+].*(assert\|xfail\|def test)'` | Ninguna línea `-` con `assert` ni `def test`. En `test_inv01_no_actuation.py` solo se agregan 3 líneas (una alternativa más en `NETWORK_CALL`). En `test_verif11_0013.py` se quitan 4 `xfail` (2 de V11-01, 1 de V11-02, el de V11-07), sin tocar parámetros ni aserciones |
| `uv run pytest tests/adversarial/test_verif11_0013.py tests/adversarial/test_verif10_0013.py tests/adversarial/test_verif9_0013.py tests/invariants/test_inv01_no_actuation.py -q -p no:randomly -rxX` | **152 passed, 34 xfailed**. Ningún XPASS (todos los `xfail` son estrictos) |
| `uv run pytest tests/adversarial/test_verif11_0013.py -q -p no:randomly --runxfail` | 34 failed, 13 passed. Los 34 son V11-0013-02 a -06; los 13 que pasan incluyen los 2 casos de V11-01, el caso `<img src=\/\evil.invalid/p.gif>` de V11-02 y V11-07 |
| `uv run pytest tests/invariants/test_inv01_no_actuation.py::test_static_site_makes_no_network_calls tests/adversarial/test_verif11_0013.py::test_v11_current_site_is_clean -q -p no:randomly` | 2 passed: el sitio real (`apps/investor-site/src`) sigue limpio |
| `uv run ruff check` y `uv run ruff format --check` sobre los dos tests tocados | All checks passed. 2 files already formatted |
| `npx -y markdownlint-cli2@0.18.1 docs/revisiones/PR-0013.md docs/seguridad/REGISTRO_RIESGOS.md` (config del repo) | 0 errores en esos dos archivos. Los 299 errores que reporta son todos de `apps/investor-site/node_modules/**`, que existe solo en mi copia local y no en CI |
| `uv run pytest tests/invariants tests/adversarial tests/security -q -p no:randomly` | **634 passed, 53 xfailed** en 314 s. Cuadra con el verificador 11 (57 xfailed con integración y E2E) menos los 4 `xfail` quitados |
| Arnés en el scratchpad (`python3 -I harness.py`): extrae `NETWORK_CALL` y `ALLOWED_SITE_LOADS` de `6d02b5a`, `3d11fde` y `74676d8` con `git show <c>:tests/invariants/test_inv01_no_actuation.py` y los aplica a 12 960 líneas sin comillas: 9 prefijos de etiqueta × 10 atributos (con `SRC` y `srcSet`) × 4 formas de `=` × 9 valores con barras × 4 finales | Ver abajo |

Resultados del arnés:

- `6d02b5a` marca y `74676d8` no: **0** líneas. La regresión de V11-01 está cerrada en todo el barrido, no solo en los 2 ejemplos.
- `3d11fde` marca y `74676d8` no: **0** líneas. Es lo esperado: el commit solo agrega una alternativa a la expresión, y `re.search` sobre una alternancia no puede perder coincidencias.
- `74676d8` no marca 1 440 líneas: todas tienen el valor `\<TAB>evil.invalid`. Sin comillas, el tabulador termina el valor, que queda en `\` (ruta relativa del propio origen) y `evil.invalid` pasa a ser otro atributo. No es una carga.
- `74676d8` marca 11 520 líneas que `3d11fde` no marcaba (la clase sin comillas que V11-01 pedía).

No corrí mutmut ni las pruebas de carga: `74676d8` solo toca tests y documentación. Tampoco la suite de cobertura de `tests/unit tests/spec`, por la misma razón (el verificador 11 la dio en 100 % sobre `3d11fde` y este commit no cambia código de producción).

## Verificación por hallazgo

### V11-0013-01: VERIFICADO

- La regla nueva es `(?i:(?<![\w-])(?:src|href|srcset|poster|data|background|action|formaction)\s*=\s*[/\\]\s*[/\\])`. Cubre `src=\\host`, `src=/\host`, `src=\/host` y `src=\/\host`, en cualquier caja y con espacios alrededor de `=`.
- Los 2 casos de V11-01 pasan sin `xfail`, con la misma aserción (`assert _flags(line)`).
- El caso `<img src=\/\evil.invalid/p.gif>` de V11-02 también pasa ahora. Quitarle el `xfail` era obligatorio (con `strict=True` daría XPASS), y su aserción no cambió.
- En el barrido de 12 960 líneas no queda ninguna que `6d02b5a` marcara y `74676d8` no. Ninguna que `3d11fde` marcara se pierde.
- El sitio real sigue pasando `test_static_site_makes_no_network_calls`.

### V11-0013-07: VERIFICADO

- `PR-0013.md` cita ahora `connect-src 'self'`, `img-src 'self' data: blob:` y `script-src 'self' 'unsafe-inline'`. Las tres coinciden letra por letra con la cabecera `Content-Security-Policy` de `apps/investor-site/vercel.json`.
- Ya no dice que bloquea "cualquier carga externa". Dice que bloquea los subrecursos externos y que no bloquea la navegación (enlaces, `open()`, `meta refresh`), que es lo que midió el verificador 11.
- `test_v11_0013_07_pr_0013_quotes_the_csp_of_vercel_json` pasa sin `xfail` y sin cambios en su cuerpo. Fija contra `vercel.json` cada directiva que el documento cita: si alguien cambia la CSP o el texto, falla.
- La expresión del test (`CSP de \`vercel\.json\` \(([^)]*)\)`) aparece una sola vez en `PR-0013.md` (línea 26), así que lee la frase correcta.

## Observaciones (sin severidad)

- **I1 (V11-0013-07).** La frase nueva dice que la CSP bloquea "los subrecursos externos (imágenes, scripts, conexiones)". El verificador 11 dejó como PLAUSIBLE que WebRTC (V11-0013-06) no lo frena `connect-src`, y la CSP tampoco cubre `<link rel="dns-prefetch">` ni `preconnect` (no los probé en Chromium). La frase solo lista como excepción la navegación. Propuesta: agregar "ni, plausiblemente, WebRTC" para que el texto no prometa más que lo medido. El chequeo estático sí marca `dns-prefetch`/`preconnect` cuando llevan `//` o `https:`.
- **I2.** El párrafo de la línea 26 de `PR-0013.md` sigue diciendo de V10-0013-01 a -05 "corregidos, pendientes de verificador" y no menciona al verificador 11. La tabla sí está al día. Propuesta: actualizar esa frase como en las rondas anteriores.
- **I3.** La fila de V11-0013-02 en `PR-0013.md` dice "(14 casos)" y "Sin corregir". Uno de esos 14 (`<img src=\/\evil.invalid/p.gif>`) quedó corregido por la regla de V11-01: quedan 13 en `xfail`. El total de 34 de la sección "Tests que siguen `xfail`" sí es correcto (13 + 5 + 2 + 10 + 4).
- **I4.** La regla nueva da falsos positivos en la dirección segura: `const data = // comentario` y `href=/ /x` ahora se marcan; `let src = /\d+/;` se marca como en `6d02b5a`. Hoy no afecta al sitio (pasa limpio), pero un comentario o una expresión regular en un `.ts` del sitio puede hacer fallar INV-01 sin que haya carga.

## Lo que intenté y no encontró problema

- Que el commit quitara o cambiara una aserción o un parámetro: no lo hace (diff contra `3d11fde`).
- Que la regla nueva dejara de marcar algo que `3d11fde` o `6d02b5a` marcaban: 0 casos en 12 960 líneas.
- Mayúsculas (`SRC`, `srcSet`), espacios y tabulador alrededor de `=`, finales `>`, `/>`, otro atributo y fin de línea.
- Que el test de V11-07 sea vacuo: exige que la frase exista (`claim is not None`), que cite al menos una directiva (`quoted`) y compara cada una con `vercel.json`.
- G23 sobre los dos documentos tocados.

## Lo que no pude revisar

- WebRTC, `dns-prefetch` y `preconnect` bajo la CSP en Chromium (I1): no los ejecuté.
- La suite de integración y E2E completa, la de cobertura, mutmut y carga: el commit no toca código de producción.

## Archivos

- `docs/revisiones/PR-0013/verificador-12.md` (este informe, sin commit).
