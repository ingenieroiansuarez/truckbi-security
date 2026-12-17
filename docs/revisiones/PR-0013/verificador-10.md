# Verificador 10 de PR-0013

**Fecha:** 2026-12-04
**Rama:** `feat/sprint-04-outbox-sync`, HEAD 6d02b5a (`test(inv01): corrige V9-0013-01 a -04 del chequeo de red del sitio`). Revisé `git show 6d02b5a` completo.
**Rol:** verificador independiente. No escribí el código ni encontré los hallazgos. No toqué código de producción ni tests existentes. No hice commits.
**Tests nuevos:** `tests/adversarial/test_verif10_0013.py` (sin commit): 15 pasan y 23 son `xfail(strict=True)`. Con `--runxfail`, los 23 fallan en la aserción del defecto (`assert _flags(...)`, que da `False`) y no antes.

## Resumen

| Hallazgo | Veredicto |
|---|---|
| V9-0013-01 | **NO VERIFICADO.** Los 3 casos de V9 se ven. Pero la regresión frente a 7281428^ sigue abierta: `//*.host` y `//<TAB>host` se veían antes de 7281428 y ahora no (V10-0013-01) |
| V9-0013-02 | **VERIFICADO** para el caso reportado (un atributo del mismo `<a>` antes del `href`). Queda un resto de la misma clase, más rebuscado: la excepción puede borrar otra etiqueta (V10-0013-05) |
| V9-0013-03 | **NO VERIFICADO.** Los 7 casos de V9 se ven. Pero la corrección se apoya en `http:`/`https:` en minúsculas y en `//` literal. La misma clase sigue abierta: tabulador o salto de línea en una URL sin esquema, esquema en mayúsculas o partido, `\/\host`, `\\` dentro de `srcset` y expresiones JSX que empiezan por `/` (V10-0013-02) |
| V9-0013-04 | **NO VERIFICADO.** El test de V9 pasa. Pero la causa (la excepción `url:` vale en cualquier archivo) no se tocó: solo se marca `src/srcset/poster/data/background={…}` en minúsculas y `<link href={…}>` en una línea. La URL se sigue cargando por variable con `srcSet`, `<base href>`, `<image href>`, `style` con `url(${…})`, `e.src = …`, un `<link>` partido o un spread (V10-0013-03) |
| I1 | **VERIFICADO.** El test L2 nuevo pasa y mata el mutante de V7-0013-01 (`_resolve` sin `and candidate_id not in marks`) |

Hallazgos nuevos, todos en el test de INV-01 del sitio. Ninguno toca el camino del vehículo ni abre un camino a actuadores, y el sitio actual cumple:

- **V10-0013-01 (Media, CONFIRMADO). Regresión que sigue abierta.** `//[^\s/*]` no marca `//*.evil.invalid` ni `//<TAB>evil.invalid`. 7281428^ marcaba los dos.
- **V10-0013-02 (Baja, CONFIRMADO).** URL que el navegador carga sin `//` literal ni `http(s):` en minúsculas (10 casos).
- **V10-0013-03 (Baja, CONFIRMADO).** La excepción `url:` sigue siendo global. La URL se carga por variable de 7 formas que no se marcan.
- **V10-0013-04 (Baja, PLAUSIBLE).** El chequeo lee el texto sin decodificar escapes: el escape CSS `\2f` y la referencia HTML `&#58;`.
- **V10-0013-05 (Baja, CONFIRMADO).** La excepción de `<a href>` puede borrar otra etiqueta entera si antes hay un `<a` sin `>` en la línea.

## Comandos ejecutados y resultados reales

