# Informe del especificador (ronda 7, V6-01)

Ajusté `tests/spec/test_retention_saturation_spec.py` al sub-punto "saturado" reescrito en SPRINT-02-PLAN §5.5. Ahora la marca se recalcula en cada `budget()` a partir del espacio: el store está saturado si el último `REFUSED` por espacio sigue sin caber (`used_bytes + tamaño > limit(clase)`), y ningún evento que entra la apaga por sí solo.

El archivo pasó de 19 a 33 casos.
- Contra el working tree actual pasan los 33.
- Contra una copia de HEAD (`git archive HEAD` en el scratchpad) fallan 32 y pasa 1. El que pasa es el de control, `test_a_fresh_store_is_not_saturated_after_reopen`, y es lo esperado.

Escribí los tests solo desde el texto del contrato y desde `verificador-6.md` (V6-01). No leí el código de producción. La versión anterior sigue sin tocar en `test_retention_saturation_spec.antes-v6-01.py.txt`; antes de empezar comprobé con `diff` que era idéntica al archivo. No usé `skip` ni `xfail`, y no debilité ninguna aserción que siga valiendo.

## Frases del contrato nuevo (C1 a C7, como en el docstring)

- **C1.** Está saturado si el último `REFUSED` por espacio cumple `used_bytes + tamaño > limit(clase)`, con el tamaño y la clase de ese rechazo.
- **C2.** Cada `REFUSED` por espacio guarda su tamaño y su clase, aunque no haya habido nada que compactar.
  - Para un evento, el tamaño es su JSON canónico.
  - Para un agregado cuyas filas no caben, el tamaño son esas filas y la clase es `flood`.
  - El rechazo nuevo reemplaza al anterior.
- **C3.** Se calcula en cada `budget()` a partir del espacio. Ningún evento lo apaga solo, tampoco alternar agregados que abren y funden rangos (V6-01). Se apaga cuando el espacio deja lugar: al subir el presupuesto, o al liberar con la compactación o la expiración.
- **C4.** Un rechazo de P0 se evalúa con el límite de su clase. Que entre un evento chico del espacio general no prueba que el P0 quepa.
- **C5.** Se guarda en la base y vale igual después de reabrir. Al reabrir con otro presupuesto se evalúa con el límite nuevo.
- **C6.** Solo cambia `degraded`.
- **C7.** Un `REFUSED` más grande que todo el espacio de su clase deja `degraded` en `True` hasta que otro `REFUSED` lo reemplace.

## Tests que cambié y por qué

| Test (ronda 6 → ronda 7) | Cambio | Por qué |
|---|---|---|
| `test_the_last_one_decides_inside_a_batch` → `test_no_order_inside_a_batch_clears_it[refused_then_accepted \| reverse]` | `[grande, chico]` pasa a esperar saturado en lugar de `False`. `[chico, grande]` sigue esperando saturado. Se agrega `used_bytes == size(chico)`. | C3: el chico que entra no deja lugar para el grande. Lo que la ronda 6 cubría como "el último decide" ahora lo cubre `test_the_newest_refusal_replaces_the_previous_one`, que es nuevo. |
| `test_accepted_into_the_general_space_clears_degraded[context\|telemetry\|flood]` → `test_accepted_into_the_general_space_does_not_clear_it[...]` | El `False` final pasa a `_assert_saturated`. Se mantienen el `used_bytes` exacto y la comprobación de clase. | C3: el `ACCEPTED` ocupa lugar y el rechazado sigue sin caber. |
| `test_aggregate_that_charges_new_rows_clears_degraded` → `test_aggregate_without_new_rows_does_not_clear_it` y el nuevo `test_aggregates_that_open_and_merge_ranges_do_not_clear_it` | La primera mitad, el agregado sin filas, queda igual. La mitad que esperaba `False` tras un `AGGREGATED` de +64 B se reemplaza por el ciclo de V6-01, que espera saturado en cada paso. | C3 y V6-01. Además cubre V6-02: un agregado que funde rangos (`overhead < 0`) estando saturado no apaga la marca. |
| `test_saturation_survives_reopen` | Tras el `ACCEPTED` chico de la tercera apertura, pasa a esperar saturado. En la cuarta apertura espera `used_bytes` exacto y saturado, en lugar de limpio. | C3 y C5. |
| `test_aggregate_whose_rows_do_not_fit_marks_degraded` | Sin cambio de aserciones. La última pasa por `_assert_saturated(..., open_aggregates=True)`, que comprueba lo mismo que antes. | Solo refactor. |
| `test_any_refused_by_space_marks_degraded[...]` | Agrega `compactions() == []`. | C2: "aunque no haya habido nada que compactar". Es más estricto que antes. |
| `test_accepted_p0_does_not_clear_degraded[...]` | Sin cambio de aserciones; solo el docstring. | Sigue valiendo: el P0 ocupa lugar y el latido rechazado sigue sin caber. |
| Resto: `endless_heartbeats`, `refused_after_the_journal_was_compacted`, `duplicate_and_process_inbox`, `a_fresh_store`, `saturation_does_not_change...` y `saturated_store_accepts...` | Sin cambio de aserciones. | Siguen valiendo con el contrato nuevo. |

