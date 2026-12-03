# MVP y fases del proyecto

El proyecto avanza en tres fases. **No se pasa a la siguiente fase sin cumplir todos los criterios de salida de la actual y sin la firma de ian.** Cada criterio es medible y tiene una forma concreta de demostrarse.

| Fase | Nombre | Resultado | Dónde corre |
|---|---|---|---|
| **1** | **MVP de software** | Todo el sistema funcionando en simulación, con nube mock | Windows + WSL2 + Docker, y CI |
| **2** | **Del software al hardware** | El mismo software sobre el computador de borde con sensores reales, en banco | Banco de pruebas (mesa de laboratorio) |
| **3** | **Del hardware al camión** | Instalación en camiones reales y piloto de 2 a 5 vehículos | Camiones Kenworth/Peterbilt en Colombia |

La regla de diseño que conecta las tres fases: **el simulador y los adaptadores reales producen exactamente los mismos eventos normalizados** (mismo schema). Pasar de fase es cambiar adaptadores, no reescribir el dominio.

---

## Fase 1: MVP de software

### Objetivo

Demostrar, con evidencia reproducible, que la lógica de detección de incidentes, la persistencia, la evidencia y la sincronización funcionan de forma correcta, determinista, segura y bajo carga, sin depender de hardware ni de la nube real.

### Alcance (dentro)

- **Contratos:** schema de evento v1 con payloads tipados por tipo de evento; schema de escenarios; tipos TypeScript generados del schema.
- **Núcleo de dominio:** reloj virtual determinista; reducer de estados ortogonales (seguridad, conectividad, energía, salud del dispositivo); motor de reglas determinista y explicable con traza de causalidad.
- **Persistencia:** journal append-only en SQLite WAL, inbox/outbox transaccional, deduplicación, replay ordenado, recuperación tras crash, migraciones, presupuesto de disco.
- **Fuentes simuladas:** puertas, pánico, tamper, energía principal/respaldo, celular, GNSS, ignición, movimiento, identidad del conductor (NFC + PIN simulados con anti-replay), cámara desde archivo de video.
- **Incidentes y evidencia:** servicio de incidentes, clips de incidente desde video de archivo, cifrado de evidencia en reposo con almacén de llaves abstracto, retención configurable.
- **Nube mock:** API de ingesta idempotente por lotes, autenticación por dispositivo, aislamiento de tenants, carga de evidencia con URL de corta duración.
- **Apps Android (decisión de ian, 2026-11-24):** app del operador (recibe incidentes, ve la evidencia y los cierra en dos pasos firmados) y app del conductor (identidad y pánico por enlace local al edge; nunca puede cerrar ni ocultar un incidente). Sprint 7B. Arquitectura en [ADR-0019](../arquitectura/adr/0019-apps-android-y-panico-desde-el-telefono.md).
- **API local de diagnóstico** (FastAPI) y **simulador web** (React + TS + Vite): panel de estado, controles de eventos, línea de tiempo, inyección de fallas, cola de incidentes, panel de evidencia, replay y exportación.
- **Biblioteca de 21 escenarios** S01–S21 ejecutables en CI.
- **Builds linux/amd64 y linux/arm64.**
- **Experimento de visión** (detector de personas ONNX evaluado en PC con informe), **sin** ser requisito de salida.

### Fuera de alcance (Fase 1)

- Cualquier actuación sobre el vehículo: corte de motor, inhibición de arranque, bloqueo de puertas, interferencia RF, escrituras CAN/J1939 (INV-01).
- Hardware real de cualquier tipo.
- Integración real con TruckBI o con el Teltonika (solo puertos y mock hasta la auditoría).
- Identificación facial o biometría.
- Envío garantizado de emergencias, despacho automático a la policía, mensajería satelital.
- Afirmaciones de precisión en campo.
- Analítica de mantenimiento como requisito de salida (es una línea paralela, ver Roadmap §Línea M).

### Criterios de salida de la Fase 1

