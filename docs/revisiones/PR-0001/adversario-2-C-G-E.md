<!-- Salida literal del agente adversario, sin editar. Generada el 2026-11-13 sobre el commit 71120ed. Las rutas /tmp/... son del entorno de revisión y no están en el repo. -->

## Informe adversarial (enfoques C, G, E): rama docs/sprint-0-fundacion, `git diff main..HEAD`

No modifiqué ningún archivo del repo. Todos los archivos de prueba están en `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/adv2/`: eventos `e01..e18`, escenarios `s01..s08`, réplicas del bucle de CI en `ci/c1..c3` con `ci/loop.sh`, y la prueba de `$ref` en `refonly/`. En adelante uso `$SCH` = `/home/claude/truckbi-security/packages/contracts/schemas/` y `$ADV` = el directorio de pruebas anterior. Comando base para los eventos: `uv tool run check-jsonschema --schemafile $SCH/guardian-event.v1.schema.json $ADV/<archivo>`.

### ADV-0001-50: Se puede cerrar un incidente bajo coacción, y el contrato no registra quién lo cerró
- Severidad: Alta
- Enfoque: C
- Veredicto: CONFIRMADO
- Ubicación:
  - ADR-0010 regla 5 (`docs/arquitectura/adr/0010-modelo-de-estados.md:28`) exige "no bajo coacción".
  - `MODELO_AMENAZAS.md:49` (T17) deja el PIN de coacción como "posible (U-12)", y U-12 está abierta (`INCOGNITAS.md:18`).
  - `payload_incident` (guardian-event.v1, alrededor de las líneas 820-880) no tiene actor, ni método, ni referencia a sesión.
- Reproducción: `$ADV/e08_incident_closed_no_actor.json` es un `incident.updated` con `status: "closed"`, `security_state: "NORMAL"` y sin dato alguno de quién cerró. Pasa la validación (`ok -- validation done`). Además, `rule_id` (`^R-[0-9]{3}$`) es obligatorio en todo `incident.updated`, así que un cierre humano tiene que hacerse pasar por una decisión de regla.
- Impacto:
  - El agresor puede obligar al conductor a autenticarse y cerrar el incidente. Para el sistema eso es indistinguible de un cierre legítimo, porque "no bajo coacción" no se puede verificar sin PIN de coacción.
  - No hay ningún tipo de evento para la acción humana (reconocer, recuperar, cerrar). Por eso la salida de `INCIDENT` no se puede rastrear hasta su evento fuente (INV-03).
  - ADR-0010 deja además `RECOVERY→NORMAL` "tras condiciones configurables", lo que choca con "el sistema nunca cierra un incidente solo".
- Corrección propuesta:
  - Agregar un evento `incident.resolution_requested` (o similar) con `actor_kind`, `actor_ref` seudónimo, `session_id` y `method`.
  - Hacer que en `incident.updated` el campo `rule_id` sea excluyente con `actor_ref`.
  - Decidir U-12 antes de fijar la regla 5.
  - Exigir que el cierre de un incidente de pánico venga de un operador remoto y no solo del conductor.
  - Agregar un escenario S08 que pruebe que el cierre por parte del conductor no borra la alerta en la nube.

### ADV-0001-51: La validación de schema no sostiene INV-07; UID de NFC, cédula, nombre y PIN pasan por campos `id` y por texto libre
- Severidad: Alta
- Enfoque: C/G
- Veredicto: CONFIRMADO
- Ubicación:
  - `driver_ref` (guardian-event.v1:592) usa `$defs/id` `^[a-z0-9][a-z0-9-]{0,62}$`.
  - `model_id` (línea 811) es texto libre de hasta 128 caracteres.
  - `sensor_id`, `input_id`, `vehicle_id` y `tenant_id` también son `id`.
  - `PROTOCOLO_EVENTOS.md:26` afirma que `additionalProperties: false` evita que "un campo así" pase. `METODOLOGIA.md:182` pone "Validación de schema" como verificación de INV-07.
- Reproducción (todos dan `ok -- validation done`):
  - `e01_nfc_uid_as_driver_ref.json`: `driver_ref: "04a2b3c4d5e680"`, que es un UID crudo.
  - `e02_cedula_as_driver_ref.json`: `"cc-1032456789-juan-perez"`.
  - `e03_pin_in_model_id.json`: `model_id: "pin=4821 conductor Juan Perez CC 1032456789"`.
  - `e04_plate_and_name_in_ids.json`: `vehicle_id: "placa-abc123"`, `tenant_id` con nombre y cédula, `sensor_id: "pin-4821"`.