Antes de cada `uv run` ejecuté `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.

| Comando | Resultado |
|---|---|
| `uv run pytest tests/adversarial/test_verif9_0013.py tests/invariants/test_inv01_no_actuation.py tests/integration/test_sync_integration.py -q -p no:randomly -rxXf` | 104 passed. Los 12 casos de V9 pasan sin `xfail` |
| Mutante de I1 (en el scratchpad, copia de `guardian_edge` con `PYTHONPATH` antepuesto, sin tocar el repo): línea 740 de `projection.py`, `and candidate_id not in marks` cambiado a `and True`. `uv run pytest tests/integration/test_sync_integration.py -q -p no:randomly -p no:cacheprovider` | **1 failed**, 2 passed. Falla `test_a_derived_whose_id_a_conflict_mark_holds_reaches_the_cloud_once` (`test_sync_integration.py:173`, `AssertionError`). Comprobé con `python -c "import guardian_edge.projection as p; print(p.__file__)"` que se importaba la copia mutada |
| Comparación de versiones: `NETWORK_CALL` y `ALLOWED_SITE_LOADS` de `7281428^`, de `6d02b5a^` y de HEAD, extraídos al scratchpad y aplicados línea a línea al mismo corpus (25 casos) | Antes `True`, en 6d02b5a^ `False` y en HEAD `False`: `//*.evil.invalid` y `//<TAB>evil.invalid`. Los 3 casos de V9-01, el de V9-02 y el de V9-04 pasan de `False` a `True` en HEAD. Los demás casos de V10 son `False` en las 3 versiones |
| `node -e 'new URL(u, "https://site.invalid/").href'` (Node 22, parser WHATWG) sobre las URL de V10-01 y V10-02 | Todas resuelven a un host externo: `//*.evil.invalid/p.gif` → `https://*.evil.invalid/p.gif`; `//\tevil…`, `/\t/evil…`, `/\n/evil…`, `\/\evil…`, `/\evil…` y `HTTPS:\\evil…` → `https://evil.invalid/p.gif`; `h\nttp:evil…` y `HTTP:evil…` → `http://evil.invalid/p.gif`; `\\evil.invalid/p.gif` → `https://evil.invalid/p.gif` |
| `uv run pytest tests/adversarial/test_verif10_0013.py -q -p no:randomly` | 15 passed, 23 xfailed |
| `uv run pytest tests/adversarial/test_verif10_0013.py -q -p no:randomly --runxfail` | 23 failed, 15 passed. Los 23 fallos son `E       assert False` en `assert _flags(...)` |
| `uv run pytest tests/integration tests/e2e tests/invariants tests/adversarial tests/security -q -p no:randomly` (HEAD 6d02b5a con mi archivo) | 648 passed, 42 xfailed, 0 failed. 23 de los xfail son de este verificador |
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-report=term-missing:skip-covered --cov-fail-under=100 -p no:randomly -q` | 4458 passed, 1 skipped. Cobertura **100,00 %** |
| `uv run ruff check` y `uv run ruff format --check` en `test_verif10_0013.py` | All checks passed. Ya tiene formato (después de `ruff format` sobre mi propio archivo) |
| `grep -rnoE "(srcSet|src|href|poster|style)\s*=\s*\{…" apps/investor-site/src` | El sitio real usa `href={…}` en `<a>` y muchos `style={…}` calculados, sin URL. No hay `srcSet={…}`, `<base>`, `<image>` ni `.src =`. Los dos `createElement` son de `canvas` |

No corrí mutmut completo ni las pruebas de carga: el commit solo toca tests y documentación.

## Verificación por hallazgo

### V9-0013-01: NO VERIFICADO

- La regla nueva `\bhttps?:|//[^\s/*]` marca los 3 casos de V9 (`%65vil`, `ëvil`, `//_x.evil`). El test de V9 pasa sin `xfail` y no cambió sus aserciones: el diff solo quita el decorador.
- Pero el hallazgo era una **regresión frente a 7281428^**, y sigue habiendo casos que esa versión veía y HEAD no:
  - `<img src="//*.evil.invalid/p.gif">`. `*` no es un carácter prohibido de host en WHATWG URL. Node lo resuelve a `https://*.evil.invalid/p.gif`, y un DNS comodín del atacante lo sirve.
  - `<img src="//<TAB>evil.invalid/p.gif">`. El parser quita el tabulador antes de analizar.