| ID | Criterio | Cómo se demuestra |
|---|---|---|
| F1-01 | Los 21 escenarios pasan y son deterministas | CI: cada escenario × 3 replays con hash de estado final idéntico; 200 secuencias aleatorias por propiedad sin divergencias |
| F1-02 | Pérdida de señal nunca produce alerta ni robo | INV-02 en verde en edge y nube; S04, S05, S06, S15, S20 en verde |
| F1-03 | Cero rutas de actuación | INV-01 (a), (b) y (c) en verde |
| F1-04 | Sin pérdida de eventos ante crash | 1 000 iteraciones de kill -9 en puntos aleatorios del camino de escritura: 0 eventos confirmados perdidos, journal íntegro (`PRAGMA integrity_check` = ok) |
| F1-05 | Offline prolongado sin pérdidas ni duplicados | Perfil P3 (72 h) en verde y prueba de 30 días simulados al ritmo nominal (ADR-0012): 0 eventos P0/P1 perdidos, presupuesto de disco respetado |
| F1-06 | Rendimiento | Perfiles P1, P2, P4 y P5 en verde en la máquina de referencia definida en QUALITY_GATES §0 |
| F1-07 | Calidad de pruebas | G06–G08 en verde sobre todo el repo |
| F1-08 | Seguridad | 0 hallazgos altos o críticos abiertos (SAST, dependencias, contenedores, DAST, fuzzing, tests de abuso); modelo de amenazas y registro de riesgos actualizados |
| F1-09 | Aislamiento de tenants | Suite de tests de cruce de tenant: 0 lecturas o escrituras cruzadas |
| F1-10 | Evidencia cifrada | Tests: clip ilegible sin llave, borrado efectivo al vencer retención, acceso registrado en auditoría |
| F1-11 | ARM64 | G20 en verde |
| F1-12 | Demo reproducible | ian clona el repo en su Windows + WSL2, sigue el README y corre la demo completa en ≤ 30 min sin ayuda |
| F1-13 | Revisión externa | Al menos una revisión de seguridad del código por una persona especialista (no un agente), con hallazgos cerrados o aceptados por ian |
| F1-14 | Documentación | Todos los ADRs, contratos, escenarios, matriz de trazabilidad e informes de sprint al día |
| F1-15 | Firma | ian firma el informe de cierre de Fase 1 |
| F1-16 | Apps Android | E2E en emulador: el operador cierra y confirma con acciones firmadas; el conductor presiona pánico y no tiene forma de cerrar el incidente (test de arquitectura sobre el APK) |

---

## Fase 2: Del software al hardware (banco)

### Objetivo

Correr el **mismo software** de la Fase 1 en el computador de borde con sensores y periféricos reales en un banco de pruebas, y medir lo que la simulación no puede medir: energía, temperatura, cortes de alimentación, latencia real y fiabilidad de periféricos.

### Requisitos para entrar

- Fase 1 cerrada y firmada.

La compra de hardware es el Sprint H0 (puede adelantarse en paralelo al Sprint 11 si ian lo decide). El modelo del Teltonika (U-02) es requisito del Sprint H5, no de la fase.

### Alcance (dentro)

- Adaptadores físicos que implementan los mismos puertos: sensores de puerta, tamper, botón de pánico (vía ESP32-S3 con acondicionamiento de señal), lector NFC con credenciales de reto-respuesta, cámara, estado de energía, GNSS, módem celular, reloj RTC.
- Integración de banco con el Teltonika (lectura solamente) si el modelo lo permite.
- Elemento seguro o TPM para llaves de evidencia e identidad del dispositivo.
- Watchdog, arranque automático, recuperación tras corte de energía, gestión térmica.
- Aprovisionamiento seguro del dispositivo y diseño de actualizaciones firmadas (OTA) con rollback.
- Banco de pruebas HIL automatizado (L8) que corre la misma biblioteca de escenarios contra hardware real.
- Medición de consumo y dimensionamiento de batería de respaldo.

### Fuera de alcance (Fase 2)

- Instalación en un camión.
- Cualquier actuación sobre el vehículo (INV-01 sigue vigente).
- Escrituras CAN/J1939.
- Certificación automotriz.

### Criterios de salida de la Fase 2

| ID | Criterio | Cómo se demuestra |
|---|---|---|
| F2-01 | Paridad simulación ↔ hardware | Los escenarios aplicables corren en el banco HIL y producen las mismas transiciones de estado que en simulación |
| F2-02 | Rendimiento en la Pi | Perfil P6 en verde con los umbrales de Pi fijados en el Sprint H0 a partir de los NFR, **antes** de medir |
| F2-03 | Robustez de energía | 500 ciclos de corte abrupto de alimentación: 0 eventos confirmados perdidos, 0 journals corruptos, arranque automático en ≤ 60 s *(provisional)* |
| F2-04 | Térmica | 8 h a temperatura de cabina caliente simulada (objetivo 60 °C ambiente *(provisional, se confirma con medición en el camión, U-05)*) sin throttling que rompa los umbrales de P6 |
| F2-05 | Periféricos | 1 000 disparos de clip con ≥ 99 % de captura exitosa; 1 000 lecturas NFC sin aceptación de credencial clonada o repetida |
| F2-06 | Consumo medido | Informe de consumo real (W en reposo, en alerta, grabando) y autonomía calculada de la batería propuesta |
| F2-07 | Seguridad física del equipo | Revisión eléctrica por persona calificada: ninguna señal de vehículo conectada directo a GPIO de 3,3 V, protecciones contra transitorios previstas para 12/24 V |
| F2-08 | Seguridad del dispositivo | Llaves en elemento seguro/TPM, arranque y actualizaciones firmadas, prueba de rollback |
| F2-09 | BOM validada | Lista de materiales con costos reales por unidad, proveedores en Colombia y tiempos de entrega |
| F2-10 | Inspección del camión | Visita técnica al Kenworth T880 hecha: voltajes medidos, puntos de conexión aprobados, ubicación de antenas y cámara, conector de diagnóstico identificado (resuelve U-03, U-05) |
| F2-11 | Calidad y seguridad | Mismas compuertas que la Fase 1, más tests HIL en verde |
| F2-12 | Firma | ian firma el informe de cierre de Fase 2 |

