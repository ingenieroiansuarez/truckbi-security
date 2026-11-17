# Informe del especificador (ronda 8, V7-01)

Ajusté `tests/spec/test_retention_saturation_spec.py` al sub-punto "saturado" reescrito en SPRINT-02-PLAN §5.5. El contrato ahora dice:
- Se guarda un rechazo por límite: espacio general, `protected` y `critical`.
- Para cada límite queda el rechazo más grande que todavía no cabe.
- Un `REFUSED` nuevo solo lo reemplaza si es más grande o si el guardado ya cabe.
- Un rechazo guardado que ya cabía vuelve a marcar si el espacio se llena.
- Sin presupuesto nunca hay saturación.
- La frase del costo (C7) queda aclarada: la marca dura mientras el presupuesto no alcance.

**Resultado:**
- El archivo pasó de 33 a 41 casos. Contra el working tree actual pasan los 41.
- Contra una copia de HEAD (`git archive HEAD` en el scratchpad) fallan 40. Pasa solo el de control, `test_a_fresh_store_is_not_saturated_after_reopen`, como se espera.

Escribí los cambios solo desde el texto del contrato y desde `verificador-7.md` (V7-01 y V7-03), sin leer el código de producción. La copia de la ronda 7, `test_retention_saturation_spec.antes-v7-01.py.txt`, sigue sin tocar; antes de empezar comprobé con `diff` que era idéntica al archivo. No usé `skip` ni `xfail`.

## Docstring del módulo (V7-03)

- **C2** se reescribió: un rechazo por límite, el más grande que todavía no cabe, filas de 64 B en el límite general, y la regla de reemplazo.
- **C3** ya no menciona la "expiración" (S-10 / V7-03).
- **C3b** es nueva: el rechazo guardado vuelve a marcar si el espacio se llena.
- **C5** suma "sin presupuesto nunca está saturado".
- **C7** queda alineada con el plan: "mientras el presupuesto no alcance para ese evento".

## Tabla de cambios

| Test | Tipo | Qué cambia y por qué |
|---|---|---|
| `test_the_newest_refusal_replaces_the_previous_one[small_last\|big_last]` → `test_the_biggest_refusal_that_does_not_fit_is_kept[...]` | Cambiado | **`small_last`** pasa de esperar `False` a saturado tras compactar, porque un rechazo chico no reemplaza al grande que todavía no cabe (V7-01). **`big_last`** ya esperaba `True`. Se agrega en los dos casos que la cámara vuelve a salir `REFUSED`. No se quitó ninguna aserción. |
| `test_refusal_bigger_than_the_whole_class_stays_until_replaced` → `test_refusal_bigger_than_the_whole_limit_marks_while_the_budget_is_short` | Cambiado | La apertura 4 (presupuesto con lugar para la puerta) pasa de `False` a saturado: la puerta, más chica, no reemplaza al latido. Se agrega la apertura 5: un presupuesto que alcanza justo para el latido da `False`. Así se cubre C7 en su redacción nueva. |
| Docstring del módulo | Cambiado | Lo detallado arriba (V7-03). |
| `Feed.at_sequence` | Helper nuevo | Crea un evento nuevo con la secuencia que se pide, para el ciclo de V7-01. |
| `test_own_small_refusal_does_not_cover_the_heartbeat_refusal` | Nuevo (V7-01) | Ver el detalle debajo de la tabla. |
| `test_a_p0_refusal_does_not_overwrite_the_general_one[p0_first\|general_first]` | Nuevo (C2, un rechazo por límite) | Se rechazan un latido y un `incident.action`, en los dos órdenes. Al reabrir con tres presupuestos: si solo cabe el P0, sigue saturado; si solo cabe el latido, sigue saturado; si caben los dos, `False`. |
| `test_protected_and_critical_refusals_are_kept_apart[critical_first\|protected_first]` | Nuevo (C2) | Lo mismo entre `config.applied` (`protected`) e `incident.action` (`critical`). Cada política se comprueba antes con `fits()`. |
| `test_a_bigger_refusal_replaces_a_kept_one_that_already_fits` | Nuevo (C2 "si el guardado ya cabe", S-15) | Se guarda una ignición rechazada. Con más presupuesto cabe justo, y da `False`. Con ese presupuesto se rechaza una cámara, que la reemplaza: queda saturado, también al reabrir. |
| `test_a_kept_refusal_marks_again_when_the_space_fills` | Nuevo (C3b) | La compactación deja lugar para la cámara guardada, y da `False`. Después entra una ignición `ACCEPTED`, sin ningún `REFUSED` nuevo (`refused` igual), con `used_bytes` exacto: vuelve a estar saturado, también al reabrir. |
| `test_without_a_budget_it_is_never_saturated` | Nuevo (C5) | Saturado, al reabrir con `RetentionPolicy()` da `degraded is False`. Al volver al presupuesto chico, saturado de nuevo (S-16). |
| Los otros 30 casos | Sin cambios | Siguen valiendo con el contrato nuevo. Revisé cada uno. Por ejemplo, en `test_saturated_store_accepts_what_fits_like_any_other` la cámara ya no reemplaza al latido en el store saturado, pero el resultado esperado (los dos saturados e idénticos) no cambia. |