## Tests nuevos

| Test | Frases | Qué comprueba |
|---|---|---|
| `test_refused_aggregate_is_measured_by_its_rows_in_flood` | C2 (tamaño de las filas, clase `flood`) y C3 (compactación) | El agregado de un dispositivo nuevo queda `REFUSED` porque su fila de 64 B no cabe: sobra un hueco de 63 B. Después de compactar el latido, `used_bytes` da exactamente 256. Ahí cabe la fila (256 + 64 ≤ general), pero no cabría el JSON del evento, y la marca se apaga. Si el store midiera el JSON, seguiría en `True`. |
| `test_the_newest_refusal_replaces_the_previous_one[small_last\|big_last]` | C2 "reemplaza al anterior" | Dos `REFUSED` seguidos, una cámara y una ignición. Después la compactación deja lugar para la ignición pero no para la cámara. `degraded` es `True` solo si la cámara fue el último rechazo. |
| `test_aggregates_that_open_and_merge_ranges_do_not_clear_it` | C3 y V6-01 | Satura un latido. Un emisor externo manda nueve `identity.failed` en orden 0, 2, 1, 4, 3, … En cada paso se comprueban `by_class["flood"]` y `used_bytes` exactos (+64 y −64 B), y la marca sigue saturada. Al final, otro latido sale `REFUSED`. |
| `test_compaction_that_makes_room_clears_it[room_left\|one_byte_short]` | C3 "al liberar con la compactación" | Exacto en el borde. Si después de compactar cabe justo (`used + tamaño == general`), `degraded` es `False` y el evento ahora entra `ACCEPTED`. Si falta 1 B, sigue saturado y el evento sigue `REFUSED`. |
| `test_bigger_budget_on_reopen_is_evaluated_with_the_new_limit[still_short\|room_left]` | C3 "al subir el presupuesto" y C5 "con el límite nuevo" | Reabre con un presupuesto al que le falta 1 B (sigue saturado) o que deja lugar justo (`False`). Después vuelve a reabrir con el presupuesto chico y el store vuelve a estar saturado: el rechazo guardado sigue valiendo. |
| `test_small_general_event_after_a_p0_refusal_does_not_clear_it[critical\|protected]` | C4, segunda frase | Un `incident.action` o un `config.applied` queda `REFUSED` con su límite de clase. Después entra una ignición del espacio general, y la marca sigue en `True`. |
| `test_p0_refusal_is_evaluated_with_its_class_limit[critical\|protected]` | C4, primera frase | Después de compactar, el P0 rechazado cabe en el límite de su clase, `general + 100` o `general + 50`, pero no en el general. Se comprueban los dos lados de la desigualdad. Evaluado con su clase, `degraded` es `False`. |
| `test_refusal_bigger_than_the_whole_class_stays_until_replaced` | C7 (y S-14) | Con el store vacío, un latido más grande que todo el espacio general deja la marca en `True`, aunque entre otra cosa y aunque se reabra con un presupuesto mayor que todavía no alcanza. Una puerta rechazada lo reemplaza, y con ese mismo presupuesto mayor queda lugar justo: `degraded` pasa a `False`. |

## Ambigüedades

