# ADR-0005: Reglas antes que ML

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Contexto

Un sistema de seguridad debe ser explicable, determinista y probable. No hay datos de campo etiquetados.

## Decisión

El motor de decisiones es **determinista y basado en reglas** con traza de causalidad. Los modelos de ML (visión, anomalías) solo pueden **aportar evidencia** como eventos (`camera.person_detected`, etc.), nunca cambiar estados por sí solos ni invocar acciones. Ningún ML entra al pipeline sin tarjeta de modelo, licencia verificada y evaluación documentada.

## Consecuencias

- Las reglas necesitan calibración con datos de modo sombra (Fase 3).
- El ML se puede agregar o quitar sin tocar el dominio.

## Cómo se verifica

INV-06 (test de arquitectura: el dominio no importa `packages/vision`); escenario S21 (Sprint 3), donde una detección de persona sola no cambia el estado de seguridad.
