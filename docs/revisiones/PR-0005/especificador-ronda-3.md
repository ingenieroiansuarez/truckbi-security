Ajusté el test del tope de 256 rangos a §5.5 actual. El comportamiento ya pasa. Queda un solo fallo: el test del contador `ranges_dropped`, porque §5.5 no dice dónde se lee ese total.

**Resultado real** de `uv run pytest -q -p no:randomly tests/spec` en `/home/claude/truckbi-security`: `1 failed, 2094 passed, 1 skipped in 57.54s`.

- **Fallo:** `tests/spec/test_retention_flood_spec.py::test_dropped_ranges_are_counted`, con `AttributeError: 'SqliteEventStore' object has no attribute 'ranges_dropped'`.
- **Salto:** `total_bytes=None` en el test de tipos, que es válido.

### Archivos
- **Cambiado:** `/home/claude/truckbi-security/tests/spec/test_retention_flood_spec.py`, el único archivo de tests que toqué.
- **Original literal (versión de bde5351):** `/home/claude/truckbi-security/docs/revisiones/PR-0005/test_retention_flood_spec.ronda2.py.txt`.
- **Copia en mi rama:** dejé el mismo cambio y el original en el commit `59d47aa` de `worktree-agent-a5cb6cfe837299bfd` (sin push). No me lo pediste; es para que la rama del especificador no quede atrás.

### Nota literal de qué cambié
- **`test_ranges_are_capped_at_256_per_device`**, reescrito según §5.5 (ADV-0005-14 y 15):
  - Con N=1 y una ventana de 86 400 s, se agregan 258 secuencias impares, cada una en su propio rango.
  - Se exige que todas sean `AGGREGATED`, también la 257 y la 258 que pasan el tope (antes esperaba la 257 `REFUSED`), y que `budget().aggregated` sea 258.
  - Se exige que los huecos no se fundan. Tres `panic.pressed` atrasados con secuencias de hueco (2 y 4, en los rangos más viejos ya descartados, y 300) son `ACCEPTED`, y `anomaly_overflow()` no cambia. Antes exigía `CONFLICT` para la secuencia 2 porque los rangos se fundían.
- **`test_dropped_ranges_are_counted`**, test nuevo con la misma carga. Exige `ranges_dropped` igual a 0 tras 256 rangos, a 1 tras el 257 y a 2 tras el 258.
- **`_ranges_dropped(store)`**, helper nuevo. Lee `budget().ranges_dropped` y, si no existe, `store.ranges_dropped()`.

### Ambigüedad R-17 (la reporto, no la resuelvo)
§5.5 habla del "total `ranges_dropped`" pero no dice en qué API se lee. El código actual no lo expone ni en `budget()` ni como método del store, así que el test nuevo falla. No miré el código para adivinar el nombre. Para cerrarlo hace falta que §5.5 nombre el punto de lectura (por ejemplo `BudgetState.ranges_dropped`); con eso ajusto el helper en una línea. Si el plan elige otro lugar, el que tiene que cambiar es el código o el plan, no el test.

Los tests no prueban si descartar un rango libera los 64 B que se le cobraron en `flood`, porque §5.5 no lo dice.
