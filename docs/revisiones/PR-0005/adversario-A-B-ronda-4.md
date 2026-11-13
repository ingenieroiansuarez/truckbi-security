# ADV-0005 A/B, ronda 4: test 06 reemplazado según la decisión de ian

Reemplacé el test 06 por uno que verifica la decisión de ian. Los 15 tests del archivo pasan contra tu árbol de trabajo (`15 passed in 12.43s`), y no encontré hallazgos nuevos.

- **Commit:** `b773105` en `adv/0005-ab`, ya en origin (antes era `12824c4`).
- **Versión anterior literal:** `docs/revisiones/PR-0005/test_adv_0005_ab.ronda3.py.txt`, sacada con `git show 12824c4:tests/adversarial/test_adv_0005_ab.py`.
- **Lint:** `ruff check`, `ruff format` y `mypy` en verde. Corrí `mypy` con `MYPYPATH` apuntando al código corregido. Contra el código de mi rama da 2 errores, porque ahí `FloodWindow` todavía no tiene `sensor_ids`.

**Cómo lo corrí:** volví a copiar tu árbol de trabajo a `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/fixed` (sin `.git`, `.venv` ni `mutants`), con `PYTHONPATH` apuntando a sus `src`, y corrí:

`UV_SYSTEM_CERTS=1 uv run pytest -q -p no:cacheprovider tests/adversarial/test_adv_0005_ab.py`

## Resultados reales contra el árbol de trabajo

`15 passed in 12.43s`. Pasan 01, 02, 02b, 02c, 03, 04, 05, 06 (nuevo), 07, 08, 09, 10, 13, 14 y 15.

## Nota literal de qué cambié y por qué

- **06:** saqué `test_adv_0005_06_first_tamper_with_general_full_is_invisible`. Su aserción pedía que el tamper apareciera uno a uno en el journal, y eso deja de valer con la decisión de ian del 2026-11-13 ("El reducer lee las ventanas abiertas").
- En su lugar puse `test_adv_0005_06_aggregated_tamper_is_evidence_from_the_open_window`, que verifica lo que exige la decisión. La reserva P0 tiene 4096 B, así que el tamper cabría en ella, pero no la puede usar.
  1. **Evidencia inmediata.** Con el espacio general lleno, el `tamper.detected` del sensor `enclosure-cargo` recibe `AGGREGATED`. En esa misma transacción, `open_flood_windows()` muestra una sola ventana `("tamper.detected", "enclosure_open")` con `aggregated == 1`, `stored == 0`, `started_at == T0` y el sensor en `sensor_ids`.
  2. **Sin reservas.** `by_class` tiene `critical == 0` y `protected == 0`, y `budget().aggregated == 1`. Después de drenar el inbox, el tamper no está en el journal uno a uno.
  3. **Ventana vencida sin espacio.** A los 600 s, con `process_inbox()`, la ventana sigue abierta, sigue con `aggregated == 1` y con el sensor visible, `budget().degraded` es `True` y no hay ningún resumen en el journal.
  4. **Con espacio.** Al reabrir con más presupuesto, `open()` cierra la ventana y queda exactamente un resumen 1.1 de `tamper.detected` en el journal, con:
     - `count == 1`;
     - `sensor_ids == ["enclosure-cargo"]`;
     - `other_sensor_events == 0`;
     - `first_occurred_at == last_occurred_at == occurred_at` del tamper;
     - `critical` y `protected` en 0, y el bucket `flood` igual al tamaño del resumen.
- No toqué ningún otro test.

## Sobre el ADV-0005-15 en la ronda 4

El 15 pasa: con el tope lleno, la inundación vuelve a recibir `AGGREGATED`. El costo es el que §5.5 documenta para el rango descartado: una re-entrega muy tardía de un agregado de ese rango, que ya no tiene recibo, se vuelve a contar e infla el conteo. Hace falta que lleguen más de 4096 agregados después de ese rango. No lo reporto como hallazgo porque está escrito en el contrato, pero queda como riesgo para que ian lo acepte de forma explícita.

**No revisé:** mutantes, cobertura ni la suite completa contra la corrección. Solo corrí `tests/adversarial/test_adv_0005_ab.py`.
