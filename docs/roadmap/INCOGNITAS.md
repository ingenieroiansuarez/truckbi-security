# Registro de incógnitas

Cada incógnita tiene dueño, lo que bloquea y cómo se resuelve. Se revisa al cerrar cada sprint. Una incógnita resuelta se marca con fecha y enlace a la evidencia; no se borra.

| ID | Incógnita | Bloquea | Cómo se resuelve | Dueño | Estado |
|---|---|---|---|---|---|
| U-01 | Repo, API, base de datos, modelo de tenants y autenticación reales de TruckBI | Línea T (TB-1–TB-3); requisito de entrada de Fase 3 si se integra con TruckBI | ian comparte el repo; auditoría de solo lectura TB-1 | ian | Abierta (ian lo comparte pronto) |
| U-02 | Modelo y firmware exactos del Teltonika instalado y su protocolo (Codec 8/8E, TCP/UDP, plataforma o webhook) | Adaptador Teltonika (H5); posible uso de sus entradas/salidas | Foto de la etiqueta del equipo o consulta en la plataforma de rastreo | ian | Abierta |
| U-03 | Disponibilidad de CAN/J1939 de solo lectura en el Kenworth T880 y qué PGNs se pueden leer | `TelemetrySource` real (ignición, velocidad, RPM); cualquier lectura del bus | Inspección del camión en H5 con herramienta de diagnóstico | ian + técnico | Abierta |
| U-04 | BOM real: componentes, costos en Colombia, proveedores, tiempos | H0; validación del objetivo USD 350–700 por unidad | Cotizaciones en H0; validación final en H6 | ian | Abierta |
| U-05 | Sistema eléctrico del camión (12 V o 24 V), punto de conexión aprobado, transitorios, temperatura de cabina, vibración | Diseño de alimentación automotriz, umbrales térmicos de F2-04, C0 | Medición en la inspección H5 | ian + técnico | Abierta |
| U-06 | Marco legal: protección de datos (Ley 1581 de 2012 y decretos), grabación de conductores en contexto laboral, retención de evidencia | Entrada a Fase 3; política de retención por defecto | Revisión por abogado en Colombia | ian | Abierta |
| U-07 | Cobertura celular y GNSS en las rutas reales | Calibración de reglas de conectividad; expectativas del piloto | Datos históricos del Teltonika o de TruckBI por ruta | ian | Abierta |
| U-08 | Quién opera el monitoreo y responde a alertas (central propia, tercero, despachador) y su protocolo | Flujo de alertas, Fase 3 (C0) | Definición operativa con ian | ian | Abierta |
| U-09 | Disponibilidad y calidad del historial de mantenimiento (6–24 meses) | Línea M | ian entrega muestra de datos | ian | Abierta |
| U-10 | Dónde se hospeda la nube del piloto (TruckBI existente, nube propia) | Fase 3 si TruckBI no está listo | Decisión de ian después de TB-1 | ian | Abierta |
| U-11 | Plan de GitHub: el repo es privado en plan gratuito, sin protección de ramas y con minutos de Actions limitados; además no hay máquina de referencia para carga | Protección técnica de `main`; corridas largas de CI; mediciones vinculantes de carga (QUALITY_GATES §0) | ian decide entre GitHub Pro, repo público o mantener control por proceso, y qué máquina fija es la de referencia (la suya o un runner propio) antes del Sprint 2 | ian | Abierta. Decisión parcial de ian (2026-11-13): por ahora control por proceso + job `main-via-pr`. Falta la máquina de referencia: el Sprint 2 empezó sin ella, así que P1/P2 son orientativos (`perf/REFERENCIA.md`) |
| U-12 | Si se quiere un PIN de coacción (PIN alterno que abre normal pero dispara alerta silenciosa) | Diseño de identidad en Sprint 6. No bloquea la seguridad del cierre de incidentes: el conductor nunca cierra un incidente (ADR-0010) | Decisión de ian con ADR en Sprint 6 | ian | Abierta |
| U-13 | Credenciales NFC de los conductores (tipo de tarjeta) | Adaptador NFC real en H4 | ADR de credencial en H4; se recomienda reto-respuesta (DESFire EV3 o NTAG 424 DNA), nunca solo UID ni MIFARE Classic | ian | Abierta |
| U-14 | Revisor externo de seguridad para F1-13 | Cierre de Fase 1 | ian identifica a la persona o empresa | ian | Abierta |
| U-15 | Persona calificada para la revisión eléctrica (F2-07) e instalador (Fase 3) | H0, H6, C0 | ian identifica a la persona o empresa | ian | Abierta |
| U-16 | Canal formal y privado para reportar vulnerabilidades (correo de seguridad o GitHub Private Vulnerability Reporting si el repo se hace público) | SECURITY.md completo; requisito antes de Fase 3 | ian define el canal | ian | Abierta |
| U-17 | Forma canónica común entre Python y TypeScript (RFC 8785/JCS o una propia) para hashes de secuencia, auditoría y firmas (ADV-0002-58) | Simulador TS (Sprint 5), firmas de acciones y configuración (Sprint 4) | ADR antes del Sprint 4; hasta entonces solo Python calcula hashes | ian + autor | Abierta |
