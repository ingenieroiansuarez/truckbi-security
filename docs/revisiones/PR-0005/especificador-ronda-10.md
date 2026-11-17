# Informe del especificador (ronda 10, V9-01)

Ajusté `tests/spec/test_retention_saturation_spec.py` al bloque "Cuándo se borra" de SPRINT-02-PLAN §5.5. Cubre V9-01 a V9-05 de `verificador-9.md`.

**Resultado:**
- El archivo pasó de 52 a 62 casos. Contra el working tree actual pasan los 62.
- Contra una copia de HEAD (`git archive HEAD` en el scratchpad) fallan 61. Pasa solo el de control, `test_a_fresh_store_is_not_saturated_after_reopen`.

Escribí los tests solo desde el texto del contrato y del verificador, sin leer el código de producción.

Antes de editar comprobé con `diff -q` que `test_retention_saturation_spec.antes-v9-01.py.txt` era idéntica al archivo. No la toqué. Al terminar, el `diff` contra esa copia muestra que las únicas líneas quitadas son docstrings y comentarios. También cambió la firma de `heartbeat_payload()`, que ahora recibe `uptime_s=3600` con el mismo valor por defecto. No se quitó ni se debilitó ninguna aserción. No usé `skip` ni `xfail`.

## Tabla de cambios

| Test | Tipo | Qué y por qué |
|---|---|---|
| Docstring del módulo, C2b | Cambiado (V9-05) | Ahora dice que un agregado borra por sus filas y nunca por su JSON, y que hacia arriba solo borra si el rechazo cabe también después de la entrada (V9-01). Agrega que sin presupuesto no se borra nada (V9-02) y que un `tamper.detected` externo de hasta 499 B puede entrar (S-20). También dice que los resúmenes y las anomalías no borran (S-19). Se quitó la frase falsa "solo logra que entren filas de 64 B". |
| Constantes `LONG_DEVICE` y `LONG_SENSOR`, helper `long_tamper`, parámetro `uptime_s` de `heartbeat_payload` | Nuevo | Sirven para armar un emisor externo con identificadores del largo máximo del patrón `id` (63 caracteres) y un latido 1 B más chico. |
| `test_sawtooth_of_heartbeats_flags_only_while_refusing` | Docstring y comentario corregidos (V9-03) | Ya no afirma que el siguiente latido borra el rechazo. Dice que este régimen no distingue la regla de borrado. Se mantienen todas sus aserciones, que siguen valiendo. |
| `test_steady_heartbeats_after_one_refusal_never_flag` | Nuevo (V9-03, V8-01 en régimen) | Ver detalle 1. |
| `test_entry_erases_its_own_limit_by_size[equal\|one_byte_smaller\|flood_tamper]` | Nuevo (V9-04: A10, A11 y S-21) | Ver detalle 2. |
| `test_aggregated_tamper_erases_by_its_rows_not_its_json` | Nuevo (V9-04: A7) | Ver detalle 3. |
| `test_general_entry_erases_a_p0_refusal_only_if_it_still_fits[...]` (4 casos) | Nuevo (V9-01) | Ver detalle 4. |
| `test_entries_without_a_budget_erase_nothing` | Nuevo (V9-02) | Ver detalle 5. |
| Apertura 6 de `test_refusal_bigger_than_the_whole_limit_marks_while_the_budget_is_short` | Revisada, sin cambios | Ver detalle 6. |
| `test_a_general_entry_erases_upward[general_bigger]` y `test_a_p0_entry_never_erases_downward[protected_entry]` | Revisados, sin cambios | Ver detalle 7. |

### Detalles

1. **`test_steady_heartbeats_after_one_refusal_never_flag`.**
   - Primero sale `REFUSED` un latido con un presupuesto chico.
   - Después se reabre con 30 latidos de presupuesto, ventana de 3600 s y reserva P0, y llegan 400 latidos, uno por minuto.
   - Los 400 deben salir `ACCEPTED` y `used < general`. `degraded` debe quedar en `False` después de cada uno.
   - Debe haber al menos un paso con `used + latido > general`. En ese paso, sin la regla de borrado, el cálculo daría `True`.
   - Además, `refused == 1` y hubo compactaciones.
2. **`test_entry_erases_its_own_limit_by_size`.**
   - Dos latidos llenan el inbox y un tercero sale `REFUSED`.
   - Entra el evento del caso, porque la admisión compacta. `compactions` da `[2]` y `used_bytes` sale exacto. Después de entrar, el cálculo solo marcaría.
   - El latido del mismo tamaño borra y da `False`. Se comprueba la igualdad de tamaños.
   - El latido 1 B más chico (`uptime_s=360`) no borra y queda saturado.
   - Un `tamper.detected` externo `ACCEPTED` de `flood`, más grande que el latido, borra y da `False`.
3. **`test_aggregated_tamper_erases_by_its_rows_not_its_json`.**
   - Hay un latido guardado. Un `tamper.detected` externo de un dispositivo nuevo, con un JSON mayor o igual que el latido (se comprueba), no cabe uno a uno.
   - Sale `AGGREGATED` cobrando exactamente 64 B en `flood`.
   - Sigue saturado y el latido reintentado sale `REFUSED`. Si se borrara por el JSON, daría `False`.
