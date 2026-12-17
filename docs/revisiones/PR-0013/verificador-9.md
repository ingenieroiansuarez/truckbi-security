# Verificador 9 de PR-0013

**Fecha:** 2026-12-04
**Rama:** `feat/sprint-04-outbox-sync`. Verifiqué la corrección 7281428 (`fix(edge): corrige V8-0013-01 a -03`), con `git show 7281428` completo. Las suites las corrí sobre HEAD 285238d, que solo quita 4 tests adversariales declarados inválidos por ian y actualiza documentación: no toca `apps/`, `packages/`, `tests/unit` ni `tests/invariants`.
**Rol:** verificador independiente. No escribí el código ni encontré los hallazgos. No toqué código de producción ni tests existentes. No hice commits.
**Tests nuevos:** `tests/adversarial/test_verif9_0013.py` (sin commit): 15 pasan y 12 son `xfail(strict=True)`. Con `--runxfail`, los 12 fallan en la aserción del defecto (`assert _flags(...)`, que da `False`) y no antes.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V8-0013-01 | **VERIFICADO.** El test de V8 pasa sin `xfail`. Hay un test unitario nuevo, y el mutante que vuelve a `has_event` lo mata `tests/unit` |
| V8-0013-02 | **VERIFICADO** en los 8 casos de V8. Pero la corrección **debilita** el chequeo en otros casos que antes sí se detectaban (V9-0013-01, V9-0013-02). Sigue sin ver URL que el navegador carga (V9-0013-03, V9-0013-04) |
| V8-0013-03 | **VERIFICADO.** El mutante de `_resolve` sin `and candidate_id not in marks` ahora lo mata `tests/unit` |

Hallazgos nuevos, todos en el test de INV-01 del sitio. Ninguno toca el camino del vehículo ni abre un camino a actuadores:

- **V9-0013-01 (Media, CONFIRMADO). Regresión.** Ahora la regla exige `[A-Za-z0-9[]` después de `//`. Como se quitaron las reglas de `src=`, `href=` y `url(` que marcaban cualquier `//`, ya no se ven un host con `%XX`, un host Unicode ni un host que empieza con `_`. Antes de 7281428 los 3 se veían.
- **V9-0013-02 (Baja, CONFIRMADO). Regresión.** La excepción de `<a href>` borra todo lo que hay desde `<a` hasta el `href`. Si un `style="…url(https://otro)…"` va antes del `href`, desaparece. Antes de 7281428 se veía.
- **V9-0013-03 (Baja, CONFIRMADO).** El navegador carga URL que no tienen `//` literal: `\\host`, `/\host`, `https:\\host`, `http:host`, un tabulador o un salto de línea dentro de la URL, y una plantilla `//${…}`. Tampoco se veían antes, así que no es una regresión.
- **V9-0013-04 (Baja, CONFIRMADO).** La excepción `url: "https://…"` vale en cualquier archivo y en cualquier contexto. Un componente puede declarar ahí la URL y cargarla por variable sin que se marque ninguna línea.

## Comandos ejecutados y resultados reales

Antes de cada `uv run` ejecuté `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

| Comando | Resultado |
|---|---|
| `uv run pytest tests/adversarial/test_verif8_0013.py tests/invariants/test_inv01_no_actuation.py tests/unit/edge/test_projection_hardening.py -q -rxXf` (en 7281428) | 152 passed. Los 9 xfail de V8 ya pasan sin decorador |
| Mutante M1 (en el scratchpad, con `PYTHONPATH` antepuesto a una copia de `guardian_edge`, sin tocar el repo): `_resolve` sin `and candidate_id not in marks`. `uv run pytest tests/unit tests/spec -q -p no:randomly -p no:cacheprovider` | **1 failed**, 4457 passed, 1 skipped. Falla `test_a_derived_skips_the_id_of_a_conflict_mark`: el mutante muere |
| Mutante M2 (igual): `_free_tick_id` vuelve a `self._store.has_event(candidate)`. Mismo comando | **1 failed**, 4457 passed, 1 skipped. Falla `test_a_tick_skips_the_id_of_a_conflict_mark`: el mutante muere |
| Comprobé que la copia mutada era la que se importaba: `python -c "import guardian_edge.projection as p; print(p.__file__)"` | Imprime la ruta del scratchpad. `guardian_domain` sigue saliendo del repo |
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-report=term-missing:skip-covered --cov-fail-under=100 -p no:randomly -q` (HEAD 285238d) | 4458 passed, 1 skipped. Cobertura **100,00 %** |
| `uv run pytest tests/integration tests/e2e tests/invariants tests/adversarial tests/security -q -p no:randomly` (HEAD 285238d, con mi archivo) | 620 passed, 31 xfailed, 0 failed. 12 de los xfail son de este verificador |
| `uv run pytest tests/adversarial/test_verif9_0013.py -q` | 15 passed, 12 xfailed |
| `uv run pytest tests/adversarial/test_verif9_0013.py -q --runxfail` | 12 failed, 15 passed. Cada fallo es `assert _flags(...)` con `assert False` |
| Comparación con la versión anterior del chequeo: `git show 7281428^:tests/invariants/test_inv01_no_actuation.py` copiado al scratchpad, con `NETWORK_CALL`/`ALLOWED_SITE_LOADS` de antes y de ahora sobre los mismos casos | Antes `True` y ahora `False`: `%65vil`, `ëvil`, `//_x.evil`, `<a style=url(...) href>`. Antes `False` y ahora `False`: la plantilla `${host}` |
| `uv run ruff check` y `uv run ruff format --check` en `test_verif9_0013.py` | All checks passed. Ya tiene formato |