---

## Fase 3: Del hardware al camión (piloto)

### Objetivo

Instalar el sistema en camiones reales, operarlo de forma segura y medir su desempeño real durante un piloto de 2 a 5 camiones por 60 a 90 días.

### Requisitos para entrar

- Fase 2 cerrada y firmada.

### Requisitos para instalar en un camión (criterios de salida del Sprint C0)

- Revisión legal de protección de datos (Ley 1581 de 2012 y normas relacionadas) y de grabación de conductores hecha por un abogado (U-06).
- Consentimiento informado firmado por cada conductor participante.
- Procedimiento de instalación, desinstalación y recuperación escrito y probado en banco.
- Protocolo de respuesta a incidentes acordado con quien opera el monitoreo (U-08).
- Integración con TruckBI auditada y probada en staging (U-01), o decisión explícita de ian de pilotear con la nube propia.

### Alcance (dentro)

- Instalación por técnico calificado en 1 camión primero, luego hasta 5.
- **Modo sombra** al inicio: el sistema detecta y registra, pero no envía alertas a operadores, para medir falsas alarmas sin afectar la operación.
- Alertas a operador humano, quien decide y escala. El sistema no despacha autoridades.
- Telemetría del piloto: salud del dispositivo, alertas, falsas alarmas, latencias, consumo, temperatura.
- Proceso de soporte y actualización remota firmada por anillos (1 camión, luego el resto).

### Fuera de alcance (Fase 3 del MVP)

- Actuación sobre el vehículo. Cualquier inhibición de arranque futura es un **proyecto separado** con su caso de seguridad (ver ADR-0007).
- Escala más allá de 5 camiones.

### Criterios de salida de la Fase 3

| ID | Criterio | Cómo se demuestra |
|---|---|---|
| F3-01 | Seguridad de las personas | 0 incidentes de seguridad causados por el sistema (eléctricos, distracción, bloqueo de salida) |
| F3-02 | Disponibilidad | Dispositivo operativo ≥ 99 % del tiempo con el camión encendido, medido por latidos |
| F3-03 | Sin pérdida de eventos | Conciliación edge ↔ nube: 0 eventos confirmados perdidos en el piloto |
| F3-04 | Falsas alarmas | Línea base medida en modo sombra (≥ 2 semanas); objetivo de falsas alarmas por 1 000 h de operación acordado con ian antes de salir de modo sombra, y cumplido al final del piloto |
| F3-05 | Detección | Ejercicios controlados (simulacros pactados de pánico, apertura no autorizada, corte de energía, tamper) en cada camión: 100 % detectados y registrados con evidencia |
| F3-06 | Evidencia | Clips de incidente recuperables y descifrables por personal autorizado; accesos auditados |
| F3-07 | Operación | Instalación documentada con tiempo medio por camión; desinstalación probada sin daño |
| F3-08 | Retroalimentación | Encuesta a conductores y operadores con resultados documentados |
| F3-09 | Informe de piloto | Métricas, incidentes, lecciones, riesgos residuales y decisión de escalar o no |
| F3-10 | Firma | ian firma el informe del piloto |

---

## Reglas de seguridad que aplican a las tres fases

1. Sin corte de motor, sin inhibición de arranque, sin bloqueo de puertas, sin interferencia RF, sin escrituras CAN, sin órdenes al Teltonika ni llamadas a la inmovilización de TruckBI (INV-01).
2. La pérdida de señal, por sí sola, nunca produce una alerta ni confirma un robo; se reporta como conectividad degradada y se correlaciona con evidencia independiente (INV-02).
3. Reglas deterministas antes que ML; el ML solo aporta evidencia, nunca decide ni actúa (INV-06).
4. Ninguna decisión de seguridad depende de la nube (INV-06). La única excepción va en la dirección segura: un incidente solo lo cierra un operador; sin nube, sigue abierto.
5. El conductor nunca cierra un incidente: así una persona que lo coaccione no puede obligarlo a borrar la alerta (ADR-0010).
6. Ninguna puerta queda bloqueada contra la salida; nada detiene un vehículo en movimiento.
7. No se afirma precisión real sin datos de campo.