- Impacto: `additionalProperties` solo bloquea nombres de campo nuevos, no valores sensibles dentro de campos permitidos. El control que la documentación declara para INV-07 no existe, y el ejemplo inválido `pin-in-payload.json` da una falsa sensación de cobertura.
- Corrección propuesta:
  - Darle a `driver_ref` un formato de seudónimo no ambiguo, por ejemplo `^drv-[0-9a-f]{32}$` (HMAC), que no se pueda confundir con un UID hexadecimal de 7 a 10 bytes ni con un número de documento.
  - Restringir `model_id` a `^[a-z0-9._-]+@[0-9a-f]{12}$`.
  - Agregar ejemplos inválidos para cada caso de arriba.
  - Corregir la redacción de `PROTOCOLO_EVENTOS.md:26`: el schema mitiga el riesgo, no lo garantiza.

### ADV-0001-52: El gate "ejemplos inválidos deben fallar" da verde en falso (cualquier error cuenta como "rechazado")
- Severidad: Alta (gate de CI; METODOLOGIA §3.2 lo define como zona crítica)
- Enfoque: G/E
- Veredicto: CONFIRMADO
- Ubicación: `.github/workflows/docs-ci.yml:29-40`
- Reproducción: el script del job copiado tal cual en `$ADV/ci/loop.sh` y ejecutado en tres directorios aislados. Los tres dan `ok (rechazado) … exit=0`:
  - `c1`: un JSON truncado, que falla por error de parseo.
  - `c2`: el directorio `invalid/` vacío. El glob no se expande, se itera el literal `*.json` y el archivo "no existe".
  - `c3`: falta el archivo del schema, porque la ruta está rota.
- Impacto:
  - El gate no distingue "rechazado por la regla que el ejemplo quiere probar" de "falló uvx, falta el archivo o el JSON está roto". Si alguien borra o renombra el schema, o vacía la carpeta, CI sigue en verde.
  - Ninguno de los 6 inválidos fija cuál es su error esperado. Comprobé a mano que hoy cada uno falla por la razón correcta, pero nada lo exige.
- Corrección propuesta:
  - Usar `shopt -s nullglob` y fallar si hay 0 archivos.
  - Distinguir el código de salida 1 (errores de validación) de los demás.
  - Exigir la aparición de un `expected_error` (ruta JSON más palabra clave) guardado al lado de cada ejemplo, por ejemplo con un pequeño script en Python con `jsonschema` que compare `error.json_path` y `error.validator`.

### ADV-0001-53: El schema de escenarios permite expectativas que no prueban nada y payloads sin validar (incluido PIN/UID)
- Severidad: Alta
- Enfoque: G/C
- Veredicto: CONFIRMADO
- Ubicación: `scenario.v1.schema.json:130-132` (`payload: {type: object}`), `:164-188` (`final` con `minProperties: 1`), `:189-195` (`security_never` opcional y vacío permitido), `:218-220` (`to` es un string libre), `:235-246`, `:38-45`.
- Reproducción: `uv tool run check-jsonschema --schemafile $SCH/scenario.v1.schema.json $ADV/s0*.json`. Los 8 pasan:
  - `s01`: escenario que declara INV-02 con `final: {power: MAIN}`, sin `security` ni `security_never`.
  - `s02`: `security_never: []`.
  - `s03`: `identity.authenticated` con payload `{pin, nfc_uid, nombre, cedula}`, y `gnss_lost` con `link: "cellular"` y `command: "engine_cut"`.
  - `s04`: `transitions` con `{dimension: security, to: "OFFLINE"}` y `{to: "INCIDNT"}`.
  - `s05`: `count: 0` junto con `kinds: ["panic","panic","tamper"]`.
  - `s06`: se inyecta `incident.created` de `source: camera` como evento de entrada.
  - `s07`: `invariants: []` y sin `context`.
  - `s08`: evento sin payload.