No corrí mutmut completo ni las pruebas de carga: no forman parte de esta verificación. Los dos mutantes los construí a mano.

## Verificación por hallazgo

### V8-0013-01: VERIFICADO

- `_free_tick_id` ahora usa `self._store.present([candidate])`. Con outbox, `present` usa `_SQL_PRESENT_IDS_OR_MARK`: journal, inbox y el `event_id` de `outbox_marks`. Sin outbox lee journal e inbox, igual que `has_event`. Para la base sin outbox el cambio no altera la semántica.
- `test_v8_0013_01_the_tick_does_not_take_the_id_of_a_mark` pasa sin `xfail` y no tiene cambios en sus aserciones. El diff solo quita el decorador.
- Test L1 nuevo: `tests/unit/edge/test_projection_hardening.py::test_a_tick_skips_the_id_of_a_conflict_mark`.
  - `_plant_mark` exige que el P0 plantado reciba `conflict`, así que la marca existe de verdad.
  - El test afirma que no hay anomalías a nombre del edge.
  - El mutante M2 (volver a `has_event`) lo hace fallar.
- `_free_tick_id` y `_resolve` son los dos únicos lugares del edge que eligen un `event_id` (`grep has_event|present(|occupied(` en `apps/edge/src`). Los dos miran ya las marcas.

### V8-0013-02: VERIFICADO en los 8 casos de V8, con regresiones

- Los 8 casos de `test_v8_0013_02_other_automatic_loads_are_seen` pasan sin `xfail`. También pasan en `test_v9_v8_02_absolute_loads_are_seen`, con hosts `evil.invalid`.
- También se detectan:
  - `https:///host`;
  - `<a href><img src=…></a>`;
  - un `style=url()` que va después del `href`;
  - `fonts.googleapis.com\otro`;
  - el esquema en mayúsculas.
- El sitio actual pasa: `test_static_site_makes_no_network_calls`. No se marcan:
  - las fuentes de Google;
  - el `<a href>` literal;
  - las citas `url:` de `costs.ts`;
  - el `xmlns` del W3C.
- Las aserciones de `test_static_site_check_detects_a_network_call`:
  - Solo cambió `assert not NETWORK_CALL.search('<a href=…>')`, que ahora pasa antes por `ALLOWED_SITE_LOADS`. Es coherente con el diseño nuevo.
  - Se agregan 6 aserciones. Ninguna se quitó sin reemplazo.
- **Pero el diff de `NETWORK_CALL` quita las alternativas `\b(?:src|action|…)\s*=…//`, `\bfrom…//`, `\burl\s*\(…//` y `^(?:(?!<a\b).)*?\bhref…//`.** Las reemplaza por `(?:https?:)?//[A-Za-z0-9\[]`, que no las cubre por completo. Esto debilita el test, cosa que CLAUDE.md prohíbe (V9-0013-01, V9-0013-02).

### V8-0013-03: VERIFICADO

- Ahora lo mata `tests/unit/edge/test_projection_hardening.py::test_a_derived_skips_the_id_of_a_conflict_mark`, sin depender de `tests/adversarial`. Es la selección de tests de `[tool.mutmut]`, que es `tests/unit` y `tests/spec`. Ver M1 arriba.
- Corrí el mismo mutante que construyó V8. Antes sobrevivía a 4704 tests y ahora falla 1 test unitario.
- V8 también pedía un test L2 de proyección más sincronización. No se agregó en `tests/integration`. Lo cubren los tests adversariales de V7 y V8 (`test_v8_v7_01_the_outbox_drains_and_the_cloud_gets_one_incident`). Lo dejo como observación (I1). No reabro el hallazgo, porque el defecto (el mutante que sobrevivía a L1 y L2) está cerrado.

