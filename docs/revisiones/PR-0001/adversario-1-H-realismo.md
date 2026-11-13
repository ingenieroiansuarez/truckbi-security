<!-- Salida literal del agente adversario, sin editar. Generada el 2026-11-13 sobre el commit 71120ed. Las rutas /tmp/... son del entorno de revisión y no están en el repo. -->

# Revisión adversarial: rama docs/sprint-0-fundacion (`git diff main..HEAD`, 1 commit 71120ed)

Enfoques: H (documentación) y realismo/completitud del roadmap y la metodología. No modifiqué ningún archivo del repo. Los fixtures de ataque están en `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/adv/`.

**Resumen:** 7 Altas, 13 Medias, 5 Bajas y 1 Info. Las Altas no se pueden dejar sin *Verificado* o *Aceptado como riesgo (ian)* (PRUEBAS_ADVERSARIALES §6). Las peores son estas cuatro:
- La invariante INV-01 no protege contra mandar órdenes al Teltonika (ADV-01).
- La invariante INV-02 deja pasar ALERT con solo pérdida de señal (ADV-02).
- Un incidente puede cerrarse bajo coacción (ADV-03).
- El proceso deja que el autor controle su propia revisión (ADV-06).

---

### ADV-0001-01: INV-01 no cubre órdenes al Teltonika ni llamadas a la inmovilización de TruckBI
- Severidad: Alta
- Enfoque: H / C
- Veredicto: CONFIRMADO
- Ubicación: METODOLOGIA.md:176; MVP_Y_FASES.md (reglas, punto 1); CLAUDE.md:13; ADR-0007:15-16; ROADMAP.md:281
- Reproducción:
  - CLAUDE.md:13 prohíbe "…ni escrituras CAN/J1939, **ni órdenes al Teltonika**".
  - ADR-0007:15-16 prohíbe además "órdenes al Teltonika" y dice "Guardian no llama funciones de inmovilización existentes en TruckBI".
  - Pero la invariante con test automático, METODOLOGIA.md:176, solo lista "corte de motor, inhibición de arranque, bloqueo de puertas, interferencia RF, escritura CAN/J1939". Su verificación es "import-linter + búsqueda de símbolos prohibidos" y no menciona órdenes al rastreador ni llamadas salientes a TruckBI.
  - ROADMAP.md:281 (H5) solo dice "ninguna orden al rastreador", sin test.
  - AUDITORIA_TRUCKBI.md:13 confirma que existe una "función de inmovilización por GPS".
- Impacto: las dos rutas de actuación más realistas quedan fuera del gate G13 y de la checklist del PR:
  - el adaptador del Teltonika (T3/H5) podría mandar comandos por el mismo enlace por el que lee;
  - el `TruckBIAdapter` (T3) podría llamar al endpoint de inmovilización.
- Corrección propuesta:
  - Ampliar el texto de INV-01 a "órdenes al Teltonika y llamadas a funciones de inmovilización de terceros".
  - Añadir dos tests: una allowlist de comandos del adaptador Teltonika, que solo acepte el ACK de lectura, y una lista negativa de rutas/hosts para el adaptador de nube.
  - Alinear la regla 1 de MVP_Y_FASES.

### ADV-0001-02: el test de INV-02 es más débil que la especificación y deja pasar ALERT por pérdida de señal
- Severidad: Alta
- Enfoque: H / C
- Veredicto: CONFIRMADO
- Ubicación: METODOLOGIA.md:177; ADR-0010:25; ROADMAP.md:105; ESCENARIOS.md S04–S06; scenarios/S06_dual_signal_loss_not_theft.json
- Reproducción:
  - INV-02 (METODOLOGIA.md:177) solo prohíbe "un robo confirmado ni estado `INCIDENT`".
  - ADR-0010:25 dice "nunca lleva sola a `ALERT` ni a `INCIDENT`".
  - El property test del Sprint 3 (ROADMAP.md:105) solo comprueba "nunca llega a `INCIDENT`".
  - "Sin otra evidencia" no está definido en ningún documento.
  - S06 no afirma `final.security`: `"final": { "connectivity": "OFFLINE", "power": "MAIN" }`. Así, terminar en SUSPICIOUS o RECOVERY pasa, aunque ADR-0010 solo permite SUSPICIOUS "combinada con otra evidencia".