- Impacto:
  - Un escenario S04/S05/S06/S15/S20 puede quedar en verde sin verificar la dimensión de seguridad. INV-02 queda sin probar mientras CI pasa.
  - Los escenarios viven en el repo, y el schema no impide meter en ellos PIN, UID de NFC o datos personales (regla 5 de CLAUDE.md), ni payloads incoherentes con el contrato de eventos.
  - La inyección de eventos derivados (`incident.*`, `device.heartbeat`, `evidence.ready`) permite fabricar el resultado en vez de que lo derive el reducer.
- Corrección propuesta:
  - Validar `events[]` contra `guardian-event.v1#/$defs` con el mismo `allOf` de `if`/`then` por `event_type`.
  - Exigir `final.security`.
  - Exigir `security_never` con `minItems: 1` y `["ALERT","INCIDENT"]` cuando `invariants` contiene INV-02.
  - Usar `to` tipado por `dimension`.
  - Poner `uniqueItems` en `kinds`.
  - Prohibir `incident.*`, `evidence.ready` y `device.heartbeat` como entrada.
  - Hacer obligatorios `invariants` con `minItems` y `context`.

### ADV-0001-54: INV-02 solo se exige en el edge; la "ausencia de latido" en la nube convierte la pérdida de señal en indicio de retiro o robo
- Severidad: Alta
- Enfoque: C
- Veredicto: CONFIRMADO (contradicción documental) / PLAUSIBLE (en cuanto a impacto)
- Ubicación:
  - `MODELO_AMENAZAS.md:35` (T03): "la ausencia de latido se reporta en la nube" como control de "Retiro o desconexión del rastreador".
  - INV-02 (`METODOLOGIA.md:177`) solo se verifica con escenarios del edge.
  - ADR-0010:25 permite que la pérdida de señal "contribuya a SUSPICIOUS combinada con otra evidencia", sin definir qué evidencia cuenta ni poner límite a escalar después de SUSPICIOUS→ALERT→INCIDENT con otra señal débil.
- Reproducción:
  - Citas anteriores.
  - Además, `$ADV/e17_incident_from_gnss_loss_only.json` es un `incident.created` con `security_state: INCIDENT`, `severity: critical` y `kind: "other"`, cuya única fuente es el evento `connectivity.gnss_lost` del ejemplo válido. Pasa el schema.
- Impacto:
  - Una pérdida dual de señal, como en S06 (túnel, zona rural o jammer), deja de producir latidos. La nube, que es justo lo que ve el operador, lo presenta como "equipo retirado". Ningún test cubre esa ruta.
  - SECURITY.md:7 clasifica como crítico cualquier hallazgo que haga pasar una pérdida de señal por robo.
  - `kind: other` es un comodín que permite clasificar un incidente derivado de señal sin que nada lo detecte.
- Corrección propuesta:
  - Extender INV-02 a la nube: la ausencia de latido es solo estado de conectividad (`OFFLINE`/`unknown`), nunca tamper ni robo.
  - Definir una lista cerrada de "evidencia independiente" que excluya la que es consecuencia de la propia pérdida de señal (falta de latido, sensores `MISSING` por enlace).
  - Agregar una propiedad: ningún incidente tiene `source_event_ids` formados solo por `connectivity.*` o `device.heartbeat`, validada en el ingest de la nube.
  - Eliminar `kind: other` o exigir que venga justificado.

### ADV-0001-55: `source` no está ligado a `event_type`; la cámara (ML) o la simulación pueden emitir incidentes o pánico
- Severidad: Media
- Enfoque: C/G
- Veredicto: CONFIRMADO
- Ubicación: guardian-event.v1:79-87 y el `allOf` (sin restricción por `source`). La tabla de `PROTOCOLO_EVENTOS.md` §2 dice "Origen típico" `edge`.
- Reproducción (todos pasan): `e05_incident_from_camera.json` (`incident.created`, `source: camera`, `rule_id: R-999`), `e09_panic_from_camera.json` y `e14_heartbeat_incident_from_simulation.json`.
- Impacto:
  - Contradice INV-06 y ADR-0005: el ML solo aporta evidencia. Un adaptador comprometido puede emitir decisiones de dominio.
  - `simulation` se acepta igual que en producción, y nada en el contrato separa ambos modos (relacionado con T19).
- Corrección propuesta: dentro de cada `then`, restringir `source`; por ejemplo `incident.*`, `evidence.ready` y `device.heartbeat` solo con `edge`. Rechazar `simulation` en el ingest de producción.