## Hallazgos nuevos

### V9-0013-01: la lista positiva ya no ve hosts que antes sí veía

- **Severidad:** Media. Es una regresión de un test de invariante (un test debilitado). No afecta al vehículo y el sitio actual cumple.
- **Enfoque:** tests que no verifican lo que prometen.
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `tests/invariants/test_inv01_no_actuation.py`, última alternativa de `NETWORK_CALL`: `(?:https?:)?//[A-Za-z0-9\[]`.
- **Reproducción:** `test_v9_0013_01_hosts_seen_before_7281428_are_still_seen`, 3 casos, `xfail(strict=True)`. Con `--runxfail` falla `assert _flags(line)`. Con la versión 7281428^ los 3 dan `True`:
  1. `<img src="https://%65vil.invalid/p.gif">`: el parser de host del navegador decodifica `%65` y carga `evil.invalid`.
  2. `<img src="https://ëvil.invalid/p.gif">`: un host IDN, que se convierte a punycode y se carga.
  3. `<link rel="stylesheet" href="//_x.evil.invalid/s.css">`: `_` no es un carácter prohibido de host en WHATWG URL.
- **Impacto:** el chequeo, que es la garantía de la decisión de ian ("su código no puede hacer ninguna llamada de red"), deja de ver cargas que veía antes del commit.
- **Corrección propuesta:** marcar cualquier `(?:[a-z][a-z0-9+.-]*:)?//` (o `//` seguido de cualquier carácter que no sea espacio) que no quede borrado por `ALLOWED_SITE_LOADS`, sin exigir un carácter alfanumérico después. Si eso da falsos positivos con comentarios `//x` de JS, se pueden quitar los comentarios antes en vez de restringir el host.

### V9-0013-02: la excepción de `<a href>` borra atributos anteriores al `href`

- **Severidad:** Baja (regresión, el sitio actual cumple).
- **Enfoque:** tests que no verifican lo que prometen.
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `ALLOWED_SITE_LOADS`, alternativa `<a\b[^>]*?\bhref\s*=\s*(["'])https://[^"'\s]*\1`.
- **Reproducción:** `test_v9_0013_02_a_style_url_before_href_is_seen`, `xfail(strict=True)`. Con `--runxfail` falla `assert _flags(...)`. La línea es `<a style="background-image:url(https://evil.invalid/p.gif)" href="https://ok.invalid/">x</a>`:
  - el `style` se carga sin clic;
  - la sustitución borra `<a style="…url(https://evil…)" href="https://ok.invalid/"` completo;
  - con 7281428^ se marcaba (`\burl\s*\(…//`).

  Si el `style` va después del `href`, sí se detecta.
- **Corrección propuesta:** borrar solo el valor del `href` (por ejemplo `(?<=<a\b…)` con un grupo para la URL, o `re.sub` con una función que reemplace solo el grupo de la URL), no el texto entre `<a` y el `href`.

### V9-0013-03: URL que el navegador carga sin `//` literal

- **Severidad:** Baja.
- **Enfoque:** tests que no verifican lo que prometen.
- **Veredicto:** CONFIRMADO en el test. Tampoco se veían antes del commit, así que no es una regresión.
- **Ubicación:** `NETWORK_CALL` (solo reconoce `//`) y la lectura línea a línea de `test_static_site_makes_no_network_calls`.
- **Reproducción:** `test_v9_0013_03_urls_without_a_literal_double_slash_are_seen`, 7 casos, `xfail(strict=True)`. Con `--runxfail` los 7 fallan en `assert _flags(text)`. Según WHATWG URL, en esquemas especiales `\` equivale a `/`, y se quitan los tabuladores y saltos de línea:
  1. `src="\\evil.invalid/p.gif"`: con base `https:` se resuelve a `https://evil.invalid/p.gif`.
  2. `src="/\evil.invalid/p.gif"`.
  3. `src="https:\\evil.invalid/p.gif"`.
  4. `src="http:evil.invalid/p.gif"`: con otro esquema que la base, el parser pasa a *special authority ignore slashes* y toma `evil.invalid` como host.
  5. `src="https:/<TAB>/evil.invalid/p.gif"`.
  6. `src="https:/` y `/evil.invalid/p.gif"` partido en dos líneas: ninguna de las dos líneas tiene `//`.
  7. ``src={`https://${host}/p.gif`}``: después de `//` viene `$`.
