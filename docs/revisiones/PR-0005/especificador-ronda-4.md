# Informe del especificador: ajuste de los tests de especificación a CX-02 (PR #5)

Trabajé solo con el contrato (`CLAUDE.md` y `docs/sprints/SPRINT-02-PLAN.md` §5.4 y §5.5) y no leí la implementación. Lo único que cambié está en `tests/spec/`. No hice commit. Las copias guardadas en `docs/revisiones/PR-0005/*.antes-cx02.py.txt` siguen como estaban.

**Resultado:** los cinco tests que fallaban pasan, los tres casos nuevos también pasan y no se aflojó ninguna aserción. Todas las comprobaciones nuevas usan `==` exacto, salvo una cota inferior en el test del flujo sin fin, donde el contrato no fija la cuenta exacta.

## Archivos cambiados
- `/home/claude/truckbi-security/tests/spec/test_retention_compaction_spec.py`
- `/home/claude/truckbi-security/tests/spec/test_retention_store_spec.py`

## Qué cambió en cada test y por qué

Constante nueva en el archivo de compactación: `ROW_BYTES = 64` (§5.5 CX-02). El docstring del módulo ahora describe CX-02.

1. **`test_compaction_is_logged_with_freed_bytes`**
   - **Antes:** `after.used_bytes == before.used_bytes - freed_bytes`.
   - **Ahora:**
     - Antes de compactar, `by_class["compaction"] == 0`.
     - Después, `by_class["compaction"] == 11 * 64` y `used_bytes == before - freed_bytes + 11 * 64`.
   - **Cuenta de filas para el journal `hb, door, hb, panic, hb, hb, door, hb` (cuántas filas nuevas deja la compactación):**

     | Tabla | Filas | Detalle |
     |---|---|---|
     | `heartbeat_summaries` | 2 | dos ventanas de una hora |
     | `journal_gaps` | 4 | tramos de posiciones {0}, {2}, {4,5}, {7} |
     | `compacted_ranges` | 4 | las secuencias 1, 3 y 6 siguen vivas |
     | `compactions` | 1 | un registro |
     | **Total** | **11** | 704 B |

   - **Se queda:** las comprobaciones de `freed_bytes` (JSON canónico de los latidos borrados), `heartbeats`, `boot_id` y `telemetry == 0`.
   - **Agregué:** `sum(by_class.values()) == used_bytes`.

2. **`test_event_that_does_not_fit_triggers_compaction_first`**
   - **Antes:** `used_bytes == size(door)`.
   - **Ahora:** `used_bytes == size(door) + 4 * 64` y `by_class["compaction"] == 4 * 64`. Cinco latidos seguidos de una sola ventana dejan 1 resumen, 1 tramo, 1 rango y 1 registro.
   - **Se queda:** `ACCEPTED`, `refused == 0`, el registro único con 5 latidos, `freed_bytes` y el resumen con `count == 5`.

3. **`test_refused_when_compaction_is_not_enough`**
   - **Antes:** `used_bytes == used - size(beat)`.
   - **Ahora:** `used_bytes == used - size(beat) + 4 * 64` y `by_class["compaction"] == 4 * 64`. El latido suelto deja una fila en cada una de las cuatro tablas.
   - **Precondición `used - size(beat) + size(late) > limit(CONTEXT)`:** la dejé igual. Sin los 256 B es más estricta, así que sigue siendo válida.
   - **Se queda:** `REFUSED`, `refused == 1` y `compactions() == [1]`.

4. **`test_policy_none_is_the_default_policy`**
   - `BY_CLASS_KEYS` ahora incluye `"compaction"` (línea de `by_class` en §5.4). La comprobación de que todo vale 0 se queda: CX-02 dice "0 por defecto".

5. **`test_used_bytes_are_canonical_json_bytes_by_class`**
   - El diccionario esperado agrega `"compaction": 0`. El resto queda igual, incluida la igualdad exacta del diccionario antes y después de `process_inbox`.

## Tests nuevos para CX-02 (en `test_retention_compaction_spec.py`)