- Impacto: un reducer que pasa a ALERT (alerta al operador, la falsa alarma de robo del riesgo R02) con solo pérdida de señal pasa INV-02 y el property test con secuencias aleatorias. Solo lo atraparían los 5 escenarios fijos.
- Corrección propuesta:
  - Que INV-02 y el property test prohíban ALERT e INCIDENT.
  - Definir qué tipos de evento cuentan como "otra evidencia".
  - Que S04–S06 afirmen `final.security: NORMAL`.

### ADV-0001-03: un incidente se puede cerrar bajo coacción, y el "operador" depende de la nube
- Severidad: Alta
- Enfoque: H / C
- Veredicto: CONFIRMADO (contradicción documental)
- Ubicación: ADR-0010:28; METODOLOGIA.md:181 (INV-06); INCOGNITAS U-12; PROTOCOLO_EVENTOS.md §2 y §4; ESCENARIOS S08
- Reproducción:
  - ADR-0010:28: "Salida de `INCIDENT`: solo por acción humana autenticada (operador o conductor con credencial válida, **no bajo coacción**)".
  - No hay forma de detectar la coacción: el PIN de coacción sigue sin decidirse (U-12: "Abierta").
  - El "operador" actúa desde la nube. Eso choca con INV-06: "Ninguna decisión de seguridad depende de la nube".
  - La API (PROTOCOLO §4) no tiene ningún canal nube→edge para cerrar o reconocer un incidente. Tampoco hay tipo de evento de acción del operador: el enum cerrado del schema no lo incluye.
- Impacto: en el caso de uso central (robo con coacción), el agresor obliga al conductor a autenticarse y cerrar el incidente de pánico (S08). La regla "no bajo coacción" no se puede implementar ni probar.
- Corrección propuesta:
  - Que un incidente P0 de pánico no se cierre desde el edge con la credencial del conductor. Solo el operador debe poder cerrarlo, por un canal autenticado y definido en un ADR, y el edge debe seguir reportándolo aunque se cierre localmente.
  - Bloquear S08 hasta resolver U-12.

### ADV-0001-04: los enfoques adversariales del roadmap contradicen el mínimo del protocolo
- Severidad: Alta
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: PRUEBAS_ADVERSARIALES.md:25; METODOLOGIA.md §3.2; ROADMAP.md:11 y líneas Adv
- Reproducción:
  - PRUEBAS:25: "Cada PR con código recibe como mínimo los enfoques **A, B y C**".
  - ROADMAP:11: "'Adv' indica los enfoques adversariales mínimos".
  - Sprints con código sin A, B o C:
    - Sprint 2 (:92) A, B, D, sin C
    - Sprint 4 (:116) A, D, E, F, G, sin B ni C
    - Sprint 5 (:128) sin C
    - Sprint 6 (:140) sin B
    - Sprint 7 (:152) sin B ni C
    - Sprint 8 (:164) sin B
    - Sprint 9 (:176) D, E, G, sin A, B ni C
    - Sprint 10 (:188) sin A
    - H1 (:240) D, F
    - H2 (:252) sin B ni C
    - H3 (:262) C, D
    - H4 (:271) sin B ni C
  - METODOLOGIA §3.2 marca como zona crítica (dos adversarios) "La propia metodología" y `packages/domain`, pero Sprint 0 (:60) y Sprint 1 (:80, que crea el reloj de `packages/domain`) no piden dos.
  - "Cualquier cosa que toque límites de hardware (Fase 2+)" también es zona crítica, pero H1, H2 y H3 no piden dos.
  - Sprint 0 entrega el schema v1 y no incluye el enfoque G (contratos).
- Impacto: un autor que sigue el roadmap ("el sprint activo manda") se salta legítimamente la revisión de calidad de tests (B) e invariantes (C) en sprints críticos, como la ingesta (Sprint 4) y el cifrado (Sprint 7).
- Corrección propuesta: que cada línea Adv sea "A, B, C + …", con "dos adversarios" donde §3.2 lo exige, y añadir G al Sprint 0.

