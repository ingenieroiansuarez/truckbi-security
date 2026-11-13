# ADR-0007: Aislamiento de actuadores

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Contexto

Detener un motor, inhibir un arranque o bloquear puertas puede matar personas (vehículo en movimiento, conductor atrapado, coacción). Interferir señales de radio es ilegal. Escribir en el bus CAN puede afectar sistemas de seguridad del vehículo.

## Decisión

En todas las fases de este roadmap:

- **No existe** ningún puerto, adaptador, endpoint, comando ni código de actuación sobre el vehículo: corte de motor, inhibición de arranque, bloqueo de puertas, interferencia o contra-interferencia RF, escrituras CAN/J1939, órdenes al Teltonika.
- Guardian no llama funciones de inmovilización existentes en TruckBI.
- Cualquier inhibición de arranque futura es un **subsistema separado**, específico por vehículo, certificado, solo con el vehículo detenido y autorizado de forma independiente, y requiere un caso de seguridad completo: análisis de peligros (HARA/FMEA), matriz de autoridad, prueba redundante de vehículo detenido, procedimiento de bypass y recuperación, aprobación del fabricante, prueba independiente, firma de campo y revisión legal. ISO 26262 e ISO/SAE 21434 se usan como marcos de referencia, no como certificación automática.
- Si alguien pide implementar algo de lo anterior, se documenta como estudio futuro y no se implementa.

## Consecuencias

El producto es de **detección y evidencia**, no de intervención. Esto se comunica así a clientes y conductores.

## Cómo se verifica

INV-01: test de arquitectura (sin módulos ni símbolos de actuación, sin librerías de escritura CAN en dependencias) y conteo de comandos de actuador = 0 en todos los escenarios.