### ADV-0001-56: Combinaciones incoherentes de incidente pasan el schema (INV-03 debilitada)
- Severidad: Media
- Enfoque: G/C
- Veredicto: CONFIRMADO
- Ubicación: `payload_incident`
- Reproducción:
  - `e07_incident_created_closed_normal.json`: `created` con `status: closed` y `security_state: NORMAL`.
  - `e06_incident_self_source.json`: `source_event_ids` y `causation_id` iguales al propio `event_id`, lo que crea un ciclo de causalidad.
  - Ambos pasan.
- Impacto: un incidente puede "nacer cerrado" o apuntarse a sí mismo como fuente. Eso rompe la traza de causalidad (INV-03) y permite registrar un incidente ya suprimido.
- Corrección propuesta:
  - En `incident.created`, exigir `status: open` y `security_state` en `ALERT`/`INCIDENT`.
  - Exigir `causation_id ∈ source_event_ids`.
  - Documentar y probar en el ingest que `event_id ∉ source_event_ids`; JSON Schema no puede expresarlo.

### ADV-0001-57: La validez de fechas depende de `format`, que los validadores no aplican por defecto
- Severidad: Media
- Enfoque: G
- Veredicto: CONFIRMADO
- Ubicación: `$defs/utc`. El patrón acepta mes 13, día 45 y hora 25:61:61.
- Reproducción:
  - `e10_bad_date.json` (`2026-13-45T25:61:61Z`) falla con check-jsonschema por defecto.
  - Pasa con `--disable-formats '*'`.
  - Pasa con `jsonschema.Draft202012Validator` sin `format_checker`: `uv run --no-project --with jsonschema python -I $ADV/../fmt.py $SCH/guardian-event.v1.schema.json $ADV/e10_bad_date.json` imprime `errores sin format_checker: []`.
- Impacto: en draft 2020-12, `format` es solo una anotación. Los consumidores TS (ajv sin ajv-formats) o Python sin format checker aceptan timestamps imposibles, aunque el schema se declara "fuente de verdad". Lo mismo pasa con `uuid`: el UUID nil `00000000-…` es válido según `e11_nil_uuid.json`.
- Corrección propuesta:
  - Ajustar el patrón con rangos (`(0[1-9]|1[0-2])`, etc.).
  - Documentar que el format-assertion es obligatorio en todos los validadores.
  - Agregar ejemplos inválidos de fecha imposible y de UUID nil.

### ADV-0001-58: La compatibilidad 1.x está rota hacia adelante y acepta versiones cuyo significado desconoce
- Severidad: Media
- Enfoque: G
- Veredicto: CONFIRMADO
- Ubicación:
  - `ADR-0008:10` ("cambio aditivo… El schema v1.x acepta cualquier 1.x").
  - `ADR-0011` (`device_epoch` "se agrega en una versión menor").
  - `additionalProperties: false` en el sobre (línea 6) y en todos los payloads.
- Reproducción:
  - `e12_v1_1_device_epoch.json` (`1.1` más `device_epoch`) es rechazado: "Additional properties are not allowed ('device_epoch' was unexpected)".
  - En cambio, `e13_version_huge.json` (`"1.0000000000000000000099"`) es aceptado.
- Impacto:
  - Un "campo opcional nuevo" rompe a todo receptor v1.0. PROTOCOLO §2 solo prevé la regla de despliegue para tipos nuevos, no para campos.
  - El edge también es receptor de simulación y del ESP32.
  - Un receptor 1.0 acepta cualquier `1.N` sin saber qué semántica trae.
- Corrección propuesta:
  - Documentar que los campos nuevos también exigen actualizar primero al receptor, o reservar un objeto `ext`.
  - Acotar `schema_version` a `^1\.(0|[1-9][0-9]{0,2})$`.
  - Agregar fixtures de compatibilidad hacia adelante.

