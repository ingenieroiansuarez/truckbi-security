# Informe del especificador (ronda 6, V3-01)

Escribí `tests/spec/test_retention_saturation_spec.py`: 14 funciones de test, que dan 19 casos con los parámetros. Los escribí desde el sub-punto "saturado" de SPRINT-02-PLAN §5.5 (`budget().degraded`) y desde V3-01 de `verificador-3.md`. No leí el código de producción. Para las llamadas usé solo lo que ya usan los tests de `tests/spec` y las firmas públicas de `RetentionPolicy` y `retention_class_of`. Además medí en un test temporal, que después borré, el tamaño de cada tipo de evento que genera `spec.journal_event`.

**Resultado.**
- Contra el working tree actual pasan los 19. El autor ya tenía cambios sin commit en `sqlite_store.py` y `_retention.py`; no los leí.
- Contra una copia de HEAD sin esos cambios (`git archive HEAD` en el scratchpad) fallan 18 y pasa 1. El que pasa es `test_a_fresh_store_is_not_saturated_after_reopen`, y es lo esperado, porque comprueba que no se marca nada cuando no hubo ningún `REFUSED`.
- Los 18 fallan en HEAD en la primera aserción `degraded is True` con `used_bytes < limit(CONTEXT)`, que es el defecto de V3-01.

Ningún test usa `skip` ni `xfail`.

## Frases del contrato y test que cubre cada una

Numeré las frases del contrato como C1 a C6, igual que en el docstring del archivo:

- **C1.** `True` mientras el store esté saturado: el último evento que pidió espacio y no cupo quedó `REFUSED`, aun después de compactar, y desde entonces no entró nada al espacio general.
- **C2.** Lo marca cualquier `REFUSED` por espacio, de cualquier clase, también el de un agregado cuyas filas no caben.
- **C3.** Lo quita solo un `ACCEPTED` de `flood`, `context` o `telemetry`, o un `AGGREGATED` con `overhead > 0`.
- **C4.** Un `ACCEPTED` de P0 no lo quita.
- **C5.** Se guarda en la base y sigue igual después de reabrir.
- **C6.** Solo cambia `degraded`: no cambia qué se guarda ni qué se rechaza.

Cada vez que un test espera `degraded is True`, comprueba también que `used_bytes < limit(CONTEXT)` y que ninguna ventana de inundación tiene agregados con un resumen pendiente (`_assert_saturated`). Así el `True` solo lo puede explicar la saturación, y no la regla vieja ni la del resumen que no cupo. La excepción es el test del agregado que no cabe: ahí la ventana tiene un agregado por diseño (S-05).

