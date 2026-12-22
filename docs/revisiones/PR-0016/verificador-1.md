# Verificador A del PR #16: ADV-0016-01 a ADV-0016-11

- Código revisado: `969d5cd` (corrección: `git diff beaf7ae..969d5cd`), en la rama `verif/0016-a`.
- Tests propios: commit local `488a27eafa5082534e4d1204291fba7eba436da4`, `tests/adversarial/test_verif_0016_a.py` (2 pasan, 1 `xfail(strict=True)`). Sin push.
- Código de producción sin cambios: todas las mutaciones se revirtieron y `git diff 969d5cd` solo muestra ese archivo.

**Resultado: los 11 hallazgos quedan VERIFICADOS.** Hay 3 hallazgos nuevos, todos de severidad Baja. V-0016-01 es una regresión menor que introdujo la corrección de ADV-0016-08.

## Comprobaciones comunes

- **Los tests adversariales no se debilitaron.** Comparé `test_adv_0016_abdf.py` con `adv/0016-abdf`, y los dos `test_adv_0016_cegh.py` con `adv/0016-ceg`. Solo se quitaron las marcas `xfail` y, en el de `tests/system`, el `import pytest` que quedó sin uso.
- **Los specs no cambiaron.** `tests/spec` es igual en `beaf7ae`, en `969d5cd` y en `spec/sprint-04b`.
- **Los tests detectan el código viejo.** Con `apps`, `packages`, `deploy`, `tools`, `perf` y `tests/system/test_compose.py` de `beaf7ae`, `test_adv_0016_abdf.py` da `14 failed, 1 passed`. El que pasa es el de ADV-0016-01, como estaba previsto.
- **Con la corrección todo pasa.** Los dos archivos adversariales sin Docker dan `29 passed`.
- **Regresión parcial.** Unitarios de edge, nube mock, configuración y herramientas, cuatro specs de nube, integración de configuración, `tests/security` y aislamiento del Compose: `761 passed`.
- **Las imágenes Docker salen de este código.** El SHA-256 de `cloud_link.py`, `cloud.py`, `_store.py` y `server.py` dentro de las imágenes coincide con el del worktree.

## Resultado por hallazgo

| Id | Sev. | Resultado | Evidencia |
|---|---|---|---|
| ADV-0016-01 | Alta | **VERIFICADO** | Quité el filtro de tenant de `vehicle_view`, como el adversario. Ahora falla `test_adv_0016_01_same_vehicle_id_in_two_tenants_does_not_leak_incidents`. Sin el mutante, pasa. |
| ADV-0016-02 | Media | **VERIFICADO** | Con Docker real, `pytest tests/system -k scenario_reaches` da `2 passed`. Al cambiar el volumen `cloud-data` por un `tmpfs`, da `2 failed`: `nuevos=6` en S13 y `nuevos=5` en S18, donde se exige `nuevos=0`. Antes ese cambio daba 2 passed. |
| ADV-0016-03 | Media | **VERIFICADO** | El test pasa. Si cada recorrido vuelve a contar aparte, falla. Contra la nube mock real, S13 y S18 siguen dando `duplicados=0`, también tras reiniciarla. |
| ADV-0016-04 | Media | **VERIFICADO** | Ver el detalle abajo. |
| ADV-0016-05 | Baja | **VERIFICADO** | La mediana y el `ci95` de la línea base se recalculan iguales a partir de sus 5 muestras. El juez no falla con ×1, ×1,1 ni ×1,2, y falla con ×1,3, ×2 y ×20. Corrí P4 real con k6, 5 corridas de 16 s: `1 passed`, mediana de 21,7 ms, sin errores, duplicados ni cruces en las corridas que miré. |
| ADV-0016-06 | Baja | **VERIFICADO** | Corté `provision.py` en cada una de sus operaciones de disco, desde 6 estados previos: 84 casos, 0 con una llave y un registro que no sean pareja tras la corrida siguiente. |
| ADV-0016-07 | Baja | **VERIFICADO** | El test pasa, y sin el relleno falla. Una base creada con `beaf7ae` (columna `NOT NULL`) abre sin error. Ver V-0016-02. |
| ADV-0016-08 | Baja | **VERIFICADO** | Las 5 direcciones del hallazgo se rechazan. Por la CLI, `http://h#`, `http://a..b` y `http://h:99999` dan un error de uso y código 2, sin traceback. Ver V-0016-01. |
| ADV-0016-09 | Baja | **VERIFICADO** | Los 3 casos se rechazan al arrancar. Si se quita la exigencia de que el dispositivo esté en su propia lista, el test falla. |
| ADV-0016-10 | Baja | **VERIFICADO** | Repetí la medida con `retry_after_s: 0` y un replay. Ventana de 600 s: 109 fallidos, 0,3 s. De 3600 s: 159 fallidos, 0,2 s. De 30 días, el máximo del schema: 43 299 fallidos, **42 s**, frente a los 34 min estimados. En los tres, 0 perdidos. |
| ADV-0016-11 | Baja | **VERIFICADO** | Mueren los 4 mutantes: sin `sync_until` antes del tic, sin `sync_until` antes de la ventana final, reinicio sin cliente nuevo y `accepted_at` con `max`. El L4 nuevo pasa con 8 iteraciones. Si el lote deja de ser una transacción, falla con "un lote quedó a medias". |

### Detalle de ADV-0016-04