**Ambigüedades de la ronda 6 que el contrato nuevo resuelve:**
- S-01, S-03 y S-04: ningún evento la apaga.
- S-02 y la mitad "quita" de S-06: los resúmenes y las anomalías que entran ya no importan; solo cuenta el espacio.
- S-08: al reabrir se evalúa con el límite nuevo.
- S-09: "aunque no haya habido nada que compactar".

**Siguen abiertas:**
- S-05: una ventana con agregados sin resumen intentado no degrada. Los tests lo permiten con `open_aggregates=True`.
- S-06, mitad "marca": una anomalía que desborda no es `REFUSED`, así que entiendo que no marca. No hay test.
- S-07: "`REFUSED` por espacio" sin otras causas nombradas.

**Nuevas:**
- **S-10. "La expiración".** C3 dice que la marca se apaga "al liberar con la compactación o la expiración", pero el contrato no define qué expira ni qué bytes libera. No hay test.
- **S-11. Tamaño de un agregado que necesita más de una fila.** "El tamaño son esas filas": entiendo la suma de las filas que no cupieron. Por ejemplo, un dispositivo nuevo con un segundo rango serían 128 B. Solo probé el caso de 64 B.
- **S-12. Reabrir sin presupuesto (`total_bytes=None`).** Con `limit(clase) = None`, C5 no dice cómo se evalúa. Lo esperable es que no haya saturación, pero no hay test.
- **S-13. Rechazos dentro de un lote que falla.** Si un `receive_many` se deshace por un fallo, el contrato no dice si el tamaño y la clase guardados vuelven al rechazo anterior. Entiendo que van con la transacción, como el recibo, pero no hay test.
- **S-14. C7 frente a C3 y C5.** C7 dice que la marca queda en `True` "hasta que otro `REFUSED` lo reemplace". C3 y C5 dicen que se apaga al subir el presupuesto y que al reabrir se evalúa con el límite nuevo.
  - Leo C7 como el costo dentro del mismo presupuesto, y C3/C5 como las reglas generales.
  - Por eso `test_bigger_budget_on_reopen_is_evaluated_with_the_new_limit[room_left]` espera `False` con un latido que era más grande que todo el espacio general de la política chica.
  - Si ian lee C7 al pie de la letra, hay que cambiar ese caso.
  - El test de C7 solo exige `True` con presupuestos donde el rechazo sigue sin caber, así que vale con cualquiera de las dos lecturas.

## Comandos y salida real

```text
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; cd /home/claude/truckbi-security
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py
.................................                                        [100%]
33 passed in 2.44s
$ uv run ruff check tests/spec/test_retention_saturation_spec.py
All checks passed!
$ uv run ruff format --check tests/spec/test_retention_saturation_spec.py
1 file already formatted
$ uv run mypy
Success: no issues found in 20 source files
$ uv run mypy --strict tests/spec/test_retention_saturation_spec.py
Success: no issues found in 1 source file
```

Contra la copia de HEAD en el scratchpad:

```text
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py
32 failed, 1 passed in 2.20s      # pasa solo test_a_fresh_store_is_not_saturated_after_reopen
```

Problemas que encontré y corregí antes de la corrida final:
- **Un test mío estaba mal.** La primera versión de `test_compaction_that_makes_room_clears_it` usaba dos latidos con un espacio general que no alcanzaba para los dos. El segundo latido salía `REFUSED` y `compact_heartbeats()` devolvía 1 en lugar de 2. Lo rehice con un latido y con los dos lados del borde.
- **Lint.** `ruff` marcó un RUF003 por un signo menos Unicode en un comentario, y `ruff format` reformateó el archivo dos veces. Las dos cosas están corregidas.

**Límites de lo comprobado.**
- No tengo la implementación de la ronda 6 separada de la actual, así que no pude demostrar que los tests nuevos fallan con la regla vieja ("un `AGGREGATED` con `overhead > 0` la quita"). Por construcción, el test de V6-01 y los tres casos `does_not_clear` fallarían con esa regla.
- No hice mutation testing; le toca al verificador.

Solo modifiqué `tests/spec/test_retention_saturation_spec.py` y creé este informe. No toqué `especificador-ronda-6.md` ni la copia `.antes-v6-01.py.txt`, y no hice commit.