4. **`test_general_entry_erases_a_p0_refusal_only_if_it_still_fits`.**
   - Dos latidos llenan el inbox y un `panic.pressed` sale `REFUSED`.
   - Entra un latido propio o un `tamper.detected` externo, más grande que el pánico. Solo entra porque la admisión compacta, y eso se comprueba.
   - Con una reserva P0 de 50 B, más chica que el pánico, el pánico no cabe después de la entrada. No se borra: queda saturado y el reintento del pánico sale `REFUSED`.
   - Con una reserva de 200 B, que deja lugar después de la entrada, se borra: queda en `False` y el reintento sale `ACCEPTED`.
   - Antes de correr el store se comprueban las desigualdades de cada caso.
5. **`test_entries_without_a_budget_erase_nothing`.**
   - Sale `REFUSED` un latido con un hueco de 300 B.
   - Se reabre con `RetentionPolicy()`: `degraded` es `False` (C5). Entra un latido de otro dispositivo del mismo tamaño o mayor, se compacta, y sigue en `False`.
   - Al volver al presupuesto chico, `used = fill + 4·64`, menor que el general, y el store sigue saturado. El reintento sale `REFUSED`.
6. **Apertura 6 de C7.**
   - El latido del mismo tamaño entra con un presupuesto que existe (`room_for_huge`) y en su propio límite, donde se borra sin condición.
   - El contrato solo excluye el borrado sin presupuesto (V9-02).
   - El verificador 9 también lo considera contrato: "el caso del presupuesto mayor es contrato".
7. **`general_bigger` y `protected_entry`.**
   - Los dos usan `roomy` con una reserva de 20 000 B, así que el P0 guardado cabe también después de la entrada, y borrarlo hacia arriba sigue valiendo con V9-01.
   - El verificador dice que `protected_entry` fallaría con la corrección que él proponía (diferencia de límites). Con la regla que adoptó el plan ("cabe también después de esta entrada") pasa.

## Ambigüedades

**Resueltas por el contrato nuevo:**
- **S-19:** los resúmenes y las anomalías no borran.
- **S-20:** un evento externo `ACCEPTED` borra solo si hay lugar de verdad, y hacia arriba solo si el P0 sigue cabiendo.
- **S-21:** el caso `flood_tamper` lo cubre.

**Siguen abiertas:**
- **S-05:** ventanas con agregados sin resumen intentado.
- **S-07.**
- **S-16:** sin presupuesto el rechazo se conserva. Ahora lo exige también el test de V9-02.
- **S-17.**

**Nuevas:**
- **S-22. Con qué presupuesto se evalúa el borrado hacia arriba.** "Cabe también después de esta entrada" se evalúa con el presupuesto vigente en ese momento. Un borrado hecho con un presupuesto grande sigue valiendo si después se reabre con uno más chico, como en la apertura 6 de C7. El contrato no lo dice explícitamente para el borrado hacia arriba. El verificador 9 propuso documentarlo en "Persistencia" y el plan no lo agregó.
- **S-23. El borrado en el propio límite es incondicional.** La entrada también ocupa lugar en su propio límite. El caso `equal` borra aunque después `used + latido > general`. Es lo que pide V8-01, y el contrato lo acepta como costo, porque el próximo rechazo lo vuelve a guardar. Pero no lo dice con la misma claridad que el caso del límite más alto.
- **S-24. Un P0 que entra y borra critical.** Un P0 `protected` que entra borra su propio `protected` sin condición, y el `critical` solo si cabe después. Ningún test combina un `protected` que entra con una reserva crítica más chica que el P0 critical guardado. No lo agregué porque no estaba en la tarea.

## Comandos y salida real

```text
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; cd /home/claude/truckbi-security
$ diff -q docs/revisiones/PR-0005/test_retention_saturation_spec.antes-v9-01.py.txt tests/spec/test_retention_saturation_spec.py
(sin diferencias antes de editar: IDENTICO)
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py
62 passed in 4.94s
$ uv run ruff check tests/spec/test_retention_saturation_spec.py
All checks passed!
$ uv run ruff format --check tests/spec/test_retention_saturation_spec.py
1 file already formatted
$ uv run mypy
Success: no issues found in 20 source files
$ uv run mypy --strict tests/spec/test_retention_saturation_spec.py
Success: no issues found in 1 source file
```

Antes de esa corrida, `ruff format` reformateó el archivo una vez, y `ruff check` dio un UP037 (comillas en la anotación `"Feed"`) que corregí.

Contra la copia de HEAD en el scratchpad:

```text
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py -rp
PASSED tests/spec/test_retention_saturation_spec.py::test_a_fresh_store_is_not_saturated_after_reopen
61 failed, 1 passed in 3.99s
```

## Lo que no quedó probado

- No corrí los tests nuevos contra la implementación de la ronda 9 (la que borra hacia arriba sin condición y borra sin presupuesto) ni contra los mutantes A7, A10 y A11: no tengo esas versiones.
- Por cómo están armados, deberían fallar con ellas:
  - `small_reserve` y `test_entries_without_a_budget_erase_nothing` con la ronda 9;
  - `test_aggregated_tamper_...` con A7;
  - `flood_tamper` con A10;
  - `one_byte_smaller` con A11;
  - `test_steady_heartbeats_...` con la regla de la ronda 8.
- Lo tiene que confirmar el verificador.

Solo modifiqué `tests/spec/test_retention_saturation_spec.py` y creé este informe. No toqué los informes anteriores ni las copias `.antes-*.py.txt`, y no hice commit.