- **Impacto:** el chequeo promete "toda URL absoluta" y no la cumple frente a las formas que acepta el parser del navegador.
- **Corrección propuesta:**
  - leer el archivo completo, sin dividirlo en líneas;
  - normalizar antes `\` a `/` y quitar `\t\r\n` dentro de los valores de atributo;
  - tratar también `[a-z]+:` seguido de un host sin barras;
  - en las plantillas, marcar `//${`.

  Otra opción, más robusta, es revisar el `dist/` compilado con un parser HTML y CSS y aplicar el parser de URL a cada atributo que carga.

### V9-0013-04: la excepción `url:` vale en cualquier archivo y contexto

- **Severidad:** Baja.
- **Enfoque:** tests que no verifican lo que prometen.
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `ALLOWED_SITE_LOADS`, alternativa `\burl:\s*(["'])https://[^"'\s]*\2`.
- **Reproducción:** `test_v9_0013_04_a_url_field_loaded_through_a_variable_is_seen`, `xfail(strict=True)`. Con `--runxfail` falla `assert _flags(component)` sobre este componente:

  ```tsx
  const s = { url: "https://evil.invalid/t.js" };
  export const Tracker = () => <script src={s.url}></script>;
  ```

  - la primera línea se borra;
  - la segunda no tiene URL literal;
  - el navegador carga `t.js`.
- **Impacto:** V8-0013-02 proponía una lista explícita de excepciones para los datos de texto declarados, como `costs.ts`. El commit la convierte en una excepción global por patrón. Hoy los `url:` del sitio solo están en `apps/investor-site/src/data/costs.ts` y se usan en `<a href={s.url}>` (`DocBody.astro:295`, `CostExplorer.tsx:239`), así que el sitio actual cumple.
- **Corrección propuesta:** limitar la excepción `url:` a `src/data/costs.ts`, o a una lista de archivos, y marcar en el resto `src={…url}`/`href={…}` fuera de `<a`.

## Observaciones (Info, sin test)

- **I1.** V8-0013-03 pedía también un test L2 (proyección más sincronización) fuera de `tests/adversarial`. No se agregó en `tests/integration`. El defecto de mutación está cerrado con L1, pero una regresión de V7-0013-01 en la integración solo la ve la suite adversarial.
- **I2.** La nueva regla `//[A-Za-z0-9\[]` marca un comentario JS sin espacio (`//comentario`) y un `<a` partido en varias líneas. Son falsos positivos y van en la dirección segura. No es un defecto, pero puede llevar a ampliar las excepciones a mano.
- **I3.** `http://fonts.googleapis.com/…` deja `http:` y no se marca: `(?:https:)?` es opcional y borra el resto. Es el mismo host permitido, pero en texto plano.
- **I4.** El chequeo solo mira `apps/investor-site/src`. `public/favicon.svg` solo tiene el `xmlns` del W3C, y `astro.config.mjs` tiene `site:` (metadato, no carga). No revisé `dist/`.

## Lo que intenté y no encontró problema

- Volver a quitar cualquiera de las dos correcciones de IDs ocupados por marcas: los dos mutantes mueren en `tests/unit`.
- Diferencia de semántica entre `present([x])` y `has_event(x)` sin outbox: es la misma consulta sobre journal e inbox.
- Otros lugares del edge que eligen `event_id` sin mirar las marcas: no hay.
- Debilitamiento de tests en `tests/unit` y `tests/adversarial` en 7281428: solo se quitan dos decoradores `xfail` de V8, y no cambia ninguna aserción.
- Una carga después de un `<a>` cerrado, un `style` después del `href`, `fonts.googleapis.com\host`, el esquema en mayúsculas y `https:///host`: se detectan.

## Lo que no pude revisar

- mutmut completo y carga: no forman parte de esta verificación.
- Que JSX y Astro decodifiquen entidades HTML en atributos (`https:&#47;&#47;…`): no lo comprobé con el compilador, así que no lo reporto.
- El sitio compilado (`dist/`).

## Riesgos que quedan

- V9-0013-01 y V9-0013-02: el commit debilita el chequeo de red del sitio frente a la versión anterior.
- V9-0013-03 y V9-0013-04: una lista positiva con expresiones regulares línea a línea sigue sin cubrir lo que acepta el parser de URL del navegador. La convergencia que buscaba V8-0013-02 no se logró por completo.
- I1: falta un L2 de la corrección de V7-0013-01 fuera de la suite adversarial.

## Archivos

- `tests/adversarial/test_verif9_0013.py` (nuevo, sin commit)
- `docs/revisiones/PR-0013/verificador-9.md` (este informe)