- **`test_compaction_rows_cost_64_bytes_and_a_merged_range_gives_them_back[range_merges|range_apart]`**
  - **Montaje:** primero se compactan dos latidos; se comprueba `compaction == 256`. Después llega un evento vivo como separador y dos latidos en otra ventana, y se compacta otra vez.
  - **`range_merges`:** el separador es de otro dispositivo. Las secuencias siguen a las del rango anterior, así que el rango se funde y su costo neto es 0. La segunda compactación suma exactamente 3 × 64: resumen, tramo y registro.
  - **`range_apart`:** el separador es del mismo dispositivo. Su secuencia viva impide fundir los rangos, así que la segunda compactación suma 4 × 64.
  - **También comprueba:** `freed_bytes`, que `used_bytes == before - freed + added * 64` y que la suma de `by_class` es igual a `used_bytes`.
- **`test_endless_heartbeats_with_a_small_budget_stay_within_the_budget`**
  - **Montaje:** espacio general de unos 3 latidos (1491 B). Llega un latido por hora, se procesa cada uno y el bucle se corta en el primer `REFUSED` (como mucho 2000 vueltas).
  - **En cada paso comprueba:**
    - `used_bytes <= limit(CONTEXT)`;
    - `sum(by_class) == used_bytes`;
    - `compaction` es múltiplo de 64;
    - `compaction >= 64 * (len(compactions()) + len(heartbeat_summaries()))`.
  - **Al final comprueba:**
    - el flujo termina en `REFUSED` y no crece sin límite;
    - ningún latido aceptado se pierde en silencio: resúmenes + latidos vivos = aceptados, y lo mismo con `compactions()`;
    - `used_bytes` es el mismo al reabrir.
  - **Prueba de que el escenario funciona:** lo corrí una vez con una copia temporal que imprimía el estado, y después la borré. Resultado: 9 aceptados, 6 compactaciones y `compaction = 1088` antes del `REFUSED`.

## Ambigüedades y dudas del contrato nuevo (no las resolví adivinando)

- **CX-R1. ¿Se funden los tramos de `journal_gaps`?** §5.5 dice que un rango que se funde devuelve sus 64 B, pero no dice nada de tramos de `journal_gaps` contiguos que se unan entre compactaciones, ni de resúmenes de la misma ventana compactados dos veces (R-11 sigue abierta). Los tests nuevos los separan a propósito, con un evento vivo y otra ventana, para no depender de eso. Por la cuenta del flujo sin fin, parece que la implementación sí funde tramos y rangos, pero no lo exijo.
- **CX-R2. ¿Puede la compactación pasar el presupuesto?** El contrato no dice si las filas nuevas pueden llevar `used_bytes` por encima de `limit(CONTEXT)`, por ejemplo con un `compact_heartbeats()` manual cuando el espacio general ya está lleno de P0. Tampoco dice con qué límite se miden, ni si una compactación automática que cuesta más de lo que libera tiene que correr de todos modos. Con latidos de unos 500 B y como mucho 256 B de filas por latido suelto no pasa en los tests, pero es un hueco del contrato.
- **CX-R3. ¿Cuenta el bucket `compaction` para `degraded`?** Con todo compactado, el `REFUSED` final sale con `used_bytes = 1088 < 1491` y `degraded = False`: el latido no cabe, pero el espacio general no está "agotado" según la definición de §5.5. Es coherente con el texto, pero el operador no ve ninguna señal de que la base ya solo tiene filas de compactación y rechaza latidos. Lo dejo para que lo decida ian.
- **CX-R4. ¿Qué es "fila nueva" de `heartbeat_summaries` si el resumen se fusiona?** Si una ventana ya compactada se fusiona en la misma fila (R-11), no queda claro si eso cuenta como fila nueva (cuesta 64 B) o no.
- **R-13 (sin cambio):** sigo leyendo que la compactación automática que precede a un `REFUSED` se queda, y ahora también su costo de 256 B.

## Comandos y salida real

`export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; uv run pytest -q -p no:randomly tests/spec`
- Antes de los cambios: `5 failed, 2090 passed, 1 skipped in 56.91s`. Fallaban los cinco tests de la lista.
- Después:
```
SKIPPED [1] tests/spec/test_retention_policy_spec.py:203: `total_bytes=None` es válido: sin presupuesto
2098 passed, 1 skipped in 56.40s
```

`uv run ruff check tests/spec && uv run ruff format --check tests/spec`
```
All checks passed!
20 files already formatted
```

Ningún test quedó rojo. Al ajustar no vi nada que indique que la implementación incumple CX-02.
