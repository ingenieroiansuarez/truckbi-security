# ADV-0005 A/B, ronda 2: ajuste de 04, 07, 09 y 10 y dos hallazgos nuevos contra la corrección

Ajusté los cuatro tests sin cambiar el hallazgo que verifica cada uno, y encontré dos hallazgos nuevos en la corrección.

- **Contra la corrección:** 11 tests pasan y 3 fallan. Fallan el 06 (abierto, lo decide ian) y los dos nuevos, ADV-0005-13 y ADV-0005-14.
- **Contra el código original:** los cuatro tests ajustados siguen fallando.
- **Commit:** `7f2422a` en `adv/0005-ab`, ya en origin (antes era `870ff9b`).
- **Original literal:** `docs/revisiones/PR-0005/test_adv_0005_ab.original.py.txt`, extraído con `git show 870ff9b:tests/adversarial/test_adv_0005_ab.py`.
- **Lint:** `ruff check`, `ruff format` y `mypy` en verde sobre `tests/adversarial/test_adv_0005_ab.py`.

**Cómo lo corrí:** no puedo trabajar en `/home/claude/truckbi-security`, así que copié ese árbol de trabajo (sin `.git`, `.venv` ni `mutants`) a `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/fixed`. Con `PYTHONPATH` apuntando a sus `src` corrí:

`UV_SYSTEM_CERTS=1 uv run pytest -q -p no:cacheprovider tests/adversarial/test_adv_0005_ab.py`

## Resultados reales

**Contra la corrección:** `3 failed, 11 passed in 10.79s`.

| Test | Resultado |
|---|---|
| 01, 02, 02b, 02c, 03, 05, 08 | Pasan |
| 04, 07, 09, 10 (ajustados) | Pasan |
| 06 | Falla: `'tamper.detected' in ['door.opened']`. Sigue abierto y lo decide ian |
| 13 (nuevo) | Falla: `200 filas de anomaly_overflow, una por device_id inventado` |
| 14 (nuevo) | Falla: `el pánico tardío recibió conflict` |

**Contra el código original (`870ff9b`, mi worktree):** los cuatro tests ajustados siguen en rojo, así que todavía detectan el defecto original.

| Test | Falla con |
|---|---|
| 07 | `299 filas tras 300 intentos` |
| 09 | `la base creció 1691648 B con un presupuesto de 20000 B` |
| 10 | `el sensor del tamper real se perdió: {'enclosure-1'}` |
| 04 | Ahora falla al construir el evento: el schema viejo no admite `sensor_ids` |

## Nota literal de qué cambié y por qué

- **04:** el evento forjado de `tamper.detected` ahora incluye `sensor_ids: ["enclosure-1"]` y `other_sensor_events: 0`. Así sigue siendo válido según el contrato de §5.5 y el test mide al store (que rechace un `aggregate` que llega de una fuente) y no la validación del schema. La aserción no cambió.
- **07:** el bucle acepta `ACCEPTED`, `AGGREGATED` o `REFUSED` en cada vuelta, en lugar de exigir `AGGREGATED`. El general deja 1000 B libres. Ahora se exige:
  - filas de `aggregated_ranges` ≤ `1 + 1000 // 64`;
  - bytes cobrados ≥ `64 × (filas − 1)`.
  Es lo que pedía el hallazgo: filas acotadas por el presupuesto y cobradas, no por los intentos del atacante.
- **09:** la cota absoluta `on_disk <= 3 * total` quedaba por debajo del piso fijo del esquema, como señalaste. Ahora mido el crecimiento de las páginas en uso entre 1000 y 3000 latidos compactados, con reapertura en el medio, y exijo crecimiento ≤ `3 * total`. Ese crecimiento era el hallazgo.
- **10:** el tamper de `enclosure-cam` puede recibir `ACCEPTED` o `AGGREGATED`. La aserción ahora busca el sensor tanto en el `sensor_id` de los eventos individuales como en `aggregate.sensor_ids` del resumen. El hallazgo era que el sensor real no aparecía en ningún lado.
- **Nuevos:** agregué los tests 13 y 14 (abajo). No toqué el 06.