### ADV-0001-05: faltan seguridad, carga, E2E o adversarial en sprints, y la metodología recorta el requisito del dueño
- Severidad: Alta
- Enfoque: completitud
- Veredicto: CONFIRMADO
- Ubicación: METODOLOGIA.md:11; ROADMAP.md:10, 193-198, 226-232, 276-292, 295-327
- Reproducción:
  - El dueño pidió seguridad y carga en **todos** los sprints. METODOLOGIA:11 lo recorta a "Todo sprint **que entrega código**…", y ROADMAP:10 hace lo mismo.
  - Sprints que entregan código pero no tienen la línea:
    - Sprint 11 (corrige hallazgos): sin Adv.
    - H3: sin Unitarios ni Integración.
    - H4 (adaptador NFC, KeyStore con elemento seguro, cámara): sin Unitarios, Integración ni E2E.
    - H5 ("adaptador de solo lectura"): sin tests ni Carga.
    - H6 (OTA firmado, superficie T12): sin línea de Seguridad.
    - C2 ("ajuste de reglas… cada cambio por PR", es decir, código del dominio, zona crítica): sin Adv, Seguridad ni Carga.
    - C3 (OTA por anillos): igual que C2.
  - H0 y C0, C1, C4 y C5 no tienen ninguna línea de seguridad ni de carga.
- Impacto: el roadmap no cumple el requisito explícito del dueño ("tests de seguridad y de carga en todos los sprints"). Además, los cambios de reglas en el camión real (C2) quedan sin revisión adversarial.
- Corrección propuesta:
  - Que METODOLOGIA:11 diga "todos los sprints". Donde no haya código, que la exención sea explícita y la apruebe ian.
  - Completar las líneas Unitarios/Integración/E2E/Adv/Seguridad/Carga en Sprint 11, H0–H6 y C0–C5.

### ADV-0001-06: el proceso deja que el autor controle su propia revisión
- Severidad: Alta
- Enfoque: H (proceso, zona crítica §3.2)
- Veredicto: CONFIRMADO
- Ubicación: CLAUDE.md:25; PRUEBAS_ADVERSARIALES.md:12, 44, 47; PROMPT_ADVERSARIO.md:19-24 y 57; METODOLOGIA.md:58; .github/pull_request_template.md
- Reproducción:
  - CLAUDE.md:25 hace que el **autor** lance a los adversarios y que "Registr[e] hallazgos en `docs/revisiones/PR-NNNN.md`".
  - El autor también rellena `<lista>` de documentos, `Zona` y `Enfoque` en el prompt (PROMPT_ADVERSARIO:19-24), así que define el alcance del ataque.
  - PRUEBAS:44 dice que "los tests rojos **válidos** se incorporan", sin decir quién decide la validez.
  - El estado "Rechazado (con razón)" no tiene dueño asignado.
  - El verificador puede ser el mismo adversario ("si es posible, distinto", PRUEBAS:12), y recibe la lista que redacta el autor (PROMPT_ADVERSARIO:57).
  - Los tests de especificación son "cuando aplique" (METODOLOGIA:58), y lo decide el autor.
  - La plantilla de PR tiene "Adversarios y enfoques:" en texto libre y no exige adjuntar la salida literal del adversario.
- Impacto: el autor puede acotar la zona, omitir o rebajar hallazgos al transcribirlos, marcar "Rechazado" o declarar inválido un test rojo. Es exactamente la autovalidación que el dueño pidió evitar.
- Corrección propuesta:
  - Adjuntar la salida literal de cada adversario y de cada verificador sin editar (artefacto o commit propio).
  - Que la zona y los enfoques los derive el roadmap o el coordinador, no el autor.
  - Que "Rechazado" y "test inválido" solo los pueda marcar ian.
  - Que el verificador sea obligatoriamente distinto del adversario.

### ADV-0001-07: el criterio F1-06 (P5, soak de 8 h) no se puede cumplir en la "máquina de referencia", y esa máquina está mal descrita
- Severidad: Alta
- Enfoque: realismo
- Veredicto: PLAUSIBLE (se apoya en límites publicados de GitHub; no lo reproduje aquí)
- Ubicación: QUALITY_GATES.md:5, 29, 55; MVP_Y_FASES.md:53
- Reproducción:
  - F1-06 exige "P1, P2, P4 y P5 en verde **en la máquina de referencia**". QUALITY_GATES:5 la define como "runner `ubuntu-latest` de GitHub, 4 vCPU".
  - P5 dura "8 h" (:55). Los runners alojados de GitHub cortan un job a las 6 h.
  - El repo es privado (QUALITY_GATES §5), y para repos privados el runner estándar `ubuntu-latest` tiene 2 vCPU, no 4.
  - G19 (:29) falla con "regresión > 10 % en p95", y en runners compartidos la variación suele superar ese margen.
  - P4 corre k6 (250 dispositivos) y mock-cloud en el mismo runner.
