# Verificador de las correcciones V-0016-NN y CI-0016-NN del PR #16

- Código verificado: `c8221b0` (corrección: `git diff 969d5cd..c8221b0`), en la rama `verif/0016-c`, worktree `/tmp/ver-a`.
- Tests propios: commit local `acf0b2ce7e733eaec41e640dea5aa5f2c99ac2b9`, `tests/adversarial/test_verif2_0016.py` (3 `xfail` estrictos). Sin push.
- Código de producción sin cambios: todas las mutaciones y prototipos se revirtieron.

**Resultado: 10 VERIFICADO y 1 NO VERIFICADO (CI-0016-04).** La opción de pytest que se agregó para mutmut impide recoger los tests, así que G08 no puede arrancar. Hay tres hallazgos nuevos: 1 Media y 2 Bajas.

## Tests de los verificadores contra sus originales

`git diff verif/0016-a c8221b0` y `git diff verif/0016-b c8221b0`, cada uno sobre su archivo, solo muestran borrada la marca `xfail` (una en cada archivo). Ninguna aserción cambió. El diff no toca `tests/spec`, `tests/system` ni los tests adversariales anteriores.

## Tabla por hallazgo

| Id | Resultado | Evidencia |
|---|---|---|
| V-0016-01 | VERIFICADO | El test original pasa. Si se quita `re.ASCII`, fallan ese test y uno unitario nuevo |
| V-0016-02 | VERIFICADO | El test pasa. Falla con `min(sequence)` y falla con una hora inventada en `accepted_at` |
| V-0016-03 | VERIFICADO | El test pasa. Falla si `provision.py` vuelve a mirar solo si existen los dos archivos |
| V-0016-51 | VERIFICADO | Con la imagen fijada y el comando del CI sobre un clon: 227 commits, 0 hallazgos, código 0. Con todo el árbol en un solo commit nuevo, que imita el squash, también 0 |
| V-0016-52 | VERIFICADO en lo reportado | Pasan los 3 casos originales, y fallan los 3 si se quita el corte. Queda libre también con TLS (1,02 s con plazo de 1 s) y con un cuerpo sin longitud (1,01 s). Quedan dos huecos: V2-0016-01 y -02 |
| V-0016-53 | VERIFICADO | El test pasa. Falla si se quita `if not alive` y falla si se quita `if not signer.accepted`; el verificador B no había probado la primera |
| V-0016-54 | VERIFICADO | Corrí la orden del paso con etiquetas de prueba. Presentes: las borra, aunque un contenedor use una, y no toca `:local`. Ausentes: código 0, así que no tapa el error de una construcción fallida. El paso en sí no corrió en GitHub |
| CI-0016-02 | VERIFICADO | Igual que V-0016-51. Las cuatro huellas de este PR son de commits ya reescritos. Siguen necesitando el visto bueno de ian |
| CI-0016-04 | **NO VERIFICADO** | La causa descrita es real, pero la corrección rompe la recogida de tests: V2-0016-03 |
| CI-0016-05 | VERIFICADO | semgrep con las reglas fijadas y la orden del CI: 0 hallazgos, código 0. Ver el detalle |
| CI-0016-06 | VERIFICADO | Bajé el cupo de la nube a 3 para forzar el 429: el test viejo falla y el nuevo pasa. Sin tocar nada, 10 iteraciones pasan |

### Detalle de CI-0016-05

- En `969d5cd`, `python/lang` da 6 avisos en los tres archivos corregidos: la expresión regular, 2 esperas y 3 `subprocess`.
- En `c8221b0`, con `--disable-nosem`, quedan los 5 de las herramientas. La expresión regular ya no se marca, y se arregló sin `nosemgrep`.
- Cada `nosemgrep` nombra una sola regla. Los tres `subprocess` usan listas de argumentos, sin shell.
- La validación nueva acepta lo mismo que la anterior con `re.ASCII`: 400 000 direcciones generadas, 46 526 válidas, 0 diferencias. Dos entradas patológicas de 200 000 caracteres se resuelven en 0,02 s en total.

### Detalle de CI-0016-06

El cambio no esconde pérdidas. Un 429 no se cuenta como confirmado, cualquier otra respuesta sigue teniendo que traer tres `accepted`, y el test exige al menos un lote confirmado por iteración. El registro dice que "el 429 se reintenta", pero el test descarta ese lote y manda otro. No cambia lo que se comprueba.

## Hallazgos nuevos

### V2-0016-03: la opción agregada para mutmut impide recoger los tests y G08 no arranca

