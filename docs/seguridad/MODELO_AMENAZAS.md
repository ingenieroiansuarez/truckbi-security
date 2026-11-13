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

| ID | Amenaza | Categoría | Controles | Tests |
|---|---|---|---|---|
| T01 | Interferencia RF (jammer) o pérdida de cobertura | Disponibilidad | La pérdida de señal es ambigua: se reporta como conectividad degradada y se correlaciona; nunca se afirma "jammer" ni robo con esa sola señal (INV-02). Sin contra-interferencia activa (ilegal). Operación y almacenamiento offline. | S04–S06, S15, propiedades INV-02 |
| T02 | Suplantación de GNSS | Suplantación | Posición marcada con su fuente y confianza; saltos imposibles de posición o velocidad generan evento de calidad de señal (Fase 2) | Escenario de salto de posición (Fase 2) |
| T03 | Retiro o desconexión del rastreador o del equipo | Manipulación | Tamper de gabinete, detección de cable cortado, latido esperado; la ausencia de latido se reporta en la nube | S14, H2 |
| T04 | Oclusión de cámara | Manipulación | Detección de imagen tapada como `tamper.detected` `camera_occluded`; evidencia faltante explícita | S09, S7 |
| T05 | Corte de energía | Disponibilidad | Respaldo, eventos P0 durables, `power.main_lost` | S07, S17, F2-03 |
| T06 | Evasión de sensores (imán en sensor de puerta, puente) | Manipulación | Sensores supervisados (resistencia de fin de línea) en Fase 2; correlación entre fuentes | H2 |
| T07 | Credencial robada o clonada (tarjeta NFC) | Suplantación | Reto-respuesta criptográfico, nunca UID solo; PIN además de la tarjeta; anti-replay | S6, H4 |
| T08 | Fuerza bruta de PIN | Suplantación | argon2id, límite de intentos, bloqueo progresivo, evento `identity.failed` | S6 |
| T09 | Replay de eventos o lotes | Suplantación / Manipulación | Deduplicación por `event_id`, secuencia, ventana de tiempo, autenticación por dispositivo | S11, S4 |
| T10 | Suplantación de dispositivo hacia la nube | Suplantación | Credencial por dispositivo (llave en elemento seguro en Fase 2), `device_id` de ruta = credencial | S4, H4 |
| T11 | Cruce de tenants | Divulgación | Tenant derivado de la credencial; filtros de tenant en toda consulta; suite de cruce | F1-09 |
| T12 | Actualización comprometida | Manipulación | OTA firmado, verificación antes de instalar, rollback, anillos | H6 |
| T13 | Compromiso de cuenta en la nube | Elevación | MFA para operadores, mínimo privilegio, auditoría de accesos | T2/T3 con TruckBI |
| T14 | Uso indebido por personal interno | Divulgación | Acceso a evidencia auditado, retención, roles | S7 |
| T15 | Exfiltración de evidencia del equipo robado | Divulgación | Cifrado AES-256-GCM por clip, llave maestra en elemento seguro (Fase 2), no en el SSD | S7, H4 |
| T16 | Falsos positivos que generan reacciones peligrosas | Seguridad física | Alertas a humano, nunca acción automática; modo sombra antes de activar alertas | C1, C2 |
| T17 | Coacción del conductor | Seguridad física | Pánico silencioso; posible PIN de coacción (U-12); el sistema nunca hace algo que delate al conductor ante el agresor | S08 |
| T18 | Falla térmica o de batería | Seguridad física | Batería con BMS, protección, prueba térmica, gabinete adecuado | F2-04, H6 |
| T19 | API de inyección del simulador expuesta en un dispositivo real | Elevación | La API de inyección solo existe en modo simulación; test que lo verifica; build de producción sin ese módulo | S5 |
| T20 | Secretos en el repositorio o en logs | Divulgación | gitleaks (G14), tests que buscan PIN/UID/llaves en logs | G14, S6 |
| T21 | Dependencia maliciosa o vulnerable | Manipulación | Archivos de bloqueo, pip-audit/osv-scanner, SBOM, revisión de dependencias nuevas | G16, G22 |
| T22 | Agente de IA que introduce código inseguro o rutas a actuadores | Manipulación | Revisión adversarial obligatoria, INV-01 automático, solo ian fusiona | Todo PR |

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