- Impacto: un criterio de salida de Fase 1 es imposible tal como está escrito. Las líneas base se medirían en otra máquina distinta de la descrita, y G19 dará fallos intermitentes que presionan a repetir corridas o a aflojar el umbral.
- Corrección propuesta:
  - Definir una máquina de referencia real (runner propio o máquina de ian) con especificaciones fijas.
  - Correr P5 fuera de los runners alojados.
  - Usar un umbral de regresión con varias repeticiones e intervalo de confianza.

### ADV-0001-08: sprints que dependen de trabajo de sprints posteriores
- Severidad: Media
- Enfoque: realismo / H
- Veredicto: CONFIRMADO
- Ubicación: ROADMAP.md:79 (E2E del Sprint 1), :91 (E2E del Sprint 2), :100, :103, :127; ESCENARIOS.md:17, 19, 23-25, 27-28
- Reproducción:
  - El Sprint 3 entrega "escenarios S01–S10 en verde" (:100, :103), pero ESCENARIOS asigna S08 al Sprint 6 y S09 al Sprint 7.
  - El Sprint 5 corre "S01, S03, S06 y S08 desde la UI" (:127) antes de que el Sprint 6 entregue S08.
  - S11 y S12 (Sprint 2) esperan "Mismo estado final" y "estado igual al de replay", pero el reducer llega en el Sprint 3.
  - `guardian scenario run S01` (Sprint 1) exige `expect.final` sin reducer, y S01 es del Sprint 3.
  - S03 y S07 (Sprint 3) esperan incidentes, pero el servicio de incidentes llega en el Sprint 4.
- Impacto: las salidas de esos sprints no se pueden cumplir, o se cumplen con escenarios vacíos o a medias.
- Corrección propuesta: reasignar los escenarios por dependencia, o definir expectativas parciales por sprint.

### ADV-0001-09: compuertas que exigen desde el Sprint 1 cosas que llegan después
- Severidad: Media
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: QUALITY_GATES.md:18, 23, 39-40; METODOLOGIA.md:172 y §5; ROADMAP.md:70, 75
- Reproducción:
  - G13 "INV-01..07 | 100 % pasan | Sprint 1" y METODOLOGIA:172 "se implementan desde el Sprint 1".
  - Pero el Sprint 1 solo implementa "INV-01 e INV-06; test de schema INV-07" (ROADMAP:75). INV-02/03/04 llegan en el Sprint 3 e INV-05 en el Sprint 4.
  - El cierre de sprint exige "Mutación completa" y "Perfiles P1–P4" (:39-40) en todos los sprints, aunque G08, P1 y P2 empiezan en el Sprint 2 y P3 y P4 en el Sprint 4.
  - La DoD §5 exige mutación, L4 y L7 en todo cambio, así que el Sprint 1 no puede cumplirla.
- Impacto: o se marca a mano "INV-01 a INV-07 en verde" en PRs donde eso no existe, o el Sprint 1 no puede cerrar.
- Corrección propuesta: una tabla de "desde" por invariante y por perfil, y que el cierre de sprint diga "los vigentes según la columna Desde".

### ADV-0001-10: enlace roto a un registro adversarial que no existe; G23 debería fallar
- Severidad: Media
- Enfoque: H
- Veredicto: CONFIRMADO (el archivo no existe); que el CI falle es PLAUSIBLE, porque no pude ejecutar lychee (descarga denegada, sin Docker)
- Ubicación: docs/sprints/SPRINT-00.md:27
- Reproducción:
  - `ls docs/revisiones` muestra solo `PLANTILLA.md` y `README.md`.
  - Mi verificador de enlaces imprime `MISSING docs/sprints/SPRINT-00.md ../revisiones/PR-0001.md`.
  - El workflow corre `lychee --offline --include-fragments … fail: true`.
- Impacto: el CI de documentación quedaría rojo, y el informe del sprint remite a una revisión que no existe.
- Corrección propuesta: crear `docs/revisiones/PR-0001.md` con esta revisión antes de pedir el merge.

