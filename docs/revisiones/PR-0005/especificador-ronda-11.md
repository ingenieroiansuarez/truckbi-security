# Informe del especificador (ronda 11, V9-01 por reserva)

Ajusté `tests/spec/test_retention_saturation_spec.py` a la regla nueva del bloque "Cuándo se borra" de SPRINT-02-PLAN §5.5: en un límite más alto, un rechazo guardado se borra solo si `limit(propio) + tamaño ≤ limit(alto)`.

**Resultado:**
- El archivo pasó de 62 a 70 casos. Contra el working tree actual, que es el commit `ffcf53d` más los cambios sin commit, pasan los 70.
- Contra una copia de `origin/main` (`02407a0`, sacada con `git archive origin/main` al scratchpad) fallan 69. Pasa solo el de control, `test_a_fresh_store_is_not_saturated_after_reopen`.

Escribí los tests solo desde el texto del contrato y de `verificador-10.md`, sin leer el código de producción.

Antes de editar comprobé con `diff -q` que `test_retention_saturation_spec.antes-v10.py.txt` era idéntica al archivo. No la toqué. Al terminar, en el `diff` contra esa copia las líneas quitadas son docstrings y comentarios, más una línea de código: la política `roomy` de `protected_entry`, que es el ajuste que pedía la tarea. No se quitó ni se debilitó ninguna aserción. No usé `skip` ni `xfail`.

## Tabla de cambios

| Test | Tipo | Qué y por qué |
|---|---|---|
| Docstring del módulo, C2b | Cambiado | Dice la regla de la reserva, y que lo que entra al límite de abajo nunca ocupa esa reserva. Dice también que en el propio límite el borrado es incondicional (S-23, con el residual V10-01) y que hacia arriba se evalúa con el presupuesto vigente (S-22). |
| `test_a_p0_entry_never_erases_downward[protected_entry]` | Ajustado (el único que fallaba) | Ver detalle 1. |
| `test_a_p0_entry_never_erases_downward[critical_entry]` | Revisado, sin cambios | En su propio límite borra sin condición. Hacia abajo nunca borra. La reserva crítica nueva de `roomy` no le cambia nada. |
| `test_a_general_entry_erases_upward[general_bigger\|general_smaller]` | Revisado, sin cambios | `roomy` = `_policy(fill + 2000)`, con reserva P0 de 20 000 B y crítica de 0. Ver detalle 2. |
| `test_general_entry_erases_a_p0_refusal_only_if_it_still_fits[...]` (4 casos) | Solo el docstring y un comentario | Ver detalle 3. |
| `test_external_tampers_fill_the_room_of_a_p0_refusal_that_still_fitted[no_reserve\|reserve_100]` | Nuevo (V9-01, escenario del verificador 10) | Ver detalle 4. |
| `test_upward_erase_needs_the_reserve_between_the_limits[...]` (6 casos) | Nuevo (borde de la regla y S-24) | Ver detalle 5. |

### Detalles

1. **`protected_entry`.**
   - La política `roomy` tenía reserva crítica 0. Con la regla nueva, el `maintenance.window_opened` (protected) que entra ya no borra el `panic.pressed` (critical) guardado.
   - Ahora `roomy` lleva `critical=1000`, y se agregó la aserción `limit(critical) − limit(protected) ≥ pánico`.
   - Se mantiene la aserción original: con el presupuesto de prueba `p0_probe`, `degraded is False`.
   - El caso con reserva crítica 0 o 1 B corta lo cubre el test nuevo de borde.
2. **`general_entry_erases_upward`.**
   - Entre general y protected la diferencia es de 20 000 B, que alcanza para el `config.applied` (463 B). El latido que entra lo borra, y la ignición no, por tamaño.
   - El `incident.action` no se borra por tamaño (563 > 497).
   - Los dos resultados no cambian.
3. **Los 4 casos de V9-01 de la ronda 10.**
   - Las dos reservas (50 y 200 B) son más chicas que el pánico (390 B), así que con la regla nueva ninguna borra.
   - Con 50 B el pánico no cabe después de la entrada: el cálculo marca y el reintento sale `REFUSED`.
   - Con 200 B cabe: el cálculo no marca y el reintento sale `ACCEPTED`.
   - Las aserciones siguen valiendo y no las toqué. El parámetro `erased` ahora se lee "cabe después"; lo dice el docstring.
   - Este test ya no distingue un borrado de un no-borrado. Eso lo hacen los dos tests nuevos.
4. **`test_external_tampers_fill_the_room_of_a_p0_refusal_that_still_fitted`.**
   - Cuatro latidos llenan el inbox y un `panic.pressed` sale `REFUSED`.
   - Un emisor externo manda tres `tamper.detected` con `device_id` y `sensor_id` de 63 caracteres. Los sensores son distintos.
   - El primero entra porque la admisión compacta. `compactions` da `[4]` y `used` sale exacto. Después de esa entrada el pánico todavía cabía (se comprueba), y `degraded` es `False` por el cálculo.
   - Los otros dos llenan el general hasta que el pánico ya no cabe, con `used < general`.
   - Con reserva 0 y con reserva 100, menores que el pánico, el store queda saturado y el reintento del pánico sale `REFUSED`.
   - Con la regla de la ronda 10, que borraba si cabía después de la entrada, el primer tamper lo habría borrado y `degraded` quedaría en `False`.
