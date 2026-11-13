# Informe de Sprint 1: Esqueleto, contratos y reloj virtual (zona crítica)

- Estado: cerrado. PR #2, rama `feat/sprint-01-esqueleto-contratos-reloj`, fusionado por ian el 2026-11-13.
- Objetivo (ROADMAP): monorepo, contratos validados contra el schema, reloj virtual e IDs deterministas, fuente de sensores simulada y runner mínimo de escenarios con la CLI `guardian scenario validate|run`.
- Plan: [SPRINT-01-PLAN.md](SPRINT-01-PLAN.md).

## Entregado

- Workspace `uv` (Python 3.12) con `packages/domain`, `packages/contracts`, `packages/adapters` y `apps/edge`; estructura `pnpm` vacía para TypeScript (`apps/simulator`, ADR-0006).
- `guardian_domain.clock`: `VirtualClock` (agenda con empates FIFO, nunca retrocede) y `format_utc`. `guardian_domain.ids`: `DeterministicIdGenerator` (UUID v4 por SHA-256 de semilla y contador).
- `guardian_contracts`: validación de eventos y escenarios v1 con `jsonschema` 2020-12 como única fuente de verdad, `format` activo con autoprueba, `pattern` con `$` de ECMA-262, frontera JSON estricta, modelo Pydantic del sobre inmutable que siempre pasa por el schema (ADR-0013, propuesto).
- `guardian_adapters.simulated`: `SimulatedSensorSource` (solo tipos de sensor) y `SimulatedPortInputs` (doble de los puertos autenticados), con sobre, secuencia y `boot_id` compartidos.
- `guardian_edge`: runner mínimo (3 replays con hash de secuencia, G10) y CLI. Las expectativas, el estado inicial, el contexto y las fallas se informan como pendientes y nunca se dan por cumplidos.
- Invariantes: INV-01 (a) por AST, import-linter y lockfile; INV-06 por import-linter; INV-07 en el schema con hypothesis.
- CI: `.github/workflows/ci.yml` con G01, G02, G04–G07, G09, G10, G13, G15–G17 y la carga de humo G19; tests `bats` de `tools/check-invalid-examples.sh`; herramientas de seguridad instaladas con hashes de toda la cadena y bats con lockfile.
- Matriz de trazabilidad (`docs/trazabilidad/MATRIZ.md`) con verificador automático.
- Línea base de carga `perf/baselines/validation-throughput.json` (orientativa, U-11).

## Pruebas (resultados reales en el contenedor de desarrollo, commit final del PR)

| Nivel | Comando | Resultado |
|---|---|---|
| L0 | `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports` | sin errores; 4 contratos de import-linter, 0 rotos |
| L1 | `uv run pytest tests/unit tests/spec --cov` | 1 614 pasan (219 del autor, 1 395 del especificador); líneas y ramas al 100 % |
| L2 | `uv run pytest tests/integration` | 7 pasan |
| L3 | `guardian scenario run` por escenario y `uv run pytest tests/e2e` | S06 determinista en 3 replays; 9 E2E pasan |
| Invariantes | `uv run pytest tests/invariants` | 83 pasan |
| Adversariales | `uv run pytest tests/adversarial` | 44 pasan (reproducciones de los dos adversarios) |
| L6 | bandit, semgrep (reglas fijadas), gitleaks, licencias, `tests/security`, invariantes con lista positiva y *audit hook* | bandit 0, semgrep 0, gitleaks sin fugas en el historial, 38 paquetes con licencia permitida, 25 pasan |
| L6 fuzzing largo | `tools/fuzz_long.sh 600` | 2 rondas en 624 s, 0 fallas |
| L7 | `uv run pytest tests/load` | En el CI de GitHub pasa (3 de 3 corridas). En el contenedor de desarrollo es inestable: falló en 5 de 10 corridas del verificador y en 1 de 6 del autor, por la regla de regresión de la §0 contra una base medida con la máquina más tranquila (R1, decisión de ian). Base: mediana 1 375 eventos/s; P1 pide 50 |
| bats | `bats tests/tools` | 14 pasan |