### ADV-0001-11: el schema no puede impedir un PIN o un UID de NFC crudo en un valor (INV-07)
- Severidad: Media
- Enfoque: H / C
- Veredicto: CONFIRMADO
- Ubicación: METODOLOGIA.md:182; PROTOCOLO_EVENTOS.md:26; schema `$defs.id`
- Reproducción: `adv/ev_raw_uid_in_driver_ref.json` (`driver_ref: "04a1b2c3d4e5f6"`) y `adv/ev_pin_in_driver_ref.json` (`"pin-4821"`) devuelven "ok -- validation done" con check-jsonschema 0.39.0.
- Impacto:
  - PROTOCOLO:26 dice que `additionalProperties: false` evita "que un campo así no pase", pero solo bloquea nombres de campo, no valores.
  - INV-07 se apoya en "Validación de schema", que no lo garantiza.
- Corrección propuesta:
  - Que INV-07 diga explícitamente que el schema solo cubre los nombres de campo.
  - Definir `driver_ref` como un HMAC con prefijo fijo (por ejemplo `drv-` + 32 hex).
  - Exigir un property test que inyecte UID y PIN conocidos y busque sus valores en eventos y logs.

### ADV-0001-12: el schema de escenarios no valida payloads ni estados, y el de eventos acepta eventos derivados desde fuentes externas
- Severidad: Media
- Enfoque: H / G
- Veredicto: CONFIRMADO
- Ubicación: scenario.v1.schema.json:130-132 y 218-220; guardian-event.v1 (`source` sin ligar a `event_type`); QUALITY_GATES G18
- Reproducción, todos devuelven "ok":
  - `adv/sc_pin_and_bogus_state.json`: `identity.failed` con `"pin":"1234"` y transición `"to":"BANANA"`.
  - `adv/sc_inject_incident_event.json`: un escenario inyecta `incident.updated` con `payload: {}`.
  - `adv/ev_incident_closed_from_sensor_board.json`: `incident.updated` `status: closed` con `source: sensor_board`.
- Impacto:
  - G18 ("fixtures validan contra su schema") da una falsa garantía.
  - Un ESP32 suplantado o la API de inyección del simulador podrían emitir `incident.*` o `evidence.ready` y cerrar incidentes, en contra de ADR-0010 ("El sistema nunca cierra un incidente solo").
  - Un escenario puede fabricar un incidente con `source_event_ids` falsos, saltándose INV-03.
- Corrección propuesta:
  - En el schema de escenarios, que el payload use `$ref` al tipo correspondiente (con if/then) y que `to` sea un enum.
  - En el schema de eventos, que `incident.*`, `evidence.ready` y `device.heartbeat` exijan `source: edge`.
  - Documentar que los adaptadores de entrada rechazan los tipos derivados.

### ADV-0001-13: el contrato no puede representar mantenimiento autorizado, auditoría ni acciones del operador
- Severidad: Media
- Enfoque: H / G
- Veredicto: CONFIRMADO
- Ubicación: enum `event_type` del schema; ESCENARIOS S19; ADR-0012:17; ADR-0010:28
- Reproducción:
  - El enum cerrado de 20 tipos no tiene ventana de mantenimiento, registro de auditoría, cambio de estado de seguridad ni acción del operador.
  - ADR-0012:17 pone "cambios de estado de seguridad, auditoría" como P0.
  - S19 exige "Ventana de mantenimiento autorizada… auditado", pero solo existe como `context.maintenance_window: true` del escenario.
- Impacto: S19 y la salida de INCIDENT no se pueden implementar con eventos reales. Agregarlos más adelante cae en el problema de compatibilidad de ADV-14.
- Corrección propuesta: añadir esos tipos en la v1.0 antes de congelar el contrato.

### ADV-0001-14: la "compatibilidad" de versión menor de ADR-0008 es falsa, y con `rejected` sin reintento se pierden eventos
- Severidad: Media
- Enfoque: G / H
- Veredicto: CONFIRMADO
- Ubicación: ADR-0008:10; PROTOCOLO_EVENTOS.md:49, 57
- Reproducción:
  - `adv/ev_v1_1_additive_field.json` (`schema_version 1.1` con un campo opcional nuevo) da "Additional properties are not allowed ('duress' was unexpected)".
  - ADR-0008:10 dice "campo opcional nuevo… sube la versión menor. El schema v1.x acepta cualquier `1.x`".
  - PROTOCOLO:57: "`rejected`… nunca se reintenta".