| Test | Frases | Qué comprueba |
|---|---|---|
| `test_endless_heartbeats_end_refused_and_degraded_below_the_limit` | C1, C2, C5 (escenario V3-01) | Un latido por hora con un espacio general de 40 latidos, hasta el primer `REFUSED`. Mientras los latidos entran, `degraded` sigue la regla vieja. En el `REFUSED`: `refused == 1`, hubo compactación, `used < general` y el hueco es menor que el latido; aun así `degraded is True`. Cinco latidos más siguen `REFUSED` y saturados (`refused == 6`). Al reabrir, `used_bytes` no cambia, sigue saturado y otro latido sale `REFUSED`. |
| `test_any_refused_by_space_marks_degraded` (4 casos: `context`, `telemetry`, `protected`, `critical`) | C2 "de cualquier clase" | Una puerta aceptada y un hueco de 10 B. Después llega un evento de la clase que no cabe en el límite de su clase: `camera.person_detected`, un latido sin latidos que compactar, `config.applied` con reservas de 100 y 50 B, o `incident.action`. Queda `REFUSED`, `used_bytes == size(fill)` y el store saturado. |
| `test_refused_after_the_journal_was_compacted_marks_degraded` | C1 "aun después de compactar" | Un latido y una puerta en el journal. Una cámara no cabe: se compacta un latido (`compactions` da `[1]`), `used = puerta + 4·64` y sigue sin caber. Queda `REFUSED` y saturado. |
| `test_aggregate_whose_rows_do_not_fit_marks_degraded` | C2 "también el de un agregado cuyas filas no caben" | Hueco de 63 B. El agregado del dispositivo conocido va `AGGREGATED` sin filas y deja `degraded` en `False`. El de un dispositivo nuevo necesita 64 B y queda `REFUSED`: `degraded is True` con `used < general`. |
| `test_the_last_one_decides_inside_a_batch` | C1 "el último ... y desde entonces" | Con `receive_many`, `[grande, chico]` da `[REFUSED, ACCEPTED]` y no queda degradado. `[chico, grande]` da `[ACCEPTED, REFUSED]` y queda saturado. |
| `test_accepted_into_the_general_space_clears_degraded` (3 casos: `context`, `telemetry`, `flood`) | C3, primera mitad | Primero un `REFUSED` satura. Después un `ignition.changed`, un latido o un `identity.failed` bajo N quedan `ACCEPTED`: `used = fill + size(limpiador) < general` y `degraded is False`. |
| `test_aggregate_that_charges_new_rows_clears_degraded` | C3, segunda mitad (y S-01) | Después de saturar, un `AGGREGATED` sin filas nuevas (el bucket `flood` no cambia) deja `degraded` en `True`. Un `AGGREGATED` de un dispositivo nuevo (`flood` sube 64 B) lo pasa a `False`, con `used = fill + 64 < general`. |
| `test_accepted_p0_does_not_clear_degraded` (2 casos: `critical`, `protected`) | C4 (y S-03) | Después de saturar, `panic.pressed` o `config.applied` quedan `ACCEPTED`. `used = fill + size(p0) < general`, y el store sigue saturado. |
| `test_duplicate_and_process_inbox_do_not_clear_degraded` | C3 "solo" (S-04) | Después de saturar, una re-entrega `DUPLICATE` y un `process_inbox()` dejan el store saturado. |
| `test_saturation_survives_reopen` | C5 | Satura y cierra. Al reabrir, `BudgetState` (salvo `degraded`) es idéntico y sigue saturado. Lo mismo después de otro reinicio. Un `ACCEPTED` lo limpia, y al reabrir sigue limpio. |
| `test_a_fresh_store_is_not_saturated_after_reopen` | C5 (control) | Sin ningún `REFUSED`, al reabrir no se marca nada. |
| `test_saturation_does_not_change_what_is_stored_or_refused` | C6 | Saturado: otro `REFUSED` solo sube `refused` (`policy`, `used_bytes`, `by_class` y `aggregated` quedan iguales). Un P0 que cabe entra. No se compacta el latido del inbox. `replay()` da exactamente el latido y el pánico, `used_bytes` da exactamente su suma y `refused == 2`. |
| `test_saturated_store_accepts_what_fits_like_any_other` | C6 | Dos stores con lo mismo guardado, uno saturado y otro no, reciben la misma secuencia (cámara que no cabe, ignición que cabe, latido que ya no cabe). Terminan con estados `[REFUSED, ACCEPTED, REFUSED]` idénticos, igual `used_bytes`, igual `by_class` e igual `replay()`, y los dos saturados. |

## Ambigüedades del contrato (no resueltas; las decide ian)

Están marcadas como `AMBIGÜEDAD S-NN` en el archivo cuando un test depende de ellas.

- **S-01. `AGGREGATED` sin filas nuevas después de un `REFUSED`.** Las dos frases del contrato se pueden leer distinto.
  - La frase principal define "saturado" por "el último evento que pidió espacio y no cupo quedó `REFUSED`". Un evento `flood` que no cabe uno a uno también pidió espacio y no cupo, pero va `AGGREGATED`. Leído así, ese evento pasaría a ser "el último" y quitaría la saturación.
  - El sub-punto dice "lo quita **solo** ... un `AGGREGATED` que cobró filas nuevas".
  - Seguí el sub-punto, que es la regla más específica y coincide con "desde entonces no entró ningún evento al espacio general". `test_aggregate_that_charges_new_rows_clears_degraded` exige que siga en `True`. Si ian decide lo contrario, hay que cambiar esa aserción.
