# Modelo de amenazas: seguridad, privacidad y seguridad física

Se revisa al cerrar cada sprint (QUALITY_GATES §2). Cada amenaza tiene controles y tests; los riesgos con dueño y estado viven en [REGISTRO_RIESGOS.md](REGISTRO_RIESGOS.md).

## 1. Activos

| Activo | Por qué importa |
|---|---|
| Vida y seguridad del conductor | Lo más importante. Ninguna función del sistema puede ponerla en riesgo. |
| Vehículo y carga | Lo que el sistema ayuda a proteger |
| Integridad de eventos y del journal | Sin ella no hay evidencia confiable |
| Confidencialidad de la evidencia (video) | Datos personales del conductor y terceros |
| Credenciales de identidad (NFC, PIN) | Suplantación del conductor |
| Credenciales del dispositivo y llaves | Suplantación del dispositivo, lectura de evidencia |
| Datos de tenants en la nube | Fuga entre empresas clientes |
| Firmware y software del dispositivo | Control del equipo |
| Batería de respaldo | Riesgo de incendio o falla térmica |

## 2. Fronteras de confianza

```text
[Sensores / Teltonika / cámara] --(cableado, serial)--> [Placa de sensores ESP32] --(serial autenticado)--> [Edge: Pi]
[Edge] --(HTTPS, credencial por dispositivo)--> [Nube mock / TruckBI]
[Operador] --(navegador)--> [Nube]           [ian / técnico] --(UI simulador, API local)--> [Edge en modo simulación]
```

Todo lo que cruza una frontera se valida contra el schema y se autentica.

## 3. Amenazas y controles (STRIDE resumido)

En la columna *Tests*, "Sprint N" es un sprint del roadmap y "SNN" un escenario.

