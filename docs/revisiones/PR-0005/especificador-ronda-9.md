# Informe del especificador (ronda 9, V8-01)

Ajusté `tests/spec/test_retention_saturation_spec.py` al sub-punto "saturado" reescrito en SPRINT-02-PLAN §5.5, que ahora tiene los bloques Qué se guarda, Cuándo se borra, Cuándo se calcula, P0, Persistencia, Alcance y Costo. Agregué los tests del bloque "Cuándo se borra".

**Resultado:**
- Pasé de 41 a 52 casos. Contra el working tree actual pasan los 52.
- Contra una copia de HEAD (`git archive HEAD` en el scratchpad) fallan 51 y pasa 1. El que pasa es el de control, `test_a_fresh_store_is_not_saturated_after_reopen`, y es lo esperado.

Escribí los tests solo desde el texto del contrato y desde `verificador-8.md`, sin leer el código de producción.

Antes de editar comprobé con `diff -q` que `test_retention_saturation_spec.antes-v8-01.py.txt` era idéntica al archivo. No la toqué. Al terminar, un `diff` contra esa copia muestra que **las únicas líneas quitadas son de docstrings**: no se debilitó ni se quitó ninguna aserción.

No usé `skip` ni `xfail`.

## Qué cambia el contrato en los tests existentes

Revisé los 41 casos de la ronda 8 contra el bloque "Cuándo se borra". Ninguno cambia de resultado.
- En todos los casos en que entra un `ACCEPTED` después de un rechazo, el evento que entra es más chico que el rechazo guardado. Por eso no lo borra.
- Los agregados que entran cobran 64 B, y los rechazos guardados son más grandes.
- Los P0 que entran nunca borran hacia abajo.

Por eso solo ajusté textos y extendí un test:

| Test | Cambio | Por qué |
|---|---|---|
| Docstring del módulo | C2 pasa a "Qué se guarda": queda "solo si es más grande" y se quita "o si el guardado ya cabe" (V8-02). C2b es nueva ("Cuándo se borra", V8-01). C3 y C3b quedan como "antes de que se borre". C4 aclara que un evento chico del general no lo borra. C7 agrega "o hasta que entre uno de ese tamaño". | Contrato nuevo. |
| `test_a_bigger_refusal_replaces_a_kept_one_that_already_fits` | Solo el docstring. Sigue valiendo por "solo si es más grande": la cámara es más grande que la ignición. | V8-02 quitó la cláusula de S-15. |
| `test_a_kept_refusal_marks_again_when_the_space_fills` | Solo el docstring. | La ignición que entra es más chica que la cámara guardada, así que no la borra (C2b) y la marca vuelve (C3b). |
| `test_refusal_bigger_than_the_whole_limit_marks_while_the_budget_is_short` | **Extendido.** Con el presupuesto que alcanza entra un latido del mismo tamaño (`ACCEPTED`). Al reabrir con un presupuesto chico (`used + 10`), `degraded` es `False`: el rechazo se borró. | C7 "o hasta que entre uno de ese tamaño" y C2b. |

## Tests nuevos (bloque "Cuándo se borra", C2b)

| Test | Frase | Qué comprueba |
|---|---|---|
| `test_accepted_event_erases_a_kept_refusal_of_its_size_or_less[smaller\|equal\|bigger]` | "un `ACCEPTED` de tamaño mayor o igual al guardado lo borra" | Ver el detalle debajo de la tabla. |
| `test_aggregate_with_new_rows_erases_only_a_kept_refusal_of_those_rows_or_less[rows\|heartbeat]` | "un `AGGREGATED` que cobra filas nuevas, por el tamaño de esas filas"; "un emisor externo solo logra que entren filas de 64 B, que no borran el rechazo de un latido" | Ver el detalle debajo de la tabla. |
| `test_a_general_entry_erases_upward[general_bigger\|general_smaller]` | "se borra el de su límite y los de los límites más altos" | Hay guardados un `config.applied` (protected, 463 B) y un `incident.action` (critical, 563 B). Entra un latido (497 B, borra el protected) o una ignición (366 B, no borra nada). Se reabre con dos presupuestos de prueba que aíslan cada límite, comprobados antes con `fits()`. Con el de protected: `False` tras el latido, `True` tras la ignición. Con el de critical: siempre saturado, porque 563 B es más que lo que entró. |
| `test_a_p0_entry_never_erases_downward[protected_entry\|critical_entry]` | "nunca los de límites más bajos" | Ver el detalle debajo de la tabla. |
| `test_first_heartbeat_that_enters_after_a_refusal_clears_it` | Escenario V8-01 | Ver el detalle debajo de la tabla. |
| `test_sawtooth_of_heartbeats_flags_only_while_refusing` | V8-01 en régimen (el diente de sierra que pide el verificador 8) | 300 latidos con un presupuesto de 6 latidos. Tras cada `ACCEPTED`, `degraded` solo puede ser la regla vieja (`used ≥ general`). Tras cada `REFUSED`, `True`. Exige que haya habido compactaciones, más de 6 aceptados y al menos un rechazo. En una sonda temporal (que ya borré) dio 102 aceptados, 198 rechazados y 35 compactaciones. |

