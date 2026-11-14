# Informe del especificador: tests de especificación para CX-01

Agregué cinco tests de especificación para CX-01 al final de `tests/spec/test_retention_store_spec.py`. Los cinco pasan. La suite `tests/spec` completa pasa, y ruff `check` y `format --check` pasan. No hay ningún test en rojo.

Escribí los tests solo desde el contrato:
- `CLAUDE.md`
- `docs/sprints/SPRINT-02-PLAN.md` §5.4 y §5.5
- ADR-0014 §4
- el schema JSON del evento, para saber qué `device_id` acepta

No leí nada de `packages/` salvo ese schema.

## Archivo cambiado

`/home/claude/truckbi-security/tests/spec/test_retention_store_spec.py` es el único archivo cambiado, y todos los cambios son agregados al final:
- **Líneas 1 a 612:** idénticas a `docs/revisiones/PR-0005/test_retention_store_spec.antes-v3-03.py.txt`. Lo comprobé con `diff`, sin diferencias.
- **Líneas 613 a 815:** sección nueva "§5.5 (CX-01)".

Además:
- No toqué nada fuera de `tests/spec/`.
- No hice commit.
- `ruff format` solo cambió una línea mía.

## Cómo se observa

La API pública no alcanza para verlo:
- `anomaly_overflow()` es un total.
- `budget()` no ve la tabla del desborde.

Por eso los tests cierran el store y leen la base con `sqlite3.connect("file:...?mode=ro", uri=True)`, en modo solo lectura. Leen dos cosas:
- **La tabla `anomaly_overflow(kind, device_id, dropped)`** de ADR-0014 §4.
- **Las filas de cada tabla**, contadas en el volcado `iterdump()`. Así no armo SQL a mano, que ruff marca con S608.

Uso la cuenta de filas como cota y no el tamaño del archivo, porque SQLite reserva páginas de forma no determinista.

Comprobé a mano que la cuenta no es trivial. Las dos bases dan 19 tablas con filas reales, por ejemplo `devices: 1`, `inbox: 3` y `anomaly_overflow: 1`. La fila de desborde es `('event_id_reused', '*', 30)` en una base y `('event_id_reused', '*', 300)` en la otra.

## Helpers nuevos

- **`_read_only`, `_overflow_rows` y `_row_counts`:** leen la base en solo lectura.
- **`_reuse_with_rogue_devices(db, spec, deliveries)`:** prepara el escenario y comprueba en cada entrega que `anomaly_overflow()` sube exactamente de a 1. Pasos:
  1. Llena el espacio general con 3 `door.opened` y comprueba que `degraded` es `True`.
  2. Reusa `deliveries` veces el `event_id` del primero, con un `device_id` distinto cada vez (`rogue-0000`, …).
  3. Cada dispositivo es nuevo y su secuencia está libre, así que el único conflicto posible es `event_id_reused`.

## Tests agregados

1. **`test_cx01_event_id_reused_with_rogue_devices_is_conflict_and_counted`:** 300 entregas. Comprueba que:
   - todas son `CONFLICT`;
   - `anomaly_overflow()` sube 300, de a uno por entrega;
   - `anomalies()` queda vacía;
   - `used_bytes` no cambia.
2. **`test_cx01_event_id_reused_overflow_has_a_single_star_scope`:** después de 300 entregas, en la base, el desborde de `event_id_reused` es exactamente una fila, `("event_id_reused", "*", 300)`. Ninguna fila lleva un `device_id` `rogue-*`.
3. **`test_cx01_rogue_deliveries_do_not_grow_the_database`:** es la cota observable. Prepara dos bases iguales, una con 30 entregas y otra con 300. Comprueba que:
   - tienen las mismas filas en cada tabla;
   - solo cambia el número `dropped`;
   - la base grande tiene `("event_id_reused", "*", 300)`.

   Justificación: el motivo de CX-01 es que la fuente "ya no puede hacer crecer la base", y lo que crece con las entregas tiene que ser un contador, no filas. Ver R-18.
4. **`test_cx01_star_scope_is_shared_by_every_reused_event_id`:** el alcance `"*"` es por `kind`, no por `event_id`. Envía tres entregas:
   - una con el mismo `device_id` del original y otro tipo de evento;
   - dos de otro `event_id`, con `rogue-a` y `rogue-b`.

   Las tres son `CONFLICT`, `anomaly_overflow()` sube 3, la base tiene una sola fila `("event_id_reused", "*", 3)` y ninguna fila de `rogue-a` ni de `rogue-b`.