### ADV-0001-59: El contrato permite autenticar solo con NFC o solo con PIN, contra T07 y el PRD
- Severidad: Media
- Enfoque: C/E
- Veredicto: CONFIRMADO
- Ubicación: guardian-event.v1:597-601 (`method` en `["nfc_pin","nfc","pin"]`). `MODELO_AMENAZAS.md:39` dice "nunca UID solo; PIN además de la tarjeta", y `PRD.md:19` lo repite.
- Reproducción: `e18_nfc_only_auth.json` (`method: "nfc"`) pasa.
- Impacto: el contrato legitima una autenticación débil, y ese evento habilita cerrar incidentes (ver ADV-0001-50) y abrir puertas sin alerta (S02).
- Corrección propuesta: dejar solo `nfc_pin` (más `operator_remote` si se agrega), o documentar en un ADR un caso de excepción.

### ADV-0001-60: Cadena de suministro del CI: acciones sin fijar a SHA, imagen sin digest y token expuesto a terceros
- Severidad: Media
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `docs-ci.yml:20,21,45,46,48,57,62`
- Reproducción:
  - Lectura del archivo: `actions/checkout@v4`, `astral-sh/setup-uv@v6`, `DavidAnson/markdownlint-cli2-action@v20` y `lycheeverse/lychee-action@v2` son tags mutables.
  - `zricethezav/gitleaks:v8.30.1` es un tag sin `@sha256`.
  - `setup-uv` va sin versión.
  - `check-jsonschema==0.39.0` está fijado, pero sus dependencias transitivas no (no hay lock ni hashes).
  - `checkout` usa `persist-credentials` por defecto, que es `true`. Así el `GITHUB_TOKEN` queda en `.git/config` y se monta en el contenedor de terceros (`-v "$PWD:/repo"`).
- Impacto: un tag re-apuntado ejecuta código arbitrario en un gate de seguridad (G14/G18), que podría desactivarse en silencio. Lo mitiga en parte que `permissions: contents: read` está bien. T21 cubre dependencias de la app, pero no el CI.
- Corrección propuesta:
  - Fijar todas las acciones a SHA con comentario de versión, e imágenes por digest.
  - Usar `persist-credentials: false`.
  - Fijar la versión de uv.
  - Agregar `timeout-minutes`.
  - Agregar a T21 el "CI/acciones".

### ADV-0001-61: Huecos en el modelo de amenazas: configuración remota, repudio y saturación de la reserva P0
- Severidad: Media
- Enfoque: E/C
- Veredicto: PLAUSIBLE
- Ubicación: `MODELO_AMENAZAS.md` §3, `ARQUITECTURA.md:30` (`ConfigurationProvider`: Nube), ADR-0010:25-28 ("reglas/condiciones configurables") y ADR-0012.
- Reproducción (cita):
  - No hay amenaza para una configuración remota maliciosa o comprometida, por ejemplo una `maintenance_window` permanente, umbrales que suprimen el ALERT de S03 o que hacen que la señal "contribuya".
  - No hay entradas de Repudio en el STRIDE: nada sobre auditoría ni firma de quién cierra un incidente o cambia la configuración.
  - Ninguna amenaza cubre agotar la reserva P0 con `identity.failed` repetidos desde el teclado, y ADR-0012 no dice qué pasa cuando esa reserva se llena.
- Impacto: la nube puede apagar decisiones de seguridad sin "decidir" (INV-06 en espíritu), y un atacante con acceso físico puede llenar la reserva antes de un pánico.
- Corrección propuesta:
  - Configuración firmada y versionada, con límites duros en el edge que la nube no pueda bajar.
  - Auditoría de cambios de configuración.
  - Sub-reserva exclusiva para `panic.pressed`.
  - Limitar la tasa de `identity.failed` y agregar sus amenazas T23-T25.

### ADV-0001-62: G14 (gitleaks) no detecta PIN, UID ni cédulas; el control de T20 está sobredeclarado
- Severidad: Baja
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `docs-ci.yml:62` (reglas por defecto, sin `.gitleaks.toml`) y `MODELO_AMENAZAS.md:52`.
- Reproducción:
  - `ls .gitleaks*` muestra que no existe.
  - Las reglas por defecto de gitleaks apuntan a llaves y tokens. `pin-in-payload.json` ("1234") y los escenarios `s03` no las disparan.
  - Los "tests que buscan PIN/UID/llaves en logs" de T20 todavía no existen.
- Impacto: la regla 5 de CLAUDE.md no tiene control automático sobre el repo.
- Corrección propuesta: crear un `.gitleaks.toml` con reglas para UID hexadecimal de 7 a 10 bytes, cédula y `pin` con lista blanca de fixtures. Marcar T20 como parcial.