pip-audit y osv-scanner no se pueden correr en este contenedor (api.osv.dev bloqueado); corren en el CI.

Mutación (G08): no vigente hasta el Sprint 2. El adversario A/B aplicó 54 mutantes a mano; los supervivientes no equivalentes quedaron cubiertos por tests nuevos (ADV-0002-03, 04 y 10).

## Revisión adversarial

Ver [PR-0002.md](../revisiones/PR-0002.md): especificador independiente, dos adversarios (A+B y C+G+E) y verificador independiente. 24 hallazgos de los adversarios (4 altos, 9 medios, 11 bajos o informativos) y las brechas de cinco rondas de verificación. Todo verificado salvo: R1 (G19 inestable en el contenedor, decisión de ian), el residuo de INV-01 (a) (decisión de ian) y las cuatro correcciones de la quinta ronda, que no tienen sexta verificación.

## Decisiones de ian

**Aprobadas el 2026-11-13.** ian fusionó el PR #2 y escribió "Ya el PR está mergeado, procede" sin responder cada punto. El autor del Sprint 2 lo lee como aprobación de las decisiones 1 a 7 tal como se propusieron, y lo deja escrito en el PR del Sprint 2 para que ian pueda objetar cualquiera. Lectura concreta: (1) ADR-0013 pasa a *Aceptado*; (2) las 24 ambigüedades quedan resueltas como las resolvió el código del PR #2; (3) se acepta la excepción de tamaño; (4) se aceptan los cinco tests adaptados; (5) se aprueba el `integer` estricto y la normalización de `3.0`; (6) G19 se mantiene **tal cual** (la opción que no cambia ningún umbral ni base; sigue inestable fuera del CI); (7) el residuo de INV-01 (a) se acepta como riesgo hasta los Sprints 4 y 9 y no se hace sexta ronda. La recomendación 8 (solo squash) depende de los ajustes del repositorio, que solo ian puede cambiar.

Texto original de las decisiones:


1. ADR-0013 (validación de contratos), en estado *Propuesto*.
2. Las 24 ambigüedades del especificador (salida literal, §4).
3. Excepción de tamaño: el PR supera las 400 líneas de código de producción (unas 700 sentencias) porque el sprint entrega a la vez el esqueleto, los contratos y la CLI de punta a punta.
4. Cinco tests adversariales adaptados por el autor porque el adversario propuso dos correcciones y el test exigía la que no se eligió (ver PR-0002.md).
5. `integer` del schema más estricto que JSON Schema 2020-12 (`1.0` no es entero) y normalización de `3.0` a `3` en eventos.
6. G19 en el contenedor de desarrollo (R1): mantener la regla de la §0 tal cual (inestable fuera del CI), volver a medir la base en el runner del CI, o no hacer fallar la regla mientras `binding` sea `false`.
7. Aceptar como riesgo el residuo de INV-01 (a) hasta el Sprint 4 y el Sprint 9 (ver PR-0002.md), y decidir si se hace una sexta ronda de verificación sobre las últimas cuatro correcciones.
8. Recomendación: dejar solo squash en los ajustes de fusión del repositorio.

## Riesgos

- R15: validar con `jsonschema` puede ser lento en la Pi; se mide con P1 en el Sprint 2.
- R16: los scripts de `tools/` no entran en la cobertura; tienen tests propios.
- R17: el symlink de schemas no funciona en Windows sin modo desarrollador.
- La línea base de carga se midió fuera de la máquina de referencia (U-11); la regla de regresión de la §0 puede dar rojo en un runner más lento sin regresión real.

## Incógnitas

Nuevas: U-17 (forma canónica común entre Python y TypeScript). Siguen abiertas las demás de [INCOGNITAS.md](../roadmap/INCOGNITAS.md).

## Siguiente

Sprint 2: journal SQLite, inbox y replay (zona crítica).
