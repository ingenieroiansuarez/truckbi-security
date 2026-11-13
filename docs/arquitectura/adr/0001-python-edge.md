# ADR-0001: Python 3.12 en el edge

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Contexto

El software del edge corre primero en simulación (Windows + WSL2) y luego en Linux ARM64 (Raspberry Pi 5). Se necesita un lenguaje con buen soporte de tipos, validación de datos, ecosistema de pruebas (property-based, mutación) y portabilidad a ARM64.

## Decisión

Python 3.12 con tipado estricto (`mypy --strict`). Pydantic v2 solo en las fronteras (entrada de eventos, API, configuración). El dominio (`packages/domain`) es Python puro sin dependencias de E/S. FastAPI para la API local de diagnóstico. Dependencias gestionadas con `uv` y archivo de bloqueo versionado.

## Alternativas consideradas

- **Rust:** mejor rendimiento y seguridad de memoria, pero más lento para iterar en la Fase 1 y con menos herramientas de mutación y property-based maduras para el equipo actual. Se reevalúa si la Pi no cumple los umbrales de carga.
- **Go:** buen binario único para ARM64, ecosistema de visión y datos más pobre.

## Consecuencias

- Rendimiento suficiente para la tasa esperada (≤ 1 evento/s por camión, cargas de prueba de 50 eventos/s). Se confirma en Sprint 2 y H1.
- El GIL obliga a cuidar el trabajo pesado (video, cifrado) en procesos o hilos supervisados.

## Cómo se verifica

G01, G02, G06–G08; P1 en Sprint 2 y en la Pi en H1.