---

## Hallazgos nuevos contra la corrección

### ADV-0005-13: `forged_summary` agrega una fila de `anomaly_overflow` por cada `device_id` inventado

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `sqlite_store.py` `_receive_one`, en `conn.execute(_SQL_COUNT_OVERFLOW, (_FORGED_SUMMARY, event.device_id))`.
- Reproducción: `test_adv_0005_13_forged_summaries_grow_anomaly_overflow_per_device`. 200 `identity.failed` 1.1 con `payload.aggregate`, cada uno con un `device_id` distinto, dan 200 CONFLICT y **200 filas** de `anomaly_overflow` con `kind='forged_summary'`.
- Impacto: un atacante hace crecer la tabla sin tope y fuera del presupuesto. Es el mismo patrón que el store ya evita en `event_id_reused`, que usa el alcance `"*"` (verificador del PR #3, N3).
- Corrección propuesta: contar `forged_summary` con alcance `"*"`.

### ADV-0005-14: el tope de 256 rangos funde huecos y un `panic.pressed` que llega tarde recibe CONFLICT

- Severidad: Media (podría ser Alta; el pánico queda como evidencia en `p0_conflicts`, pero no entra al journal)
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `_retention.py` `_mark_range`, en la rama `> RANGE_CAP`. Ahí "las secuencias del hueco pasan a agregado viejo".
- Reproducción: `test_adv_0005_14_range_cap_fold_swallows_a_late_panic`, con `flood_individual_limit=1` y sin presupuesto:
  - 260 `identity.failed` agregados, separados por `door.opened` aceptados;
  - la secuencia 2 (un `panic.pressed`) todavía no llegó;
  - cuando se pasa de 256 rangos, se funden los dos más viejos, `{1}` y `{3}`, y el rango `[1,3]` tapa la secuencia 2;
  - el pánico llega tarde y recibe `CONFLICT` (`sequence_reused`), no `ACCEPTED`.
- Contradicción: dos contratos se rompen con esto.
  - Las entregas fuera de orden son parte de los escenarios (S11).
  - Un `REFUSED` cuya secuencia cae en un hueco fundido ya no se puede reintentar, y §5.4 dice: "la fuente lo conserva y lo reintenta".
- Impacto: un evento legítimo, incluso P0, queda fuera del journal por una acción del atacante sobre los rangos.
- Corrección propuesta: no fundir sobre secuencias que no se recibieron. Por ejemplo, fundir solo rangos que el journal o el inbox ya cubren, o, al llegar al tope, dar `REFUSED` al agregado que abriría un rango nuevo (el costo de 64 B ya existe).

## Lo que revisé en la corrección y no encontró problema

- **Resumen en el bucket `flood` con el límite del general:** las sub-reservas quedan intactas (el 01 pasa).
- **Bucle de `event_id` libre en `_summary_raw`:** termina y ya no hace fallar `receive`, `process_inbox` ni `open` (02, 02b y 02c pasan).
- **`degraded`:** solo se enciende con `blocked` (el 03 pasa).
- **`journal_gaps` y `compacted_ranges`:** `_SQL_LAST_KEPT` incluye `compacted_ranges`.
- **`ingest.persisted`:** ya no cuenta los REFUSED (el 08 pasa).
- **Runner:** suma los agregados sin resumen a `lost` (el 05 pasa).
- **Cuota al arrancar (`flood_quota`):** se retoma solo si la ventana sigue vigente.

**No revisé:** mutantes sobre el código corregido, la cobertura de la corrección y la suite completa contra la corrección. Solo corrí `tests/adversarial/test_adv_0005_ab.py` contra la copia del árbol de trabajo.