Los requisitos "un emisor externo con filas de 64 B no borra el rechazo de un latido" y "reemplazo solo si es más grande" también los cubren tests que ya existían:
- `test_aggregates_that_open_and_merge_ranges_do_not_clear_it` (V6-01) y `test_own_small_refusal_does_not_cover_the_heartbeat_refusal` (V7-01) exigen saturado después de cada agregado de +64 B. Si 64 B borrara el rechazo del latido, esos tests fallarían.
- `test_the_biggest_refusal_that_does_not_fit_is_kept` y `test_a_bigger_refusal_replaces_a_kept_one_that_already_fits` cubren el reemplazo.

**Detalle de `test_accepted_event_erases_a_kept_refusal_of_its_size_or_less`:**
- Dos latidos en el inbox y una cámara (456 B) `REFUSED`.
- `compact_heartbeats()` da 2, deja 4 filas y queda `False`.
- Entra el evento del caso: una ignición (más chica), otra cámara del mismo tamaño (se comprueba la igualdad) o un latido (más grande). Después entra un relleno chico que no borra nada.
- La ignición no borra: queda saturado (C3b). La cámara y el latido sí: queda `False`.
- `used_bytes` es exacto. Al reabrir, el resultado es el mismo.

**Detalle de `test_aggregate_with_new_rows_erases_only_a_kept_refusal_of_those_rows_or_less`:**
- Se usa `flood_individual_limit=1`. Un `identity.failed` aceptado llena la cuota.
- Con un hueco de 63 B se rechaza la fila de un dispositivo nuevo (64 B) o un latido.
- Se reabre con más presupuesto. La ventana no tiene agregados, así que no deja resumen y la cuota sigue.
- Entra un agregado de otro dispositivo nuevo (`flood` +64 B exactos) y un `panic.pressed`, que deja un hueco de 32 B exactos.
- Si lo guardado eran las filas, el agregado las borró: `False`. Si era el latido, no lo borró: `True`.

**Detalle de `test_a_p0_entry_never_erases_downward`:**
- Hay guardados una ignición (general), un `config.applied` (protected) y un `panic.pressed` (critical).
- Entra un `maintenance.window_opened` (protected, 510 B) o un `incident.action` (critical, 563 B).
- Con reservas enormes, donde solo el general podría marcar, el resultado es siempre saturado: nunca se borra hacia abajo.
- Sin reservas, donde el general cabe justo:
  - el protected que entra borró protected y critical, y da `False`;
  - el critical que entra solo borró critical, y da `True` porque el protected sigue.

**Detalle de `test_first_heartbeat_that_enters_after_a_refusal_clears_it`:**
- Dos latidos en el inbox con un hueco de 100 B. Un tercero sale `REFUSED`, se llama a `process_inbox()` y queda saturado.
- El cuarto latido entra porque la admisión compacta: `compactions` da `[2]` y `used = 256 + latido` exacto.
- `used + latido > general`, así que el cálculo solo daría `True`, pero el rechazo se borró y `degraded` es `False`. Al reabrir, igual.

## Ambigüedades

**Resueltas:**
- **S-15:** V8-02 quitó "o si el guardado ya cabe".
- **S-18:** el reemplazo solo por el más grande lo cubre.