- Impacto: si el edge se actualiza antes que el receptor (TruckBI, flota por anillos), la nube rechaza eventos confirmados en el edge y no se reintentan. Es pérdida de eventos confirmados, que la tabla de severidad clasifica como Crítica.
- Corrección propuesta:
  - Que ADR-0008 diga que una versión menor no es compatible hacia atrás para receptores viejos.
  - Que el edge negocie la versión aceptada (por ejemplo vía `/config`).
  - Que un `rejected` por versión desconocida se reintente después de actualizar el receptor.

### ADV-0001-15: umbrales definidos con la propia medición, y referencias de umbral equivocadas
- Severidad: Media
- Enfoque: realismo
- Veredicto: CONFIRMADO
- Ubicación: QUALITY_GATES.md:3, 5; ROADMAP.md:94, 242; MVP_Y_FASES.md:100, 102
- Reproducción:
  - QUALITY_GATES:3: "bajarlos requiere PR propio con dos adversarios".
  - Pero ROADMAP:94 dice "se fijan los umbrales definitivos de P1 con esta medición", y F2-02 usa "umbrales de Pi definidos en el Sprint H1", que mide la misma Pi (ROADMAP:242).
  - F2-04 exige no romper "los umbrales de P1", que son de la máquina de CI, no de la Pi (P6).
- Impacto: los criterios de rendimiento de fase se cumplen por definición. Un umbral definitivo más laxo que el provisional se cuela sin el control de "bajar umbral".
- Corrección propuesta:
  - Que fijar un umbral definitivo más laxo que el provisional cuente como bajarlo.
  - Fijar los umbrales de P6 antes de medir, a partir de los requisitos (NFR).
  - Que F2-04 remita a P6.

### ADV-0001-16: 100 % de cobertura de líneas solo con L1 "sin E/S" obliga a mockear los adaptadores
- Severidad: Media
- Enfoque: realismo
- Veredicto: CONFIRMADO (contradicción textual)
- Ubicación: METODOLOGIA.md:21, 33, 35; QUALITY_GATES G06; PRUEBAS §3 B
- Reproducción:
  - L1 se define "sin E/S" (:21).
  - La cobertura se mide "**solo con tests L1**" (:35) y G06 exige 100 % en "código de producción", que incluye los adaptadores SQLite, FastAPI y de video.
  - PRUEBAS B ataca justamente los "mocks que esconden el comportamiento".
- Impacto: cumplir G06 en los adaptadores obliga a mockear sqlite3 y el sistema de archivos con tests frágiles y engañosos. Si no, G06 es inalcanzable.
- Corrección propuesta: medir la cobertura de los adaptadores con L1 + L2, o permitir en L1 E/S local efímera (SQLite en memoria, tmpdir).

### ADV-0001-17: los IDs se confunden: Sxx es a la vez sprint y escenario, y Tx es a la vez paso de la línea T y amenaza
- Severidad: Media
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: ROADMAP.md (vista general "S0…S11"), ADR-0001:22, ADR-0003:22, ADR-0005:22, PRD NFR-05/06, MODELO_AMENAZAS T04/T07/T09/T13, INCOGNITAS U-12
- Reproducción:
  - MODELO_AMENAZAS T09 tiene en la misma celda "S11, S4": escenario S11 y Sprint 4.
  - ADR-0005:22 dice "escenario de S10 donde una detección sola no cambia el veredicto", pero el escenario S10 es "Sensor de puerta pegado".
  - PRD NFR-06 dice "S4, S7", y el escenario S04 es pérdida de celular.
  - T13 dice "T2/T3 con TruckBI" (pasos de la línea T) en una tabla donde T02 y T03 son amenazas.
- Impacto: la trazabilidad de verificación es ambigua, y un especificador puede probar el escenario equivocado.
- Corrección propuesta: usar "Sprint N" o "SP-NN" para sprints y "TB-n" para la línea T, y dejar Sxx solo para escenarios.