- **S-02. Resumen de inundación que entra al espacio general.** Pasa en `process_inbox` y al cerrar ventanas en `open()`. El resumen entra con el límite general y se cobra en `flood`, pero no tiene recibo `ACCEPTED` de una fuente. El contrato no dice si quita la saturación. No hay test.
- **S-03. P0 `ACCEPTED` que también habría cabido en el general.** El contrato justifica C4 con que el P0 "entra con un límite más alto y no prueba que el espacio general tenga lugar". En `test_accepted_p0_does_not_clear_degraded`, el P0 sí cabe en el general, así que el motivo no aplica, pero la regla literal sí. Probé la regla literal.
- **S-04. Eventos que no son recibos que entran.** Una re-entrega `DUPLICATE`, `CONFLICT`, `process_inbox()` (que pasa bytes del inbox al journal sin cambiar `used_bytes`) y `compact_heartbeats()` manual no están en la lista de C3. Por el "solo", entendí que no lo quitan. El test cubre `DUPLICATE` y `process_inbox`; `CONFLICT` y la compactación manual no tienen test.
- **S-05. Saturación y ventana con agregados sin resumen.** En el test del agregado que no cabe queda una ventana abierta con un agregado. Según ADV-0005-03 eso no degrada mientras no se intente el resumen. El test asume esa regla al exigir `degraded is True` solo por la saturación.
- **S-06. Anomalías.** Una anomalía guardada (bucket `anomalies`) entra al espacio general, pero no es un `ACCEPTED` de `flood`, `context` ni `telemetry`, así que no está claro si quita la saturación. Una anomalía que no cabe se cuenta en `anomaly_overflow()`, no es `REFUSED` y no está claro si la marca. No hay tests.
- **S-07. "REFUSED por espacio".** El contrato sugiere que podría haber `REFUSED` por otras causas, pero §5.4 y §5.5 no nombran ninguna. Todos los `REFUSED` de estos tests son por espacio.
- **S-08. Cambio de política al reabrir.** Si se reabre con un presupuesto mayor, C5 dice que la saturación "sigue igual", aunque ahora el hueco cabría. El contrato no dice si `open()` la reevalúa. No hay test.
- **S-09. `REFUSED` sin compactación posible.** "Aun después de compactar" se puede leer como requisito. Cuando no hay latidos en el journal no se compacta nada. Lo traté como cubierto por C2 ("cualquier `REFUSED` por espacio"), que no exige que haya habido compactación.

## Comandos y salida real

```text
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; cd /home/claude/truckbi-security
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py
...................                                                      [100%]
19 passed in 1.79s

$ uv run ruff check tests/spec/test_retention_saturation_spec.py
All checks passed!
$ uv run ruff format --check tests/spec/test_retention_saturation_spec.py
1 file already formatted
$ uv run mypy                     # configuración del repo (solo paquetes)
Success: no issues found in 20 source files
$ uv run mypy --strict tests/spec/test_retention_saturation_spec.py
Success: no issues found in 1 source file
```

La primera pasada de ruff dio un E501 y pedía reformatear dos firmas; lo corregí con `ruff format`. `mypy --strict` sobre el archivo dio un `no-any-return` en `Feed.make`; lo corregí con una anotación. Las dos cosas están ya resueltas en la salida de arriba.

Contra HEAD, en una copia en el scratchpad (`git archive HEAD | tar -x`, sin tocar el working tree del autor):

```text
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py
FAILED ...::test_endless_heartbeats_end_refused_and_degraded_below_the_limit
FAILED ...::test_any_refused_by_space_marks_degraded[context]
FAILED ...::test_any_refused_by_space_marks_degraded[telemetry]
FAILED ...::test_any_refused_by_space_marks_degraded[protected]
FAILED ...::test_any_refused_by_space_marks_degraded[critical]
FAILED ...::test_refused_after_the_journal_was_compacted_marks_degraded
FAILED ...::test_aggregate_whose_rows_do_not_fit_marks_degraded
FAILED ...::test_the_last_one_decides_inside_a_batch
FAILED ...::test_accepted_into_the_general_space_clears_degraded[context]
FAILED ...::test_accepted_into_the_general_space_clears_degraded[telemetry]
FAILED ...::test_accepted_into_the_general_space_clears_degraded[flood]
FAILED ...::test_aggregate_that_charges_new_rows_clears_degraded
FAILED ...::test_accepted_p0_does_not_clear_degraded[critical]
FAILED ...::test_accepted_p0_does_not_clear_degraded[protected]
FAILED ...::test_duplicate_and_process_inbox_do_not_clear_degraded
FAILED ...::test_saturation_survives_reopen
FAILED ...::test_saturation_does_not_change_what_is_stored_or_refused
FAILED ...::test_saturated_store_accepts_what_fits_like_any_other
18 failed, 1 passed in 1.92s
```

Todos fallan con `AssertionError: assert False is True` en `_assert_saturated` (línea 149) o en la aserción directa del test del agregado.

**Límite de lo comprobado.** En HEAD, los tests de C3 y C4 caen ya en el paso de saturar, así que esa corrida no prueba su parte de "quitar" o "no quitar". Contra el working tree sí se ejercitan, pero no hice mutantes. Una implementación que quitara la marca con cualquier `ACCEPTED`, con cualquier `AGGREGATED`, con un `DUPLICATE` o con `process_inbox`, o que no la quitara nunca, haría fallar al menos un test. No lo verifiqué con mutación; eso le toca al verificador.

No edité nada fuera de `tests/spec/test_retention_saturation_spec.py` y este informe. No hice commit ni push.