Probé el proxy del DAST contra la nube real y contra nubes falsas:

- **Conexión cortada o rechazada:** se cuenta y `problems` la reporta.
- **Cuelgue:** 502 a los 30 s, contado.
- **Respuesta cortada a la mitad:** contada.
- **Nube detenida después de responder bien:** `still_alive` da `False`.
- **Falsos positivos:** ninguno. Cuerpos de 0,6, 2 y 20 MB dan 400, 400 y 413, y no se cuentan como caída.
- **Baseline de ZAP:** ahora también pasa por un proxy que cuenta.

Límite: ningún test cubre `main()` de `dast.py`. Si se quita ahí el uso de `still_alive`, `tests/unit/test_cloud_tools.py` sigue en verde. No lo cuento como hallazgo: una nube caída durante el escaneo ya se detecta por las peticiones sin respuesta.

## Hallazgos nuevos

### V-0016-01: `--cloud-url` acepta un esquema con la "s" larga de Unicode

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `packages/adapters/src/guardian_adapters/cloud.py`, `_ORIGIN`
- Reproducción: `test_v_0016_01_the_scheme_is_plain_ascii` (`xfail` estricto). `re.IGNORECASE` sin `re.ASCII` hace que `https?` acepte `httpſ://` (U+017F).
  - En `969d5cd`, `guardian scenario run S18 --replays 1 --cloud-url 'httpſ://127.0.0.1:9' …` termina con `perdidos=5, intentos=106 (106 fallidos)` y código 1.
  - Con el adaptador de `beaf7ae`, la misma orden daba el error de uso correcto.
- Impacto: es el mismo síntoma de ADV-0016-08, un error de uso informado como pérdida de eventos, en una dirección muy improbable. No hay riesgo de seguridad: el puerto de salida niega la ruta y nada sale. Por la misma causa, el signo Kelvin (U+212A) pasa el patrón en el host, pero ahí el resultado es un `TransportError` normal.
- Corrección propuesta: compilar el patrón con `re.IGNORECASE | re.ASCII`.
- Estado: Abierto

### V-0016-02: Dos mutantes vivos en la copia de latidos del PR A

- Severidad: Baja
- Enfoque: B
- Veredicto: CONFIRMADO. El código actual es correcto; faltaba el test.
- Ubicación: `apps/mock-cloud/src/guardian_mock_cloud/_store.py`, `_BACKFILL`
- Reproducción: cada cambio, aplicado solo, deja en verde `tests/unit/mock_cloud` y los specs de estado, servidor y nube mock (246 pasan):
  - `min(sequence)` en vez de `max(sequence)`;
  - una hora inventada en vez de `NULL` en `accepted_at`.

  La base de ejemplo del PR A trae un solo latido, y ningún test mira `connectivity` después de copiarlo.
- Impacto: una regresión mostraría el latido más viejo, o daría por conectado o desconectado a un vehículo cuya última llegada se desconoce. Contradiría §7.2 con el CI en verde.
- Corrección propuesta: conservar `test_v_0016_02_the_backfill_keeps_the_last_heartbeat_without_an_arrival_time`. Pasa hoy y mata los dos mutantes.
- Estado: Abierto

### V-0016-03: Ningún test cubre que `provision.py` compare la pareja

- Severidad: Baja
- Enfoque: B
- Veredicto: CONFIRMADO. El código actual es correcto; faltaba el test.
- Ubicación: `deploy/provision.py`, `_match` y `main`
- Reproducción: la corrección tiene dos defensas, comparar la pareja y borrar la llave antes de escribir el registro. El test de ADV-0016-06 pasa con cualquiera de las dos. Al volver a `key_file.exists() and registry_file.exists()`, los tests de `provision` siguen en verde.
- Impacto: si la comparación se pierde, un volumen mezclado o restaurado con la llave de otro vuelve a dejar todo en 401 sin aviso. Solo afecta a llaves sintéticas.
- Corrección propuesta: conservar `test_v_0016_03_provision_replaces_a_key_and_a_registry_that_are_not_a_pair`. Pasa hoy y mata ese mutante.
- Estado: Abierto

## Lo que intenté y no encontró problema

- **Costo de copiar latidos al abrir:** se repite en cada arranque. Con 1 millón de eventos, abrir la base tarda entre 1,7 y 1,9 s.
- **Otras direcciones raras:** probé 27, con IPv6, puertos con ceros, dígitos árabes, punycode, espacios, barra invertida y punto final. Todas se rechazan o terminan en `TransportError`, salvo la de V-0016-01.
- **Espera lenta de ADV-0016-10:** se reinicia tras un éxito y S13 y S18 siguen vaciando el outbox.
- **Quitar `sync_until` antes de cada evento:** lo detecta `tests/spec/test_runner_cloud_spec.py`.

## Lo que no pude revisar

- **ZAP completo:** no lo corrí por duración. Verifiqué el proxy y sus jueces, no el escaneo.
- **P4 con 60 s por corrida:** corrí 16 s. Con 8 s el test falla porque el plan no llega a generar reintentos; no es un defecto de la nube. No comprobé cómo se compara un runner alojado con la línea base, que se midió en otra máquina.
- **Suite completa, cobertura y mutmut:** no los repetí, según el encargo.
- **`tests/system` completo:** solo corrí los dos casos de escenario.
- **ADV-0016-50 a -64:** no eran de este encargo. Sus tests sin Docker pasan, pero no los doy por verificados.