### ADV-0001-18: verificaciones prometidas sin dueño en ningún sprint ni compuerta
- Severidad: Media
- Enfoque: completitud
- Veredicto: CONFIRMADO
- Ubicación: ADR-0012:27; ADR-0005:22 y ROADMAP.md:187 (E2E del Sprint 10); MODELO_AMENAZAS T03; MVP_Y_FASES F3-02
- Reproducción:
  - ADR-0012 promete "un test de 30 días simulados al cierre de Fase 1", pero no está en F1-01..15, ni en el Sprint 11, ni en QUALITY_GATES.
  - La prueba de que el ML no decide (ADR-0005, INV-06) solo existe en el Sprint 10, "no bloquea la salida", y no está en S01–S20. El test de arquitectura de INV-06 no impide una regla que use `camera.person_detected` como único disparador.
  - T03 promete que "la ausencia de latido se reporta en la nube", pero ningún sprint lo entrega. Aun así F3-02 se mide "por latidos", y ADR-0012 compacta los latidos (P2) cuando falta disco.
- Impacto: invariantes y criterios de salida sin un test que los respalde.
- Corrección propuesta:
  - Agregar el test de 30 días a F1-04/F1-05.
  - Agregar un escenario numerado de detección de persona como solo evidencia, que bloquee la salida de Fase 1.
  - Entregar el monitor de latidos en mock-cloud (Sprint 4) y excluir los latidos de la compactación, o medir F3-02 de otra forma.

### ADV-0001-19: requisitos de entrada de fase que solo se cumplen con trabajo de esa misma fase
- Severidad: Media
- Enfoque: realismo
- Veredicto: CONFIRMADO
- Ubicación: MVP_Y_FASES.md:75-76, 125; ROADMAP.md H0, H5, C0
- Reproducción:
  - Para entrar a la Fase 2 hace falta "BOM de banco aprobada… y hardware comprado", pero eso es el entregable de H0, un sprint de la Fase 2.
  - Hace falta "Modelo exacto del Teltonika identificado (U-02)", pero eso lo resuelve H5.
  - Para entrar a la Fase 3 hace falta "Procedimiento de instalación… probado en banco", que es entregable de C0 (Fase 3).
- Impacto: un orden circular. O no se puede entrar a la fase, o los requisitos de entrada se ignoran.
- Corrección propuesta: mover H0 y C0 a "preparación" fuera de la fase, o convertir esos requisitos en criterios de salida de H0 y C0.

### ADV-0001-20: la exención de carga del Sprint 0 aparece como "aprobada" y como "solicitada"
- Severidad: Media
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: ROADMAP.md:62; SPRINT-00.md:23; METODOLOGIA.md:3
- Reproducción: ROADMAP:62 dice "Exención aprobada en el PR del sprint"; SPRINT-00:23 dice "Exención solicitada en el PR". METODOLOGIA:3 exige que ian la apruebe de forma explícita, y esa aprobación todavía no existe.
- Impacto: el roadmap da por hecha una aprobación de ian que no ha ocurrido.
- Corrección propuesta: escribir "solicitada" en los dos documentos y dejar que ian la apruebe en el PR.

### ADV-0001-21: el control de `main` "por proceso" no tiene mecanismo
- Severidad: Media
- Enfoque: H / E
- Veredicto: CONFIRMADO
- Ubicación: QUALITY_GATES.md:75; .github/workflows/docs-ci.yml; .github/CODEOWNERS
- Reproducción:
  - QUALITY_GATES:75 dice que un push directo "se reporta como hallazgo de proceso", pero docs-ci.yml solo repite G14, G18 y G23 en `push: main`. Ningún job detecta pushes que no vengan de un PR.
  - Sin protección de rama, CODEOWNERS no obliga a nada.
  - Las actions están fijadas por tag mutable (`@v4`, `@v6`, `@v20`, `@v2`), no por SHA.
- Impacto: "Solo ian fusiona" depende de que el agente se porte bien, que es justo la autovalidación que se quiere evitar. Además hay riesgo de cadena de suministro en el CI (T21).
- Corrección propuesta:
  - Un job en `push: main` que falle si el commit no está asociado a un PR fusionado por ian (`gh api commits/{sha}/pulls`).
  - Fijar las actions por SHA.

### ADV-0001-22: la rama y el commit no siguen la convención que el mismo PR define
- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: METODOLOGIA.md:87 y §4.2
- Reproducción:
  - La rama es `docs/sprint-0-fundacion`, pero la convención es `sprint-<NN>` y su propio ejemplo es "`docs/sprint-00-fundacion`".
  - `git log -1` muestra un commit sin cuerpo ("qué y por qué") y sin `Refs: #<issue>`. El asunto tiene 76 caracteres.
- Corrección propuesta: renombrar la rama y escribir el título y el cuerpo del PR, que se usan en el squash, conforme a §4.2.