**Detalle de `test_own_small_refusal_does_not_cover_the_heartbeat_refusal` (V7-01).**
- Preparación: se satura con un latido. El emisor `sim-device-09` paga la fila de dispositivo nuevo (+64 B) y deja un hueco de 100 B.
- Cinco ciclos. En cada uno el emisor:
  1. abre un rango (+64 B, el hueco baja a 36 B);
  2. provoca un `REFUSED` propio de 64 B;
  3. funde dos rangos (−64 B, el hueco vuelve a 100 B).
- En cada paso se comprueban `used_bytes` exacto y saturado, y un latido sigue `REFUSED`.
- Al final, `refused` sube exactamente 10: los 5 propios y los 5 latidos.

## Ambigüedades

**Cerradas por el contrato nuevo o por la verificación 7:**
- S-10: se quitó "la expiración".
- S-11: según el verificador 7, el tamaño de un agregado rechazado siempre es 64 B.
- S-12: sin presupuesto nunca hay saturación.
- S-14: C7 vale mientras el presupuesto no alcance.

**Siguen abiertas:**
- S-05: ventanas con agregados sin resumen intentado. Los tests de V6-01 y V7-01 usan `open_aggregates=True`, así que su `True` lo explica solo la saturación.
- S-07.

**Nuevas:**
- **S-15. "O si el guardado ya cabe" parece redundante.**
  - Un `REFUSED` nuevo del mismo límite cumple `used + nuevo > limit`. Si el guardado cabe, `used + guardado ≤ limit` con el mismo `used`, así que el nuevo ya es más grande.
  - Por eso la cláusula no cambia nada observable desde la API, salvo con tamaños iguales, que tampoco se distinguen.
  - El test `test_a_bigger_refusal_replaces_a_kept_one_that_already_fits` cubre el escenario que describe la frase, pero no puede distinguir las dos cláusulas. Si ian quiso decir otra cosa (por ejemplo, comparar contra el `used` del momento en que se guardó), hay que precisarlo.
- **S-16. Lo guardado mientras no hay presupuesto.** El contrato dice que sin presupuesto nunca está saturado, pero no dice si el rechazo guardado se conserva o se borra al abrir así. El test exige que se conserve: al volver al presupuesto chico, vuelve a marcar. Es la lectura de "se guarda en la base" y coincide con lo que describe el verificador 7 en S-12. Si ian decide que se borre, cambia la última apertura de `test_without_a_budget_it_is_never_saturated`.
- **S-17. "Más grande" con tamaños iguales.** Un `REFUSED` de igual tamaño no reemplaza (la regla es estricta), pero eso no se observa. No hay test.
- **S-18. Rechazo de un agregado cuando el general ya tiene uno guardado.** Las filas (64 B) solo reemplazan a un rechazo del general si son más grandes o si el guardado ya cabe. Lo cubre el test de V7-01: el latido guardado no se pierde. El contrato no trata aparte la opción que proponía el verificador 7, que un `flood` nunca reemplace a otra clase. Con la regla del más grande no hace falta.

## Comandos y salida real

```text
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; cd /home/claude/truckbi-security
$ diff docs/revisiones/PR-0005/test_retention_saturation_spec.antes-v7-01.py.txt tests/spec/test_retention_saturation_spec.py
(sin diferencias antes de editar: IDENTICO)
$ uv run pytest -q -p no:randomly tests/spec/test_retention_saturation_spec.py
.........................................                                [100%]
41 passed in 2.26s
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
40 failed, 1 passed in 2.55s      # pasa solo test_a_fresh_store_is_not_saturated_after_reopen
```

**Lo que no quedó probado:**
- Quise correr los tests nuevos contra la implementación de la ronda 7, la que siempre reemplaza. El verificador la dejó en `scratchpad/v7/work`, pero el clasificador de permisos me negó listar esa carpeta y no insistí.
- Por eso no demostré que el test de V7-01 y `test_the_biggest_refusal_that_does_not_fit_is_kept[small_last]` fallan con esa regla. Por construcción deberían fallar: con reemplazo siempre, el rechazo de 64 B cabe después de fundir y `degraded` da `False`.
- No hice mutation testing; le toca al verificador.

Solo modifiqué `tests/spec/test_retention_saturation_spec.py` y creé este informe. No toqué los informes anteriores ni las copias `.antes-*.py.txt`, y no hice commit.
