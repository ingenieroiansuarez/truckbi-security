## Informe: falla intermitente de `test_inv05_edge_to_cloud_exactly_one_copy`

El defecto está en el arnés del spec, no en el producto. Lo corregí en el spec con un `finally` de tres líneas (dos de comentario), sin tocar código de producción ni ninguna aserción. Con el cambio, la propiedad pasa 12 veces seguidas sin semilla y también con las dos semillas.

**Rama:** `test/sprint-04-arnes-crash-inv05`. Sale de `f88c557`; la base no lo tenía y el `merge --no-edit f88c557` avanzó en fast-forward. **Commit:** `b29d1a0`. Sin push.

### Diagnóstico con evidencia
- **Mecanismo.** `CloudLink.send_batch` solo vuelve a poner `mode = "ok"` cuando de verdad se llama. Si la acción `crash` llega con el outbox vacío, `SyncClient.run_once` no tiene nada que enviar y no llama al transporte, así que el modo queda armado. Después, un `deliver` mete eventos y el bucle "Drenaje con la red sana" hace el primer envío. Ahí salta `Crash`, que está fuera del `try`.
- **Reproducción.** En este entorno la semilla del encargo (`158314669762845055609533257309746057131`) pasaba incluso antes del cambio. Sí falló una semilla nueva, `294674108586368359197840590173635690946`. La traza apunta a `test_cloud_properties_spec.py:219` (el drenaje) → `step` → `sync.py:93 run_once` → `sync.py:98 _transmit` → `raise Crash`.
- **Instrumentación.** Usé una copia temporal del test, ya borrada, con esa semilla. Mostró `LEAK ['crash'] [('crash_unfired', 0, 'crash'), …]` y `LEAK ['crash','crash','crash','restart','crash','restart','restart','deliver'] [...]`. En todos los casos el `crash` se armó con `pending == 0` y no se llamó a `send_batch`.
- **Por qué el producto está bien.** SPRINT-04-PLAN §4.3 dice que `run_once(now)` "hace como mucho un envío". Sin pendientes no tiene nada que mandar, y durante el backoff tampoco envía. PROTOCOLO §3.3 dice que se envían lotes desde el outbox con backoff. Ningún documento pide enviar con el outbox vacío. El arnés modela un `Crash` como "el proceso muere entre el envío y `mark_synced`": sin envío no hay crash posible.
- **Backoff.** En este arnés la espera casi nunca ocurre, porque `step()` adelanta `now` hasta `next_attempt_at`. La causa real observada es el outbox vacío. Aun así, el `finally` cubre los dos casos.
- **Commit `bd3d4c5`.** No lo reproduje. Encaja con un fallo del arnés, porque no depende de las correcciones de producción.

### Diff resumido (`tests/spec/test_cloud_properties_spec.py`)
```python
                    except Crash:
                        store.close()
                        store = open_store()
                        client = new_client(store)
+                   finally:
+                       # La falla es de esta acción. Si el cliente no envió (outbox vacío o
+                       # esperando su backoff), no queda armada para el drenaje.
+                       link.mode = "ok"
```
**Qué se conserva:**
- Las aserciones siguen iguales: `pending == 0`, `held_invalid == 0`, `held_version == 0`, `synced == len(journal)`, una sola copia por evento y `stored == journal_ids`.
- El conjunto `ACTIONS` y las estrategias no cambian.
- Cada falla sigue afectando al envío de su propia acción, como ya ocurría cuando la acción siguiente era `ok`.
- Una falla que antes quedaba armada tiene su equivalente directo moviendo la acción después de un `deliver`. Por eso no se pierde ningún comportamiento alcanzable.
- El drenaje ahora sí corre con la red sana, como dice su comentario.

### Comandos y salida real
Usé `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`.
- **Antes del cambio:** `uv run pytest -q --no-cov -p no:cacheprovider tests/spec/test_cloud_properties_spec.py -k edge_to_cloud`, 15 veces. Las 3 primeras dieron `1 passed`. Las 12 siguientes dieron `1 failed`, porque la base de ejemplos `.hypothesis` repetía el caso que falla.
- **Después del cambio:** borré `.hypothesis` y corrí `uv run pytest -q --no-cov -p no:cacheprovider tests/spec/test_cloud_properties_spec.py` 12 veces sin semilla. Las 12 dieron `4 passed` (entre 4.39 s y 6.06 s).
- **Semilla del encargo** `--hypothesis-seed=158314669762845055609533257309746057131`: `4 passed in 5.06s`.
- **Semilla que fallaba aquí** `--hypothesis-seed=294674108586368359197840590173635690946`: `4 passed in 4.69s`.
- **`uv run ruff check . && uv run ruff format --check .`:** `All checks passed!` y `333 files already formatted`.

### Riesgos y pendientes
- **No lo medí:** no comprobé cuántos ejemplos llegan ahora a disparar un `Crash` real; el cambio no debería alterar esa cifra. Si se quiere una prueba de que la cobertura del crash se mantiene, falta un conteo con `hypothesis.event`.
- **Revisión:** según METODOLOGIA, un verificador distinto tiene que revisar esta corrección. No guardé ningún informe en `docs/revisiones/PR-0013/`; si hace falta el informe literal del especificador, este texto sirve como tal.