### ADV-0001-63: ADR-0012 no clasifica todos los tipos de evento
- Severidad: Baja
- Enfoque: G/C
- Veredicto: CONFIRMADO
- Ubicación: tabla de ADR-0012.
- Reproducción: `ignition.changed`, `device.sensor_fault`, `camera.person_detected` y `evidence.ready` no aparecen en ninguna prioridad.
- Impacto: la retención de esos eventos queda indefinida. `evidence.ready` es metadato de incidente, así que debería ser P0.
- Corrección propuesta: completar la tabla y agregar un test de que cada valor del enum tiene prioridad asignada.

### ADV-0001-64: SECURITY.md es incompleto
- Severidad: Baja
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `SECURITY.md:3,7`
- Reproducción: dice "por un canal privado", pero no nombra ninguno (correo, GitHub Private Vulnerability Reporting). Tampoco tiene plazos de respuesta, alcance ni versiones soportadas.
- Impacto: además, la regla de criticidad omite las fugas de INV-07 y la supresión o cierre indebido de un incidente real (los falsos negativos).
- Corrección propuesta: nombrar el canal, activar GitHub PVR, fijar plazos y ampliar la lista de casos críticos.

### ADV-0001-65: Detalles menores
- Severidad: Info
- Enfoque: G/H
- Veredicto: CONFIRMADO
- Ubicación y reproducción:
  - (a) `docs/sprints/SPRINT-00.md` enlaza a `docs/revisiones/PR-0001.md`, que no existe (`git ls-files docs/revisiones` solo devuelve PLANTILLA y README). Si G23 pasa con ese enlace roto, lychee no está verificando lo que dice verificar.
  - (b) Ningún schema tiene `$id`. El `$ref` relativo del schema de escenarios solo se resuelve si `guardian-event.v1.schema.json` está al lado del archivo. Prueba en `$ADV/refonly/`: "Unresolvable: guardian-event.v1.schema.json#/$defs/security_state".
  - (c) `size_bytes` no tiene máximo (`e15` acepta 10^30) y `bbox` acepta cajas invertidas (`e16`).
  - (d) La rama `docs/sprint-0-fundacion` no sigue la convención `sprint-00` de METODOLOGIA §4.1.
- Corrección propuesta: crear PR-0001.md o retirar el enlace; agregar `$id` a ambos schemas; poner máximo a `size_bytes`; renombrar la rama.

---

### Lo que intenté sin encontrar problema
- **Cobertura del `allOf`:** los 20 valores del enum `event_type` tienen exactamente un `if`/`then`, sin duplicados (lo comprobé con un script).
- **Comandos (INV-01):** `engine.stop` es rechazado por el enum y no existe ningún tipo ni campo de comando en el sobre ni en los payloads, todos con `additionalProperties: false`. La única vía de colar un comando es el payload libre de los escenarios (ver ADV-0001-53, `s03`).
- **Ejemplos:** los 6 inválidos fallan hoy por la razón correcta (revisé el mensaje de cada uno) y los 3 válidos pasan.
- **Enlaces:** `connectivity.cellular_lost`/`gnss_lost` sí exigen `link` coherente; `connectivity.restored` acepta cualquiera de los dos, y eso es razonable.
- **Inyección en el workflow:** no hay `pull_request_target` ni `${{ }}` dentro de los `run` (solo en `concurrency`), y `permissions: contents: read` está bien.
- **gitleaks:** el modo `git` con `fetch-depth: 0` sí escanea el historial.
- **Topes:** `sequence` tiene un máximo seguro (2^53-1) y `clock_uncertainty_ms` está acotado.
- **Evidencia:** `encrypted` es `const: true`.

### Lo que no pude revisar
- No ejecuté markdownlint, lychee ni gitleaks: no están instalados y no bajé imágenes. El enlace roto de ADV-0001-65(a) queda confirmado como archivo inexistente, pero no ejecuté G23.
- No revisé a fondo ROADMAP, MVP, la plantilla de PR, CONTRIBUTING ni los ADR 0001-0006 y 0009.
- No hay código del reducer ni de la nube, así que todo lo relativo a comportamiento (INV-02/03/04/05) es de diseño y contrato, no de ejecución.
- No verifiqué que las acciones o imágenes citadas existan ni su contenido actual.
