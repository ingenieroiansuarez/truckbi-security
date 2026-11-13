# ADR-0002: Simulador en React + TypeScript + Vite

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Contexto

ian necesita operar escenarios, inyectar fallas y ver la línea de tiempo sin hardware.

## Decisión

Aplicación web React + TypeScript (`strict`) + Vite en `apps/simulator`. Los tipos de contratos se **generan** del JSON Schema (`packages/contracts`); no se escriben contratos a mano en TS. La UI solo lee proyecciones y envía eventos por la API del edge en modo simulación; nunca muta el estado del núcleo directamente.

## Alternativas consideradas

- **UI en Python (Streamlit, etc.):** más rápida al inicio, más difícil de probar con E2E serios y de endurecer.
- **CLI solamente:** suficiente para CI, insuficiente para demos y para la Fase 3.

## Consecuencias

- Hay un segundo lenguaje con sus propias compuertas (G03, G06–G08 en TS, Playwright).
- La API de inyección de eventos es una superficie de ataque: solo existe en modo simulación (ver modelo de amenazas).

## Cómo se verifica

G03, G12; test que confirma que la API de inyección no existe fuera de modo simulación.