- Severidad: Media (G08 en rojo impide fusionar; no da un verde falso)
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `pyproject.toml`, `[tool.mutmut] pytest_add_cli_args`
- Reproducción: `test_v2_0016_03_mutmut_options_can_collect_the_unit_tests` (`xfail` estricto). También con la primera orden de G08 en el CI, sobre un clon de `c8221b0`:

  ```
  python tools/mutation.py run "<patrón sin mutantes>.*"
  ERROR tests/unit/contracts/test_errors_and_json.py - TypeError: sequence item...
  failed to collect stats. runner returned 1
  ```

  Con esa opción, pytest 9.2.0 no convierte a texto los parámetros `bytes` y falla al armar el nombre del caso. El código de pytest lo advierte en un comentario. Recogida de `tests/unit` y `tests/spec`:

  | Opciones | Recogidos | Errores | Nombres que cambian en la segunda corrida |
  |---|---|---|---|
  | Antes de la corrección | 4936 | 0 | 19 |
  | `c8221b0` | 3746 | 7 archivos | 0 |
  | Propuesta de abajo | 4936 | 0 | 0 |

  Tres de los 19 casos, pedidos por su primer nombre en la segunda corrida, dan "not found". Eso confirma la causa que describe CI-0016-04. El problema no es solo de tildes: también pasa con cualquier barra invertida, como `\n`.
- Impacto: el job "G08 trozos a mutar" falla porque la salida no trae el texto que espera, y ningún mutante corre. Antes fallaban algunos archivos; ahora fallan todos.
- Corrección propuesta: quitar la opción y, en `tools/mutation.py`, reemplazar `_pytest.python._ascii_escaped_by_config` por una función que deje igual los `str` y siga escapando los `bytes`. Probé la recogida, no una corrida de mutmut.
- Estado: Abierto

### V2-0016-01: si el plazo vence mientras se abre la conexión, el corte se pierde

- Severidad: Baja (el efecto es el de V-0016-52, pero exige una conexión que tarde más de 60 s)
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `packages/adapters/src/guardian_adapters/cloud.py`, `_deadline` y `_session`
- Reproducción: `test_v2_0016_01_the_deadline_also_covers_a_slow_connection` (`xfail` estricto). Aparte, con sockets reales y el nombre resuelto a dos direcciones, la primera sin respuesta: con plazo de 1 s y 10 s de goteo, el cliente quedó retenido 11,2 s.
- Causa: el temporizador corta una sola vez. `pool.close()` no puede cerrar una conexión que httpcore todavía está abriendo, y además la saca del pool. Cuando la conexión termina de abrirse, la petición sigue sin plazo.
- Impacto: el límite de 30 s vale por operación. Tres direcciones que no contestan, o DNS, TCP y TLS lentos seguidos, pasan de 60 s. Después la nube puede retener al cliente cuanto quiera con cabeceras a goteo. Contradice §7.3 y el docstring de `OutboundPort`. No pierde eventos ni cambia una decisión de seguridad, y hoy solo lo usa el runner.
- Corrección propuesta: guardar el socket en cuanto se abre (la extensión `trace` de httpx lo entrega) y, al vencer o si ya venció, hacer `shutdown` sobre él. Un prototipo cerró este hallazgo y el siguiente: con él pasan los dos tests, los de V-0016-52 y los unitarios del archivo. No lo probé con TLS.
- Estado: Abierto

### V2-0016-02: el corte no despierta una lectura en silencio

- Severidad: Baja
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `packages/adapters/src/guardian_adapters/cloud.py`, `_session` (`pool.close`)
- Reproducción: `test_v2_0016_02_the_deadline_wakes_a_silent_read` (`xfail` estricto). Con plazo de 1 s y 5 s por operación, una nube que gotea 0,7 s y calla retiene al cliente 5,7 s.
- Impacto: en Linux, cerrar un socket no despierta a otro hilo que ya espera en él. El cliente queda libre cuando vence el límite por operación, así que el peor caso es de unos 90 s y no de 60 s. Tiene tope, a diferencia de V2-0016-01.
- Corrección propuesta: la misma, `shutdown` antes de cerrar. Si no, escribir en §7.3 que el tope real es 60 s más `HTTP_TIMEOUT_S`.
- Estado: Abierto

## Lo que intenté y no encontró problema

- **Regresión:** adversariales de los dos adversarios, unitarios del adaptador, del edge y de las herramientas de nube, y el E2E de `ConfigClient`: 740 pasan.
- **Un corte tardío que alcanza a la petición siguiente:** cerré el pool al azar desde otro hilo durante 25 s. Hubo 1693 respuestas correctas y 1157 `TransportError`; ninguna otra excepción.
- **Transporte inservible tras el corte:** si `_session` cierra el cliente en vez del pool, falla `test_the_deadline_cuts_and_the_next_attempt_still_works`.
- **Tests unitarios reemplazados:** el autor quitó `test_the_response_has_a_deadline`, que probaba el mecanismo viejo con un reloj falso. Los tres nuevos prueban el corte real, el cierre por defecto y que el temporizador no quede vivo.
- **Estáticos:** `ruff`, `mypy`, `import-linter` y la matriz de trazabilidad, limpios. Mi archivo pasa `ruff`, `mypy` y gitleaks.
- **Observaciones sin id:** los textos de T37, G21, T21 y `long-runs.yml` ya dicen lo que hace el código.

## Lo que no pude revisar

- **El CI en GitHub:** no lo consulté. El paso de borrado y G08 solo los reproduje aquí.
- **Mutación:** sin G08 funcionando, no hay puntaje de los archivos que cambia el PR. No corrí mutmut completo con la propuesta.
- **bandit, suites completas, cobertura, P4, DAST con ZAP y `tests/system`:** no los repetí en `c8221b0`.