| ID | Amenaza | Categoría | Controles | Tests |
|---|---|---|---|---|
| T01 | Interferencia RF (jammer) o pérdida de cobertura | Disponibilidad | La pérdida de señal es ambigua: se reporta como conectividad degradada y se correlaciona; nunca se afirma "jammer" ni robo con esa sola señal (INV-02). Sin contra-interferencia activa (ilegal). Operación y almacenamiento offline. | S04–S06, S15, propiedades INV-02 |
| T02 | Suplantación de GNSS | Suplantación | Posición marcada con su fuente y confianza; saltos imposibles de posición o velocidad generan evento de calidad de señal (Fase 2) | Escenario de salto de posición (Fase 2) |
| T03 | Retiro o desconexión del rastreador o del equipo | Manipulación | Tamper de gabinete y detección de cable cortado **mientras el equipo tiene energía**; el evento se guarda localmente aunque no haya señal. La ausencia de latidos en la nube se muestra solo como conectividad `OFFLINE`/desconocida, **nunca** como retiro, tamper ni robo (INV-02) | Escenario S14, Sprint H2, validación de ingest en Sprint 4 |
| T04 | Oclusión de cámara | Manipulación | Detección de imagen tapada como `tamper.detected` `camera_occluded`; evidencia faltante explícita | S09, Sprint 7 |
| T05 | Corte de energía | Disponibilidad | Respaldo, eventos P0 durables, `power.main_lost` | S07, S17, F2-03 |
| T06 | Evasión de sensores (imán en sensor de puerta, puente) | Manipulación | Sensores supervisados (resistencia de fin de línea) en Fase 2; correlación entre fuentes | H2 |
| T07 | Credencial robada o clonada (tarjeta NFC) | Suplantación | Reto-respuesta criptográfico, nunca UID solo; PIN además de la tarjeta; anti-replay | Sprint 6, H4 |
| T08 | Fuerza bruta de PIN | Suplantación | argon2id, límite de intentos, bloqueo progresivo, evento `identity.failed` | Sprint 6 |
| T09 | Replay de eventos o lotes | Suplantación / Manipulación | Deduplicación por `event_id`, secuencia, ventana de tiempo, autenticación por dispositivo | S11, Sprint 4 |
| T10 | Suplantación de dispositivo hacia la nube | Suplantación | Credencial por dispositivo (llave en elemento seguro en Fase 2), `device_id` de ruta = credencial | Sprint 4, H4 |
| T11 | Cruce de tenants | Divulgación | Tenant derivado de la credencial; filtros de tenant en toda consulta; suite de cruce | F1-09 |
| T12 | Actualización comprometida | Manipulación | OTA firmado, verificación antes de instalar, rollback, anillos | H6 |
| T13 | Compromiso de cuenta en la nube | Elevación | MFA para operadores, mínimo privilegio, auditoría de accesos | TB-2/TB-3 con TruckBI |
| T14 | Uso indebido por personal interno | Divulgación | Acceso a evidencia auditado, retención, roles | Sprint 7 |
| T15 | Exfiltración de evidencia del equipo robado | Divulgación | Cifrado AES-256-GCM por clip, llave maestra en elemento seguro (Fase 2), no en el SSD | Sprint 7, H4 |
| T16 | Falsos positivos que generan reacciones peligrosas | Seguridad física | Alertas a humano, nunca acción automática; modo sombra antes de activar alertas | C1, C2 |
| T17 | Coacción del conductor | Seguridad física | Pánico silencioso; **el conductor nunca puede cerrar un incidente** (solo un operador por canal remoto firmado, ADR-0010 regla 5); posible PIN de coacción adicional (U-12); el sistema nunca hace algo que delate al conductor ante el agresor | Escenario S08 |
| T18 | Falla térmica o de batería | Seguridad física | Batería con BMS, protección, prueba térmica, gabinete adecuado | F2-04, H6 |
| T19 | API de inyección del simulador expuesta en un dispositivo real | Elevación | La API de inyección solo existe en modo simulación; test que lo verifica; build de producción sin ese módulo | Sprint 5 |
| T20 | Secretos o datos personales en el repositorio o en logs | Divulgación | gitleaks con reglas propias para PIN, UID de NFC y cédula (G14, desde Sprint 0); tests que buscan PIN y UID inyectados en eventos y logs (desde Sprint 6). Las reglas son heurísticas: mitigan, no garantizan | G14, Sprint 6 |
| T21 | Dependencia maliciosa o vulnerable | Manipulación | Archivos de bloqueo, pip-audit/osv-scanner, trivy sobre las imágenes, grype sobre su SBOM, revisión de dependencias nuevas | G16, G21, G22 |
| T22 | Agente de IA que introduce código inseguro o rutas a actuadores | Manipulación | Revisión adversarial obligatoria, INV-01 automático, solo ian fusiona | Todo PR |
| T23 | Configuración remota maliciosa o comprometida (ventana de mantenimiento permanente, umbrales que suprimen alertas) | Manipulación | Configuración firmada y versionada (`config.applied`), límites duros en el edge que la nube no puede relajar (ADR-0010 regla 7), auditoría de cambios. **Desde el PR B del Sprint 4 y hasta la configuración firmada**, el edge puede leer una configuración **sin firma de contenido** (solo la autentica el canal). Por eso `ConfigClient` no usa de ella nada más que `max_schema_version`, y solo para soltar eventos que la propia nube había retenido: una respuesta falsa puede hacer que se reintenten o que sigan retenidos, nunca relajar una regla, un umbral ni el estado (`tests/spec/`, `tests/unit/edge/test_config_client.py`) | Sprint 4, Sprint 6 |
| T24 | Repudio: negar quién cerró un incidente, abrió una ventana de mantenimiento o cambió la configuración | Repudio | Toda acción humana es un evento `incident.action` o `maintenance.*` con actor seudónimo, sesión y canal; acciones de operador firmadas; registro de auditoría con hash encadenado | Sprint 4, Sprint 6 |
| T25 | Agotar la reserva de disco P0 (por ejemplo, con miles de `identity.failed` desde el teclado) antes de un pánico | Disponibilidad | Sub-reserva exclusiva para pánico e incidentes, anidada dentro de una sub-reserva protegida para el resto de los P0; `identity.failed` y `tamper.detected` no pueden usar ninguna y se agregan sin pérdida por motivo y por ventana, con contador transaccional, lo que acota el volumen por tiempo y no por el atacante (ADR-0012); test de inundación por motivo y test de kill -9 a mitad de ventana. Implementado en el PR B del Sprint 2 (`tests/spec/test_retention_flood_spec.py`, `tests/faults/test_flood_kill9.py`); las anomalías tampoco entran a las sub-reservas | Sprint 2, Sprint 6 |
| T26 | Cadena de suministro del CI (acción o imagen re-etiquetada que desactiva un gate o roba el token) | Manipulación | Acciones fijadas por SHA, imágenes por digest, `persist-credentials: false`, permisos mínimos, revisión adversarial de cambios al CI (zona crítica). Desde el Sprint 1: `uv.lock` versionado, herramientas con versión exacta (`uvx herramienta==x.y.z`), reglas de semgrep fijadas por commit y osv-scanner verificado contra su SHA-256 publicado | Sprint 0 (docs-ci.yml), Sprint 1 (ci.yml) |
| T27 | Entrada JSON hostil en la frontera (claves duplicadas que esconden un campo, `NaN`, anidamiento que agota la pila, enteros enormes, `\n` final que pasa un patrón, sustitutos que rompen la serialización) para colar un evento o tumbar el proceso | Manipulación, Disponibilidad | Frontera JSON estricta y schema con `format` y `pattern` ECMA (ADR-0013); toda falla es `ContractViolation`; fuzzing con hypothesis en cada PR y ≥ 10 min al cierre de sprint | Sprint 1 |
| T28 | Mensajes de error o logs que copian un PIN, UID o documento recibido por error | Divulgación | Los errores de contrato solo informan ruta y regla; las claves desconocidas se muestran como `[?]` (INV-07) | Sprint 1 |
| T29 | Manipulación del journal en disco (fila editada, página corrupta, base reemplazada por un enlace simbólico, `ATTACH` de otra base, extensión de SQLite cargada) para borrar o colar un evento | Manipulación | Contra daño accidental y manipulación ingenua: digest sha256 por fila verificado en `process_inbox` y replay, cadena de hash por fila con su cabeza aparte (un borrado o una fila colada rompen la cadena) y, por dispositivo, la última secuencia aceptada tiene que seguir en el journal, el inbox o la cuarentena (borrar la cola ajustando la cabeza también se detecta), `integrity_check` al abrir, fila dañada del inbox a cuarentena sin bloquear lo demás. Rutas: ningún componente symlink, nada de `/proc`, `/sys` ni `/dev`, cabecera SQLite verificada antes de tocar permisos, enlaces duros limitados (R21) y `flock` por inodo, archivos 0600 en directorio 0700. Autorizador que niega `ATTACH`/`DETACH` (y `VACUUM INTO`), `trusted_schema=OFF`, extensiones prohibidas por la auditoría de INV-01 (ADR-0014). **Residual:** el digest y la cadena no tienen clave. Quien pueda escribir el archivo puede reescribir la cadena, y para borrar la cola sin dejar rastro le bastan tres sentencias SQL sin calcular ningún hash (borrar la fila, ajustar `journal_head` y bajar `devices.next_sequence`) más borrar la marca de agua de `<base>.writer`, o reponer un WAL viejo después de un crash. Por debajo de la marca de la última apertura o cierre limpio, un WAL viejo repuesto, una copia vieja de la base o un `DELETE` o `UPDATE` de la evidencia de P0 en `anomalies` sí se detectan (marca de agua, ADR-0014 §10), y un alias con un `.writer` vacío se rechaza. Un segundo escritor por un enlace duro choca con el `flock` por inodo (R21). Lo que queda es R22. La protección contra manipulación deliberada (MAC con clave del dispositivo) y el cifrado en reposo llegan en el Sprint 7 | Sprint 2, Sprint 7 |
| T30 | Fuente que repite secuencias o `event_id` con otro contenido para reemplazar un evento confirmado | Manipulación, Repudio | El inbox nunca sobrescribe: el conflicto se guarda completo en `anomalies` y no entra al journal; el runner lo cuenta (ADR-0014) | Sprint 2 |
| T31 | Inundación de eventos que llena la cola de ingesta o el disco | Disponibilidad | Cola acotada que rechaza sin descartar (la fuente conserva el evento), `StorageFull` explícito; presupuesto lógico con reservas anidadas, `REFUSED` explícito, anomalías solo en el espacio general y salud `degraded` (ADR-0012, ADR-0014 §11, PR B del Sprint 2) | Sprint 2 |
| T32 | Secuencias manipuladas contra el reducer: forzar `INCIDENT`/`ALERT` sin evidencia, cerrar un incidente sin operador (conductor coaccionado, `close` por canal local, la misma acción repetida), inyectar derivados (`security.state_changed`, `incident.updated`) o relajar límites por configuración; mezclar eventos de otro vehículo o tenant en el journal; inventar identificadores de sensor o ventana para hacer crecer el estado; reabrir una ventana de mantenimiento para alargarla | Manipulación, Elevación, Denegación de servicio | Lista cerrada de evidencia (la señal nunca cuenta, INV-02); tabla de transiciones con las prohibidas; solo el operador por `remote_signed` cierra (schema y dominio, ADR-0010 regla 5), y un `close` repetido no es el segundo; el reducer ignora derivados; `RuleConfig` con límites duros y sin campo para desactivar R-001; el puente del edge ignora eventos de otra identidad (ADV-0010-59); topes de estado (`STATE_COLLECTION_LIMIT`, `CLOSED_LIMIT`); reabrir una ventana no la alarga (ADV-0010-53). Residual: la firma del canal de operador llega en el Sprint 4 y la hora de las reglas la pone la fuente (R25) | Sprint 3 |
| T33 | Teléfono del conductor perdido, robado o clonado que intenta marcar el vehículo como atendido o cerrar un incidente | Suplantación, Elevación | La identidad del teléfono sola no marca el vehículo como atendido (solo NFC + PIN); el APK del conductor no tiene rutas de cierre y el edge rechaza todo `incident.action` que no llegue por el canal remoto firmado del operador (ADR-0019, ADR-0010 regla 5) | Sprint 7B |
| T34 | Enlace local falsificado o repetido entre el teléfono y el edge (pánico falso, pánico repetido, mensaje de otro vehículo) | Suplantación, Manipulación | Mensajes firmados con la llave del teléfono emparejado con ese vehículo, contador y ventana de tiempo, y la llave en el Android Keystore (ADR-0019) | Sprint 7B, H4 |
| T35 | El pánico del teléfono no llega porque el enlace local falla o el teléfono está lejos | Disponibilidad | El pánico del teléfono se suma al botón físico, que sigue disponible; la app reintenta sin revelar nada en pantalla (T17); el aviso a la nube es solo una copia (ADR-0019) | Sprint 7B, H4 |
| T36 | Abuso de la ingesta de la nube: suplantar otro dispositivo, repetir una petición firmada, subir datos con el tenant o el vehículo de otro, enumerar qué falló, inundar el endpoint, reusar un `event_id` con otro contenido o subir un incidente sostenido solo por señal | Suplantación, Manipulación, Divulgación, Denegación de servicio | Credencial Ed25519 por dispositivo y petición firmada sobre método, ruta, hora, nonce y huella del cuerpo (ADR-0018); ventana de 300 s y nonce de un solo uso por dispositivo, guardado solo tras una firma válida; tenant, vehículo y dispositivos salen de la credencial y un evento ajeno rechaza el lote entero; 401 y 403 idénticos; 413 antes de autenticar y 429 por dispositivo autenticado; idempotencia por `event_id` en el tenant con anomalía `event_id_reused`; INV-02 en la nube; las dos lecturas nuevas (`config` y `status`, PR B) pasan la misma verificación, solo sirven el dispositivo y el vehículo de la credencial y filtran también por tenant, aunque dos tenants repitan `vehicle_id`; un registro con llaves degeneradas o identificadores fuera del contrato no arranca; `source: simulation` solo con `GUARDIAN_ENV=simulation`. Residual: TLS y la llave en elemento seguro (H4) no existen en el mock (R26) | Sprint 4 (PR A y B) |
| T37 | Que el canal de salida sirva para mandar órdenes al vehículo o a TruckBI (INV-01 b y c) | Elevación | Todo lo que sale pasa por `OutboundPort`: lista permitida (`POST /v1/devices/{id}/events:batch` y, desde el PR B, las lecturas `GET /v1/devices/{id}/config` y `GET /v1/vehicles/{id}/guardian/status`) comparada sobre la ruta cruda y sin query, y lista negativa (`immobiliz`, `inmoviliz`, `engine`, `ignition`, `lock`, `command`, `actuat`, `relay`, `output`) sobre la ruta y la query, también decodificadas, antes de abrir conexión; un E2E registra lo que httpx manda al sincronizar todos los escenarios, y `tests/e2e/test_config_client_e2e.py` ejerce la lectura de la configuración; ningún programa usa todavía las dos lecturas | Sprint 4 (PR A) |

## 4. Privacidad

- Marco aplicable a evaluar con abogado (U-06): Ley 1581 de 2012 de protección de datos personales y sus decretos reglamentarios, y consideraciones laborales sobre monitoreo de trabajadores.
- Solo clips de incidente, nunca grabación continua.
- Sin identificación facial ni biometría en el MVP.
- `driver_ref` es un seudónimo; la relación con la persona real vive en la nube con acceso restringido.
- Retención configurable por tenant; borrado verificable.
- Consentimiento informado firmado antes del piloto.

## 5. Seguridad física (safety)

- Sin actuación sobre el vehículo (ADR-0007, INV-01).
- Ninguna puerta queda bloqueada contra la salida; nada detiene un vehículo en movimiento.
- Ninguna señal del vehículo va directo a GPIO de 3,3 V; protecciones contra transitorios para el sistema eléctrico del camión (12 V o 24 V, U-05).
- Protocolo de emergencia del conductor explícito; escalamiento a operador humano; el sistema no afirma integración con la policía.
- Se detiene el lanzamiento ante cualquier riesgo de seguridad física crítico sin mitigar.