5. **`test_upward_erase_needs_the_reserve_between_the_limits`.**
   - Tres pares de límites:
     - general → critical: pánico guardado, entra un latido;
     - general → protected: `config.applied` guardado, entra un latido;
     - protected → critical: pánico guardado, entra un `maintenance.window_opened` (S-24).
   - Para cada par hay dos casos: la reserva entre los límites es exactamente igual al rechazo (borra) o tiene 1 B menos (no borra).
   - El rechazo se guarda con un presupuesto chico. El evento entra con un presupuesto amplio que fija esa reserva, y se comprueba `limit(alto) − limit(propio) == reserva`.
   - Después se reabre con un presupuesto de prueba sin reservas (`used + 10`), donde el guardado no cabría:
     - si quedó guardado, `degraded is True`;
     - si se borró, `False`, porque lo borrado no vuelve (S-22).

## Ambigüedades

**Resueltas:**
- **S-22:** ya está escrita en el plan.
- **S-24:** ya tiene test, con los casos protected → critical.

**Siguen abiertas:**
- **S-05**, **S-07**, **S-16** y **S-17**.
- **S-23 con V10-01.** El plan dice que el borrado en el propio límite no depende de cuánto lugar deja la entrada, y que con eventos que no son latidos, por ejemplo un `tamper.detected` de 499 B que borra el rechazo de un latido de 495 B, `degraded` queda en `False` hasta el próximo rechazo. Queda para que ian lo acepte o lo rechace. No escribí un test que fije ese residual en ningún sentido: si ian lo rechaza, el contrato va a cambiar. El caso `flood_tamper` de `test_entry_erases_its_own_limit_by_size` (ronda 10) ya exige que un `tamper.detected` más grande borre el rechazo de un latido en su propio límite.

**Nuevas:**
- **S-25. P0 con una reserva mayor o igual que su tamaño.** Con una reserva P0 de ese tamaño, un P0 nunca sale `REFUSED` mientras `used ≤ general`, porque siempre cabe en la reserva. El borrado hacia arriba con reserva suficiente solo se puede observar si el rechazo se guardó con otro presupuesto, que es como lo hace el test de borde.
  - Entiendo que el contrato evalúa `limit(propio)` y `limit(alto)` con el presupuesto de la entrada, no con el del rechazo, como dice S-22.
  - Si ian quiso decir el presupuesto del rechazo, el test de borde cambia.
- **S-26. Cómo saltar de general a critical.** El contrato no dice si un evento del general que entra puede borrar critical cuando la reserva general → critical alcanza pero la general → protected no, o si el borrado va escalón por escalón.
  - Lo leo como una comparación directa entre los dos límites (`limit(propio) + tamaño ≤ limit(alto)`), sin pasar por protected.
  - En el caso general → critical del test de borde, la reserva crítica es 0 y protected es igual a critical, así que no se distinguen las dos lecturas.
  - No hay test que las separe.

## Comandos y salida real

```text
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; cd /home/claude/truckbi-security
$ diff -q docs/revisiones/PR-0005/test_retention_saturation_spec.antes-v10.py.txt tests/spec/test_retention_saturation_spec.py
(sin diferencias antes de editar: IDENTICO)
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py   # antes de editar
FAILED tests/spec/test_retention_saturation_spec.py::test_a_p0_entry_never_erases_downward[protected_entry]
1 failed, 61 passed in 7.27s
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py   # después
70 passed in 7.95s
$ uv run ruff check tests/spec/test_retention_saturation_spec.py
All checks passed!
$ uv run ruff format --check tests/spec/test_retention_saturation_spec.py
1 file already formatted
$ uv run mypy
Success: no issues found in 20 source files
$ uv run mypy --strict tests/spec/test_retention_saturation_spec.py
Success: no issues found in 1 source file
```

Antes de esa corrida, `ruff format` reformateó el archivo una vez, y `ruff check` dio un E501 en el docstring que corregí.

Contra `origin/main` (`02407a0`) en el scratchpad:

```text
$ git archive origin/main | tar -x -C <scratchpad>/head11
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py -rp
PASSED tests/spec/test_retention_saturation_spec.py::test_a_fresh_store_is_not_saturated_after_reopen
69 failed, 1 passed in 6.81s
```

## Lo que no quedó probado

- No corrí los tests nuevos contra la implementación de la ronda 10, la que borraba si cabía después de la entrada.
- Por cómo están armados, con esa regla deberían fallar:
  - los dos casos de `test_external_tampers_fill_the_room...`, porque el primer tamper borraría;
  - los tres casos `one_byte_short` del test de borde, porque con el presupuesto amplio el guardado cabe después de la entrada y se borraría.
- Lo tiene que confirmar el verificador, con la ronda 10 o con un mutante.
- No hice mutation testing.

Solo modifiqué `tests/spec/test_retention_saturation_spec.py` y creé este informe. No toqué los informes anteriores ni las copias `.antes-*.py.txt`, y no hice commit.