**Siguen abiertas:**
- **S-05:** ventanas con agregados sin resumen intentado. Los tests de agregados se apoyan en que no degradan.
- **S-07.**
- **S-16:** al abrir sin presupuesto, el rechazo guardado se conserva. El test lo exige.
- **S-17:** un rechazo de igual tamaño no reemplaza, pero no es observable.

**Nuevas:**
- **S-19. Otras entradas al espacio general.** El contrato nombra solo `ACCEPTED` y `AGGREGATED` con filas como lo que borra. No dice si borra un resumen de inundación que entra por `process_inbox` u `open()`, ni una anomalía guardada (bucket `anomalies`). Entiendo que no, porque no son recibos. No hay test.
- **S-20. "Un emisor externo solo logra que entren filas de 64 B" no es exacto.**
  - Un emisor externo también logra `ACCEPTED` de `flood` uno a uno: hasta N por ventana y hasta 32 sensores de `tamper.detected`.
  - Con `device_id` y `sensor_id` de 63 caracteres (el máximo del patrón `id` del schema), un `tamper.detected` mide 499 B. Un latido de secuencia baja mide 497 B. Lo medí con un test temporal, que ya borré.
  - Por C2b, ese `ACCEPTED` borra el rechazo de un latido del mismo tamaño o menor, y además los rechazos de `protected` y `critical` de hasta 499 B (borrado hacia arriba).
  - **Cuánto importa:**
    - Para que el tamper entre tiene que haber lugar. En ese momento el latido también cabría, así que el borrado no miente en ese instante.
    - El siguiente latido rechazado vuelve a guardarse. El efecto es pasajero, como el diente de sierra normal.
    - Sí puede adelantar el apagado de un rechazo de P0 de hasta 499 B, que ningún latido borraría por tamaño. Por ejemplo, un `config.applied` de 463 B o un `panic.pressed` de 390 B.
  - No escribí un test, porque el contrato se contradice: la regla de C2b dice que lo borra y la frase sobre el emisor externo dice que no. Lo decide ian.
- **S-21. Borrado por un `ACCEPTED` de `flood`.** El borrado desde un `ACCEPTED` de clase `flood` (por ejemplo, un `identity.failed` bajo N) no tiene un test propio. Lo cubren por extensión los casos de `context` y `telemetry`, que comparten el límite general.

## Comandos y salida real

```text
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; cd /home/claude/truckbi-security
$ diff -q docs/revisiones/PR-0005/test_retention_saturation_spec.antes-v8-01.py.txt tests/spec/test_retention_saturation_spec.py
(sin diferencias antes de editar: IDENTICO)
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py
....................................................                     [100%]
52 passed in 3.39s
$ uv run ruff check tests/spec/test_retention_saturation_spec.py
All checks passed!
$ uv run ruff format --check tests/spec/test_retention_saturation_spec.py
1 file already formatted
$ uv run mypy
Success: no issues found in 20 source files
$ uv run mypy --strict tests/spec/test_retention_saturation_spec.py
Success: no issues found in 1 source file
```

`ruff format` reformateó el archivo una vez antes de esa corrida.

Contra la copia de HEAD en el scratchpad:

```text
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py
51 failed, 1 passed in 3.30s
PASSED tests/spec/test_retention_saturation_spec.py::test_a_fresh_store_is_not_saturated_after_reopen
```

Usé dos tests temporales en `tests/spec/`, uno para la sonda del diente de sierra y otro para medir tamaños. Los borré después de correrlos.

## Lo que no quedó probado

- No corrí los tests nuevos contra la implementación de la ronda 8, la que no borra. No tengo una copia de esa versión separada del working tree, y en la ronda 8 se me negó leer la copia del verificador.
- Por cómo están armados, con la regla de la ronda 8 deberían fallar:
  - `test_first_heartbeat_...` (el verificador 8 reprodujo ese mismo `True`);
  - los casos `equal` y `bigger` del test de `ACCEPTED`;
  - el caso `rows` del test de agregados;
  - el caso `general_bigger` del test de borrado hacia arriba;
  - el caso `protected_entry` del test de borrado hacia abajo;
  - el final del test de C7.
- No hice mutation testing; le toca al verificador.

Solo modifiqué `tests/spec/test_retention_saturation_spec.py` y creé este informe. No toqué los informes anteriores ni las copias `.antes-*.py.txt`, y no hice commit.
