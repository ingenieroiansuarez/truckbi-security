# Auditoría de integración con TruckBI

Estado: **bloqueada hasta que ian comparta el repositorio** (U-01). Corresponde al paso TB-1 del roadmap.

## Reglas de la auditoría

- Solo lectura. Sin escrituras en producción, sin credenciales de producción, sin ejecutar migraciones.
- No se llaman endpoints de inmovilización existentes (ADR-0007).
- Lo que dice el sitio web de TruckBI no es prueba de lo que existe en el código.

## Inventario

Topología del repo, lenguajes, autenticación y modelo de tenants, esquema de vehículos/viajes/conductores, pipeline de ingesta del Teltonika, función de inmovilización por GPS y sus límites de seguridad, bus de eventos, mecanismos de notificación, registros de mantenimiento, OCR / Ask AI, despliegue y gestión de secretos, pruebas existentes y CI.

## Preguntas a responder

1. ¿Cómo reporta el Teltonika (TCP, plataforma intermedia, webhook)? ¿Qué modelo?
2. ¿Cómo se mapea la identidad del dispositivo al vehículo?
3. ¿Existe un pipeline de ingesta durable?
4. ¿Qué servicio es dueño de los incidentes y alertas?
5. ¿Cómo se aíslan los tenants?
6. ¿Cuáles son las reglas de migraciones y compatibilidad?
7. ¿Cómo se entregan las alertas (push, SMS, correo, consola)?
8. ¿Dónde y cómo se guardan los logs de auditoría?
9. ¿Hay ambiente de staging?

## Salida

Informe de auditoría (TB-1) y ADR de integración (TB-2) con el mapeo a entidades reales, endpoints, autenticación, migraciones aditivas, alcances de tenant y fixtures de prueba. Se prefiere no duplicar usuarios, vehículos ni viajes.