### ADV-0001-23: el conteo E2E de actuadores de INV-01 nunca puede fallar
- Severidad: Baja
- Enfoque: B
- Veredicto: PLAUSIBLE
- Ubicación: METODOLOGIA.md:176; scenario schema `vehicle_actuator_commands: const 0`
- Reproducción: como no existe ningún puerto de actuación, no hay nada que el runner pueda contar. La aserción "0 comandos" pasa siempre.
- Impacto: da una falsa sensación de que hay dos capas de defensa.
- Corrección propuesta: que el conteo instrumente las salidas reales (sockets, serial, llamadas HTTP salientes) y compruebe que ninguna es de actuación.

### ADV-0001-24: el CI de ejemplos inválidos acepta cualquier error como "rechazado"
- Severidad: Baja
- Enfoque: B
- Veredicto: CONFIRMADO (por lectura)
- Ubicación: docs-ci.yml:28-39
- Reproducción: el bucle trata cualquier código de salida distinto de 0 como rechazo, sea JSON mal formado, un fallo de uvx o un error distinto del buscado. Hoy los 6 fallan por el motivo correcto (lo verifiqué), pero nada lo garantiza en el futuro.
- Corrección propuesta: guardar el mensaje de error esperado junto a cada ejemplo y compararlo (por ejemplo con `--output-format json`).

### ADV-0001-25: los ADRs no siguen su propia plantilla, y su flujo de estados obliga a editarlos
- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: adr/PLANTILLA.md:6; adr/README.md:3, 5
- Reproducción:
  - La plantilla exige la línea "Revisión adversarial", y ninguna de las ADRs 0001–0012 la tiene.
  - Las ADRs "pasan a Aceptado" al fusionarse, pero "Una ADR aceptada no se edita". Cambiar el estado requiere justamente editarla.
- Corrección propuesta: aceptarlas en este mismo PR una vez que ian apruebe, o aclarar que cambiar el campo Estado no cuenta como edición.

### ADV-0001-26: "toda función" quedó reducida a casos de uso, puertos y adaptadores
- Severidad: Info
- Enfoque: completitud
- Veredicto: PLAUSIBLE (es una interpretación; decide ian)
- Ubicación: METODOLOGIA.md:41
- Reproducción: el dueño pidió "toda función que funcione con test de integración"; el documento lo reduce a "caso de uso público…, puerto… adaptador".
- Corrección propuesta: que ian confirme esa interpretación por escrito.

---

## Lo que intenté sin encontrar problema
- Corrí la validación de contratos igual que el CI (check-jsonschema 0.39.0): metaschema ok, 3 ejemplos válidos ok, S06 ok, y los 6 inválidos rechazados cada uno por el motivo que dice su nombre. Coincide con lo que afirma SPRINT-00.
- markdownlint-cli2 0.24.1: 0 issues en 40 archivos.
- Enlaces relativos y anclas, incluida `#51-definición-de-hecho-de-un-sprint`: todos resuelven salvo PR-0001.md.
- Las referencias U-01..U-15 existen y son coherentes. Las ADR-0001..0012 existen. F1-01..15, F2-01..12 y F3-01..10 están completos y los citan bien ROADMAP, PRD y REGISTRO_RIESGOS. Los G01..G23 citados existen. R01..R14 son coherentes.
- La lista de escenarios de INV-02 (S04, S05, S06, S15, S20) coincide entre METODOLOGIA, MVP, REGISTRO_RIESGOS y ESCENARIOS.
- El enum de `event_type` coincide entre PROTOCOLO, el schema de eventos y el schema de escenarios. La regla de `link` según el tipo de conectividad está implementada.
- No encontré secretos ni datos personales en los ejemplos.
- La tabla de handoff (C01–C18) es coherente con el schema.

## Lo que no pude revisar
- lychee y gitleaks no se ejecutaron: no hay daemon de Docker y la descarga del binario de lychee fue denegada. Que G23 falle por PR-0001.md y que el job de gitleaks funcione dentro del contenedor (posible error de git "dubious ownership") quedan sin confirmar.
- Los límites de los runners de GitHub (6 h por job; 2 vCPU en repos privados) no los consulté en línea en esta sesión. Por eso ADV-07 queda PLAUSIBLE.
- No revisé el enfoque C a fondo sobre la parte de hardware (HARDWARE.md) más allá de las contradicciones de documentación.
