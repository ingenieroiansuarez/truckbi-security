## Resumen

Actualicé el spec para que exija la lista cerrada de ADR-0010 regla 2; la documentación lo respalda. La propiedad de INV-02 y el test nuevo pasan. El archivo completo **no queda en verde**: `test_inv05_edge_to_cloud_exactly_one_copy` falla en todas las corridas. Esa falla ya existía sin mi cambio y viene del arnés del spec. No la toqué porque está fuera de mi alcance.

- **Commit:** `3177356`, en la rama `test/sprint-04-spec-inv02-lista-cerrada`. No hice push.
- **Por qué otra rama:** `feat/sprint-04-outbox-sync` está abierta en otro worktree y no puedo cambiarme a ella aquí. Creé mi rama desde su punta, `35837de`.
- **Aviso del autor:** `35837de` ya era ancestro de mi rama (lo comprobé con `git merge-base --is-ancestor`), así que no hizo falta merge ni cherry-pick.

## 1. Decisión: la documentación respalda la lista cerrada

- **METODOLOGIA §9, INV-02:** "Solo cuenta como 'otra evidencia' la de la lista cerrada de ADR-0010 (regla 2), que excluye todo lo que es consecuencia de la propia pérdida de señal." También dice que la regla vale "ni en el edge ni en la nube".
- **ADR-0010 regla 2:** fija la lista cerrada: `door.opened`, `tamper.detected`, `power.main_lost`, `identity.failed` y `panic.pressed`. Agrega: "No cuentan como evidencia: otros eventos `connectivity.*`, la ausencia de latidos, `device.sensor_fault` con falla `missing` y cualquier evento que sea consecuencia de la propia pérdida de enlace […] La nube aplica la misma regla."
- **ADR-0016 regla 3:** "La señal no entra nunca a la lista, así INV-02 se cumple por construcción". Ahí todo incidente sale de evidencia de la lista: dos evidencias para ALERT, o R-001 pánico, R-002 puerta y R-005 energía.

**Matiz para ian.** Tres textos formulan el mínimo en negativo: SPRINT-04-PLAN §4.6 ("ningún incidente aceptado tiene como fuentes solo conectividad o latidos"), PROTOCOLO_EVENTOS §1 y la columna "Cómo se verifica" de INV-02. No contradicen la lista cerrada, porque exigir una fuente de la lista ya implica ese mínimo. Pero ningún documento obliga a **aceptar** un incidente sostenido solo por `ignition.changed`, y eso era lo que exigía el spec con su "si y solo si" sobre la lista negativa. Esa parte contradecía INV-02 y es lo único que cambié. Conviene que alguien alinee esos tres textos con la lista cerrada; no edité documentación.

## 2. Cambios (+33 −4)

**`tests/_support/cloud_spec_kit.py`:** agrega `EVIDENCE_TYPES`, una copia literal de la lista de ADR-0010 regla 2 con la cita. `CONNECTIVITY_OR_HEARTBEAT` queda igual.

**`tests/spec/test_cloud_properties_spec.py`:**
- El docstring describe la propiedad 3 como "se acepta si y solo si alguna fuente es de la lista cerrada; si no, `rejected` con `invalid`", con las citas.
- La regla pasó de `only_noise = all(... in CONNECTIVITY_OR_HEARTBEAT)` a `has_evidence = any(... in kit.EVIDENCE_TYPES)`. Sin evidencia, el ACK debe ser `rejected` con código `invalid`; con evidencia, `accepted`.
- Sobre el store, conservé `assert not types <= CONNECTIVITY_OR_HEARTBEAT` (el mínimo del plan) y agregué `assert types & kit.EVIDENCE_TYPES`.
- Agregué al generador `SOURCE_TYPES` cuatro tipos que no son evidencia: `door.closed`, `motion.changed`, `power.main_restored` y `clock.tick`.
- Test nuevo, `test_inv02_evidence_list_is_the_closed_list_of_adr_0010`: comprueba que `guardian_domain.rules.EVIDENCE_TYPES` es igual a la lista de la ADR.
- El resto del spec no cambió. El nombre del test de la propiedad se mantiene.

**Límites que dejé abiertos:**
- No agregué `identity.failed` ni `device.sensor_fault` al generador, porque el kit no tiene payload para ellos.
- El spec no exige el `reason` `inv02_weak_sources`, solo `code == "invalid"`, igual que antes.
- Las condiciones de contexto de la regla 2 no las puede evaluar la nube y el spec no las prueba: `door.opened` sin conductor, `identity.failed` repetido y la excepción de `camera_occluded`.

## 3. Comandos y salida real

`export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS; uv run pytest -q --no-cov -p no:cacheprovider tests/spec/test_cloud_properties_spec.py`, tres veces con mi cambio:
```
FAILED tests/spec/test_cloud_properties_spec.py::test_inv05_edge_to_cloud_exactly_one_copy
1 failed, 3 passed in 4.65s   (3.55s y 3.94s en las otras dos)
```
Solo las dos de INV-02 (`-k inv02`): `2 passed, 2 deselected in 2.03s`.

`uv run ruff check . && uv run ruff format --check .`:
```
All checks passed!
332 files already formatted
```

**La misma corrida sin mi cambio:** restauré los dos archivos originales con `git checkout` y corrí con la semilla 69976101638387278032119673175696703599 y tres veces más sin semilla. Las cuatro dieron `2 failed, 1 passed`:
- `test_inv05_edge_to_cloud_exactly_one_copy` falla igual que con mi cambio;
- `test_inv02_no_accepted_…` falla porque la nube ya rechaza incidentes que el spec viejo esperaba aceptados.

## 4. Falla de INV-05 (anterior a mi cambio, no corregida)

En `tests/spec/test_cloud_properties_spec.py`, `CloudLink.send_batch` vuelve `mode` a `"ok"` solo cuando de verdad se envía algo. Si en la acción `crash` el `SyncClient` está en backoff y no envía, el modo `crash` queda pendiente. Así salta un `Crash` (un `BaseException`) en el bucle "Drenaje con la red sana", que no lo captura (línea 219, `step()`). Parece un defecto del arnés y no de la nube. Habría que decidir si el drenaje debe empezar con `link.mode = "ok"` o si el modo se debe consumir por paso. Lo dejo para el autor del PR o para ian.