5. **`test_cx01_sequence_reused_keeps_its_device_scope`:** `sequence_reused` no cambió de alcance. Con el espacio general lleno, envía dos choques de secuencia en `sim-device-01` y uno en `sim-device-02`. Los tres son `CONFLICT` y `anomaly_overflow()` sube 3. La base tiene `("sequence_reused", "sim-device-01", 2)` y `("sequence_reused", "sim-device-02", 1)`, sin fila `"*"`. Ver R-19.

## Ambigüedades

- **R-18 (anotada en el docstring del test 3):** §5.5 solo fija el alcance del contador de desborde. No dice en palabras si un `CONFLICT` sin espacio general puede crear otras filas por `device_id`, por ejemplo en `devices`.
  - Elegí leer que no deja nada por dispositivo. Me apoyo en el motivo de CX-01 ("el `device_id` lo elige quien envía") y en ADR-0014 §4 ("nunca entra al journal").
  - La implementación cumple esta lectura: `devices` queda en 1 fila.
  - Conviene que ian confirme si esta cota es parte del contrato.
- **R-19 (anotada en el docstring del test 5):** §5.5 no dice cuál es el alcance del desborde de `sequence_reused`.
  - Tomé ADR-0014 §4: "el tope de `event_id_reused` es por `kind`; el de `sequence_reused`, por dispositivo", y la tabla está indexada por `(kind, device_id)`. Con eso, el alcance es por dispositivo y nunca `"*"`.
  - Esto no abre el mismo agujero: un `sequence_reused` exige una secuencia ya aceptada de ese dispositivo, y eso cuesta espacio.
- **Ambigüedad sin test:** CX-01 dice "con el espacio general lleno". ADR-0014 §4 describe además un segundo camino al desborde: con espacio, las anomalías se guardan hasta 64 y las siguientes se cuentan en `anomaly_overflow`. Para ese camino, el contrato no dice si el desborde de `event_id_reused` también usa el alcance `"*"`.
  - El ataque de CX-01 se puede repetir por ese camino: guardar 64 y después enviar miles de `device_id` nuevos.
  - No escribí un test, porque fijaría algo que el contrato no dice y podría quedar rojo sin motivo.
  - Recomiendo que ian lo aclare en §5.5 o en ADR-0014 §4.

## Comandos ejecutados y salida real

1. `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; uv run pytest -q -p no:randomly tests/spec` (última corrida, después del formato):
```
=========================== short test summary info ============================
SKIPPED [1] tests/spec/test_retention_policy_spec.py:203: `total_bytes=None` es válido: sin presupuesto
2103 passed, 1 skipped in 58.77s
```
   El skip ya estaba en la suite y no es mío.

   Solo los tests nuevos, con `-k cx01`:
```
5 passed, 35 deselected in 2.13s
```

2. `uv run ruff check tests/spec && uv run ruff format --check tests/spec`. La primera corrida falló:
```
S608 Possible SQL injection vector through string-based query construction
   --> tests/spec/test_retention_store_spec.py:655:36
Found 1 error.
```
   Lo corregí sin `noqa`: ahora las filas se cuentan con `iterdump()`.

   La segunda corrida pasó `check` y falló en `format --check`:
```
All checks passed!
unformatted: File would be reformatted
   --> tests/spec/test_retention_store_spec.py:706:75
1 file would be reformatted, 19 files already formatted
```
   Era una sola línea mía (`@@ -703,9 +703,7 @@`), así que corrí `uv run ruff format` sobre el archivo.

   Corrida final:
```
All checks passed!
20 files already formatted
```

## Riesgos que quedan

- **Los tests no se probaron en rojo.** No puedo cambiar la implementación, así que nunca vi fallar estos tests contra una implementación que cuente por dispositivo. Los tests 2, 3 y 4 fallarían si el desborde de `event_id_reused` usara el `device_id`. Eso lo confirma la mutación o un verificador.
- **Dependencia del esquema:** los tests dependen de los nombres `anomaly_overflow`, `kind`, `device_id` y `dropped` de ADR-0014 §4. Si cambia el esquema, hay que actualizarlos.
- **Archivo ajeno en la carpeta:** en `tests/spec/__pycache__/` hay un `test_zz_dbg_tmp.cpython-312-pytest-9.2.0.pyc` que no es mío. No existe su `.py` y no lo toqué.