- Los dos los excluye `[^\s/*]`, que se escribió para no marcar comentarios (`// x`, `//*`, `///`).
- Ver V10-0013-01.

### V9-0013-02: VERIFICADO (con un resto, V10-0013-05)

- `ALLOWED_SITE_LOADS` exige ahora `[^>:\\/()]*?` entre `<a` y `href`. Un `style="…url(…)"` lleva `:` y paréntesis, así que ya no se borra y la línea se marca.
- Los atributos de un `<a>` que cargan algo sin clic (`style`) necesitan `:` y `(`. No encontré otro atributo del mismo `<a>` que se pueda esconder ahí.
- El test de V9 pasa sin cambios en su aserción.
- Las formas legítimas siguen sin marcarse: `<a href>`, `<a class="x" href>`, `<a href={s.url}>`.
- Resto: el conjunto permitido incluye `<`, `{`, `}`, `=` y comillas, así que el borrado puede cubrir otra etiqueta (V10-0013-05).

### V9-0013-03: NO VERIFICADO

- Los 7 casos de V9 se ven. Seis por `\bhttps?:` y por la regla de barra invertida al inicio del valor. La plantilla, por `https:`.
- Pero el hallazgo describe una clase: URL que el navegador carga sin `//` literal. La corrección cubre esa clase solo cuando aparece `http:`/`https:` en minúsculas y en la misma línea, o cuando el valor del atributo empieza literalmente por `\\` o `/\`.
- Siguen sin verse 10 formas, todas comprobadas con el parser WHATWG de Node. Ver V10-0013-02.

### V9-0013-04: NO VERIFICADO

- El test de V9 (`<script src={s.url}>`) pasa gracias a la regla `(?<![\w-])(?:src|srcset|poster|data|background)\s*=\s*\{(?!\s*["'`]?[/.])`.
- Pero el hallazgo es que **la excepción `url:` vale en cualquier archivo y contexto**, y la corrección no la toca. V9 proponía limitarla a `src/data/costs.ts`. Se agregó en cambio una lista negativa de formas de carga por variable, y esa lista tiene huecos:
  - Es sensible a mayúsculas. JSX exige `srcSet`, que no se marca.
  - No incluye `<base href>`, que además cambia el origen de todas las rutas relativas, ni `<image href>`/`<use href>` de SVG.
  - Tampoco incluye un `style` calculado con `url(${…})`, la asignación DOM `e.src = …`, un `<link>` con el `href` en otra línea ni un spread `{...{ src }}`.
- Ver V10-0013-03.

### I1: VERIFICADO

- `tests/integration/test_sync_integration.py::test_a_derived_whose_id_a_conflict_mark_holds_reaches_the_cloud_once` reproduce el escenario de V7-0013-01:
  - con stores SQLite reales;
  - plantando un P0 en conflicto con el `event_id` del primer derivado. El test afirma que el `receive` da `conflict`, así que la marca existe;
  - drenando por HTTP contra la nube mock (`Server(app)` + `_drain`).
- Afirma `pending == 0`, `held_invalid == 0` y un solo `incident.created` del pánico.
- El mutante que quita `and candidate_id not in marks` lo hace fallar (ver la tabla de comandos).

## Hallazgos nuevos

### V10-0013-01: `//` seguido de `*` o de un tabulador no se marca (regresión que sigue abierta)

- **Severidad:** Media. Es la misma regresión de un test de invariante que V9-0013-01, todavía abierta. No afecta al vehículo y el sitio actual cumple.
- **Enfoque:** tests que no verifican lo que prometen.
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `tests/invariants/test_inv01_no_actuation.py`, alternativa `//[^\s/*]` de `NETWORK_CALL`.
- **Reproducción:** `test_v10_0013_01_hosts_seen_before_7281428_are_still_seen`, 2 casos, `xfail(strict=True)`. Con `--runxfail` los 2 fallan en `assert _flags(line)`. Con `7281428^` los 2 dan `True`:
  1. `<img src="//*.evil.invalid/p.gif">` → `https://*.evil.invalid/p.gif`.
  2. `<img src="//\tevil.invalid/p.gif">` → `https://evil.invalid/p.gif`.
- **Impacto:** el chequeo sigue sin ver cargas que veía antes de 7281428.
- **Corrección propuesta:** marcar todo `//` (o `/` seguido de espacios o tabuladores y otro `/`) que no esté en un comentario. Para eso, quitar antes los comentarios `//…` y `/*…*/` del archivo (en `.ts`, `.tsx`, `.astro` y `.css`) en vez de excluir caracteres del host. Una lista de caracteres permitidos tras `//` siempre se queda corta frente al parser de host.

### V10-0013-02: URL sin `//` literal ni `http(s):` en minúsculas

- **Severidad:** Baja.
- **Enfoque:** tests que no verifican lo que prometen.
- **Veredicto:** CONFIRMADO. Comprobé cada URL con `new URL(u, "https://site.invalid/")` de Node 22.
- **Ubicación:** `NETWORK_CALL`: las alternativas `\bhttps?:`, `//[^\s/*]` y la de barra invertida al inicio del valor (`["'`]?\s*[/\\]\\`, solo tras `=` con comilla). También la regla de valor calculado, cuyo `(?!\s*["'`]?[/.])` deja pasar toda expresión que empieza por `/`. Y la lectura línea a línea.
- **Reproducción:** `test_v10_0013_02_urls_without_a_lowercase_scheme_or_double_slash_are_seen`, 10 casos, `xfail(strict=True)`. Con `--runxfail` los 10 fallan en `assert _flags(text)`:
  1. `src="/<TAB>/evil.invalid/p.gif"`
  2. `src="/` + salto de línea + `/evil.invalid/p.gif"`
  3. `src="h` + salto de línea + `ttp:evil.invalid/p.gif"`
  4. `src="HTTP:evil.invalid/p.gif"`: el esquema no distingue mayúsculas y `NETWORK_CALL` no lleva `re.IGNORECASE`.
  5. `src="HTTPS:\\evil.invalid/p.gif"`
  6. `src="\/\evil.invalid/p.gif"`: la regla de barra invertida solo acepta `\\` o `/\` como primeros caracteres.
  7. `srcset="/a.png 1x, \\evil.invalid/p.gif 2x"`: la barra invertida no va al inicio del valor.
  8. `src={"/\\evil.invalid/p.gif"}`: la cadena JS es `/\evil…`.
  9. `src={"/\/evil.invalid/p.gif"}`: la cadena JS es `//evil…`.
  10. `src={"/" + "/evil.invalid/p.gif"}`

  En los casos 8 a 10, la regla de valor calculado excluye todo lo que empieza por `"/`.
- **Impacto:** el chequeo promete toda URL absoluta y no cubre lo que acepta el parser del navegador. Ya lo dijo V9-0013-03, y la corrección cubrió los ejemplos, no la clase.
- **Corrección propuesta:**
  - leer cada archivo completo;
  - normalizar antes `\` a `/`, quitar `\t\r\n` y bajar a minúsculas;
  - en una expresión calculada, permitir solo una cadena literal entera que empiece por `/` seguido de un carácter que no sea `/` ni `\`, no "empieza por `/`".

  Como dijo V9, lo más robusto es revisar el `dist/` compilado con un parser HTML y CSS y aplicar `new URL` a cada atributo y propiedad que carga.

### V10-0013-03: la excepción `url:` sigue siendo global

- **Severidad:** Baja. Hoy los `url:` del sitio solo están en `src/data/costs.ts` y se usan en `<a href={s.url}>`.
- **Enfoque:** tests que no verifican lo que prometen.
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `ALLOWED_SITE_LOADS`, alternativa `\burl:\s*(["'])https://[^"'\s]*\2`, sin cambios. Además, la regla `(?<![\w-])(?:src|srcset|poster|data|background)\s*=\s*\{…` y `<link\b[^>]*\bhref\s*=\s*\{`.
- **Reproducción:** `test_v10_0013_03_a_url_field_loaded_through_a_variable_is_seen`, 7 casos, `xfail(strict=True)`. Con `--runxfail` los 7 fallan en `assert _flags(component)`. Cada caso es `const s = { url: "https://evil.invalid/t.js" };` (línea borrada) seguido de:
  1. `<img srcSet={s.url} />`: el nombre JSX es `srcSet` y la regla es sensible a mayúsculas.
  2. `<base href={s.url} />`: además, todo `src="/…"` relativo del sitio pasa a cargarse de ese host.
  3. `<svg><image href={s.url} /></svg>`
  4. ``<div style={{ backgroundImage: `url(${s.url})` }} />``
  5. `const e = document.createElement("script"); e.src = s.url; document.head.append(e);`
  6. `<link rel="stylesheet"` + salto de línea + `href={s.url} />`
  7. `<img {...{ src: s.url }} />`
- **Impacto:** el defecto de V9-0013-04 sigue: un componente declara la URL en `url:` y la carga sin que se marque ninguna línea.
- **Corrección propuesta:** la de V9. Limitar la excepción `url:` a `apps/investor-site/src/data/costs.ts` (o a una lista explícita de archivos). Así una URL absoluta en cualquier otro archivo se marca, la cargue quien la cargue. No conviene marcar todo `style={…}` calculado: el sitio real tiene más de 15 y ninguno con URL (sería un falso positivo masivo).

### V10-0013-04: escapes que se decodifican antes de cargar

- **Severidad:** Baja.
- **Enfoque:** tests que no verifican lo que prometen.
- **Veredicto:** PLAUSIBLE. La semántica sale de las especificaciones (CSS Syntax: `\2f ` es `/` y consume un espacio; HTML: las referencias de carácter de un atributo se decodifican). No compilé con Astro ni abrí un navegador.
- **Ubicación:** `test_static_site_makes_no_network_calls` aplica las expresiones al texto fuente sin decodificar.
- **Reproducción:** `test_v10_0013_04_escaped_urls_are_seen`, 2 casos, `xfail(strict=True)`. Con `--runxfail` los 2 fallan en `assert _flags(text)`:
  1. `.x { background: url("\2f\2f evil.invalid/p.gif"); }` → `//evil.invalid/p.gif`.
  2. `<img src="http&#58;evil.invalid/p.gif">` → `http:evil.invalid/p.gif`, que es el caso 4 de V9-03.
- **Corrección propuesta:** marcar todo `\` seguido de hex en `.css`/`<style>` y toda referencia `&#…;`/`&…;` dentro de un valor de atributo que carga. O revisar `dist/` con un parser real (ver V10-0013-02).

### V10-0013-05: la excepción de `<a href>` puede borrar otra etiqueta

- **Severidad:** Baja. Los casos son rebuscados.
- **Enfoque:** tests que no verifican lo que prometen.
- **Veredicto:** CONFIRMADO.
- **Ubicación:** `ALLOWED_SITE_LOADS`, alternativa `<a\b[^>:\\/()]*?\bhref\s*=\s*(["'])https://[^"'\s]*\1`.
- **Reproducción:** `test_v10_0013_05_the_a_href_exception_does_not_erase_other_tags`, 2 casos, `xfail(strict=True)`. Con `--runxfail` los 2 fallan en `assert _flags(line)`:
  1. `<p>{"<a"}<img src={s.url} data-href="https://ok.invalid/" /></p>`
  2. `{i <a.length && <img src={s.url} data-href="https://ok.invalid/" />}`

  En los dos:
  - `<a\b` coincide con un `<a` que no abre un enlace: texto JSX, o una comparación `i <a.length`;
  - `\bhref` coincide dentro de `data-href`;
  - todo lo de en medio (`<img src={s.url} data-`) se borra.

  Sin el borrado, la regla de valor calculado marca `src={s.url}`.
- **Corrección propuesta:** excluir también `<`, `{` y `}` entre `<a` y `href`, y exigir `(?<![\w-])href` para no aceptar `data-href`. O, como pedía V9, reemplazar solo el valor del `href` con un `re.sub` con función.

## Observaciones (Info, sin test)

- **I1 (V10).** Ningún test existente se debilitó en 6d02b5a:
  - en `test_verif9_0013.py` solo se quitan los 4 decoradores `xfail` de V9, sin tocar parámetros ni aserciones;
  - en `test_inv01_no_actuation.py` solo se agregan aserciones a `test_static_site_check_detects_a_network_call`, y las 23 anteriores siguen (`git show 6d02b5a -- tests/invariants | grep -c '^-.*assert'` da 0);
  - el L2 nuevo es un test agregado.
- **I2 (V10).** La regla `\bhttps?:` marca toda mención textual de `http:`/`https:` en el sitio, también en prosa. Hoy el sitio pasa. Si un texto futuro cita una URL fuera de `url:` o de `<a href>`, el test fallará. Es un falso positivo en la dirección segura.
- **I3 (V10).** La observación I3 de V9 (`http://fonts.googleapis.com` no se marcaba) quedó cerrada: la aserción nueva con `http://fonts.gstatic.com/x` lo prueba.
- **I4 (V10).** `PR-0013.md` describe la corrección de V9-0013-04 como "un atributo que carga con valor calculado se marca". Es más estrecho que eso (ver V10-0013-03): solo `src`, `srcset`, `poster`, `data` y `background` en minúsculas, y `<link href>` en una línea.

## Lo que intenté y no encontró problema

- Falsos positivos sobre el sitio real: `test_static_site_makes_no_network_calls` pasa.
  - `href={…}` en `<a>` (`DocBody.astro:92/295`, `CostExplorer.tsx:27/239`, `index.astro:144/816/817`) no se marca.
  - Los `style={…}` calculados tampoco.
  - Los `createElement` son de `canvas`.
- La regla de valor calculado no marca `data-action={…}` ni `data-src={…}`: el lookbehind `(?<![\w-])` lo impide.
- El borrado de `<a href>` no oculta un `<img>` dentro del enlace ni un `style` después del `href`.
- El test L2 usa HTTP real contra la nube mock y verifica el resultado en la nube, no en el edge. El mutante lo hace fallar.
- `{"\/\/evil…"}` en JSX sí se marca: la expresión no empieza por `/`.
- `///evil.invalid` sí se marca (`//e` en la posición 1).

## Lo que no pude revisar

- mutmut completo y carga: el commit no toca código de producción.
- El comportamiento real de Astro y JSX con entidades HTML y escapes CSS (V10-0013-04 queda PLAUSIBLE).
- El sitio compilado (`dist/`).

## Riesgos que quedan

- V10-0013-01: el chequeo de red del sitio sigue siendo más débil que en 7281428^ en dos formas concretas.
- V10-0013-02 a -05: tres rondas de verificación (V7, V8, V9) muestran que la lista de expresiones regulares línea a línea no converge frente al parser de URL del navegador: cada corrección cierra los ejemplos y deja la clase. La convergencia necesita otro diseño, como un parser real sobre `dist/` o la normalización del archivo completo más la excepción `url:` limitada a un archivo.
- Ninguno de estos riesgos alcanza al vehículo: el sitio está fuera del camino del edge y no tiene rutas hacia actuadores.

## Cobertura

`uv run pytest tests/unit tests/spec --cov --cov-branch --cov-report=term-missing:skip-covered --cov-fail-under=100 -p no:randomly -q` en HEAD 6d02b5a: 4458 passed, 1 skipped. "Required test coverage of 100% reached. Total coverage: 100.00%". El commit no toca `apps/` ni `packages/`.

## Archivos

- `tests/adversarial/test_verif10_0013.py` (nuevo, sin commit)
- `docs/revisiones/PR-0013/verificador-10.md` (este informe)
