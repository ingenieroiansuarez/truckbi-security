# Compuertas de calidad (CI) y umbrales

Todos los umbrales son **mínimos**. Subirlos es libre; bajarlos requiere PR propio con dos adversarios y aprobación de ian (ver METODOLOGIA §7).

Los umbrales de rendimiento marcados *(provisional)* vienen del PRD. La primera medición real (Sprint 2) puede **endurecerlos**; si el umbral definitivo resultara más laxo que el provisional, eso cuenta como bajarlo y sigue el procedimiento de arriba.

## 0. Máquina de referencia

Las mediciones de carga **vinculantes** no se hacen en runners alojados de GitHub: en repos privados el runner estándar tiene 2 vCPU compartidas, los jobs se cortan a las 6 h y la variación entre corridas supera el 10 %.

- **Máquina de referencia de Fase 1:** una máquina fija (la de ian o un runner propio) cuyas especificaciones (CPU, RAM, disco, SO, versión de Docker) se registran en `perf/REFERENCIA.md` en el Sprint 2. Se decide junto con U-11.
- En PR, la carga de humo corre en el runner alojado con umbrales holgados (2× el umbral) solo para detectar regresiones gruesas.
- **Regresión:** se compara la mediana de 5 repeticiones contra la línea base; falla si empeora más de 10 % y el intervalo de confianza del 95 % no se superpone con el de la línea base. *Esta regla y el ×2 en runner alojado reemplazan la regla original "> 10 % en p95" de este mismo PR; como es una relajación, se presentó a ian, que la aprobó el 13 de noviembre de 2026 (decisión 7 del PR #1). En la máquina de referencia el umbral sigue siendo 1×.*
- P5 (8 h) corre solo en la máquina de referencia.
- En Fase 2 la referencia es la Raspberry Pi del banco, con umbrales P6 fijados en el Sprint H0 a partir de los NFR, antes de medir.

## 1. Compuertas por PR

| # | Compuerta | Herramienta | Umbral para pasar | Desde |
|---|---|---|---|---|
| G01 | Formato y lint Python | `ruff check`, `ruff format --check` | 0 errores | Sprint 1 |
| G02 | Tipos Python | `mypy --strict` | 0 errores | Sprint 1 |
| G03 | Lint y tipos TS | `eslint`, `tsc --noEmit --strict` | 0 errores | Sprint 5 |
| G04 | Reglas de arquitectura | `import-linter` | 0 violaciones (dominio no importa adaptadores, nube ni visión; no existe módulo de actuadores) | Sprint 1 |
| G05 | Tests unitarios (L1) | pytest / vitest | 100 % pasan | Sprint 1 |
| G06 | Cobertura de líneas (solo L1) | coverage.py / v8 | **100 %** en código de producción | Sprint 1 |
| G07 | Cobertura de ramas (solo L1) | coverage.py / v8 | **100 %** en `domain` y `contracts`; **≥ 95 %** en el resto | Sprint 1 |
| G08 | Mutation testing | mutmut / Stryker | **≥ 90 %** en `domain`; **≥ 80 %** en el resto. En PR se corre sobre los archivos cambiados, repartidos en trozos de a lo sumo 600 mutantes (`tools/g08_shards.py`); completo al cierre de sprint | Sprint 2 |
| G09 | Integración (L2) | pytest | 100 % pasan; todo caso de uso en la matriz de trazabilidad tiene test L2 | Sprint 1 |
| G10 | Escenarios (L3) | runner de escenarios | Sprint 1–2: todos los escenarios implementados cargan y se reproducen en orden, 3 veces con la misma secuencia entregada. Desde el Sprint 3 (reducer): **3 replays idénticos** (hash de estado final igual) | Sprint 1 |
| G11 | Inyección de fallas (L4) | harness de fallas | 0 eventos confirmados perdidos, 0 duplicados | Sprint 2 |
| G12 | E2E de sistema (L5) | Playwright + httpx sobre Docker Compose | 100 % pasan | Sprint 4 (API), Sprint 5 (UI) |
| G13 | Invariantes INV-01..07 | tests dedicados | 100 % de las invariantes vigentes pasan | Según la columna *Desde* de METODOLOGIA §9 |
| G14 | Secretos y datos personales | gitleaks con reglas propias (`.gitleaks.toml`: PIN, UID de NFC, cédula) | 0 hallazgos | Sprint 0 |
| G15 | SAST | bandit, semgrep (reglas `python/lang` y `generic/secrets` del repositorio semgrep-rules fijado por commit, porque semgrep.dev no es alcanzable desde todos los entornos; `typescript` desde que exista código TS) | 0 hallazgos altos/críticos | Sprint 1 |
| G16 | Dependencias | pip-audit, osv-scanner, `npm audit` | 0 vulnerabilidades altas/críticas sin excepción aprobada | Sprint 1 |
| G17 | Licencias de dependencias | pip-licenses, license-checker | Solo licencias de la lista permitida (MIT, MIT-0, BSD, Apache-2.0, ISC, PSF, MPL-2.0); GPL/AGPL requieren ADR | Sprint 1 |
| G18 | Contratos | check-jsonschema + `tools/check-invalid-examples.sh` | Schemas válidos; ejemplos válidos y escenarios pasan; cada ejemplo inválido falla **con su error esperado** (archivo `.expect`) | Sprint 0 |
| G19 | Carga de humo (L7) | pytest-benchmark / k6 | Umbrales de la §3 ×2 en runner alojado; regla de regresión de la §0 | Sprint 1 (línea base de validación), Sprint 2 (P1/P2) |
| G20 | Build ARM64 | docker buildx (linux/arm64) | Imagen construye y la suite L1+L2 pasa en arm64 (QEMU) | Sprint 9 |
| G21 | Contenedores | trivy, y grype sobre el SBOM (el intérprete de Python) | 0 vulnerabilidades críticas; altas con excepción aprobada | Sprint 4 |
| G22 | SBOM | syft (CycloneDX) | SBOM generado y adjunto como artefacto | Sprint 4 |
| G23 | Documentación | markdownlint, verificador de enlaces relativos | 0 errores | Sprint 0 |

## 2. Compuertas de cierre de sprint

Se ejecutan las que estén vigentes según su columna *Desde*; las no vigentes se reportan como "no aplica todavía".

| Compuerta | Qué se ejecuta | Umbral |
|---|---|---|
| Mutación completa | mutmut / Stryker sobre todo el repo | Umbrales de G08 |
| Carga completa | Perfiles vigentes de la §3, en la máquina de referencia | Umbrales de la §3 |
| Barrido de seguridad | G15–G17, G21, DAST con OWASP ZAP baseline contra la API local y mock-cloud (desde Sprint 4), fuzzing de parsers de eventos (hypothesis/atheris, ≥ 10 min) | 0 altos/críticos abiertos |
| Modelo de amenazas | Revisión de `docs/seguridad/MODELO_AMENAZAS.md` y `REGISTRO_RIESGOS.md` | Actualizado y firmado en el informe de sprint |
| Replay determinista ampliado | Cada escenario × 3 replays + 200 secuencias aleatorias por propiedad | 0 divergencias |

## 3. Perfiles de carga

La tasa nominal esperada por camión es baja (latido cada 30 s más eventos de sensores, del orden de 0,1 a 1 evento/s). Las pruebas cargan **muy por encima** de lo nominal para encontrar límites antes que el campo.

| Perfil | Descripción | Umbral *(provisional)* | Desde |
|---|---|---|---|
| **P1. Ingesta sostenida edge** | 50 eventos/s durante 10 min (humo: 60 s) contra el pipeline adapter → inbox → reducer → journal | Evento persistido p95 ≤ **2 s**, p99 ≤ 3 s; evaluación de reglas p95 ≤ **500 ms**; 0 pérdidas; RAM estable (crecimiento < 5 % tras calentamiento) | Sprint 2 |
| **P2. Ráfaga** | 2 000 eventos en 5 s | 0 pérdidas, cola acotada sin desborde silencioso, recuperación a latencia nominal en ≤ 30 s | Sprint 2 |
| **P3. Backlog offline** | 72 h simuladas sin conectividad con reloj virtual acelerado, luego sincronización | 0 pérdidas, 0 duplicados en mock-cloud, backlog drenado en ≤ 15 min reales en la máquina de referencia | Sprint 4 |
| **P4. Ingesta mock-cloud** | 250 dispositivos virtuales enviando lotes con 1 % de duplicados y 5 % de reintentos (k6) | p95 de `events:batch` ≤ 300 ms; 0 duplicados aplicados; 0 cruces de tenant; tasa de error < 0,1 % (excluyendo 429 intencionales) | Sprint 4 |
| **P5. Soak** | P1 a 5 eventos/s durante 8 h (cierre de fase, no por sprint) | Sin fugas de memoria, uso de disco dentro del presupuesto | Cierre de Fase 1 |
| **P6. Hardware** | P1–P3 sobre Raspberry Pi en banco, más ciclos de energía | Umbrales fijados en el Sprint H0 desde los NFR, antes de medir | Fase 2 |

Cada medición guarda sus resultados en `perf/baselines/` (JSON) para detectar regresiones.

## 4. Seguridad por sprint: qué se prueba

Además de las herramientas automáticas, cada sprint agrega **tests de abuso** en `tests/security/` para lo que entregó. Lista mínima según lo construido:

- Eventos: schema inválido, campos extra, tipos incorrectos, cadenas enormes, Unicode malicioso, timestamps imposibles, secuencias repetidas o negativas.
- Persistencia: rutas de archivo controladas por el usuario (path traversal), tamaño de evidencia, cuotas de disco.
- API: autenticación ausente o inválida, replay de lotes, `tenant_id` del payload distinto al del dispositivo autenticado, enumeración de recursos, límites de tasa.
- Identidad: fuerza bruta de PIN, replay de credencial NFC, credencial de otro dispositivo.
- Evidencia: lectura sin autorización, llave equivocada, borrado por retención, metadatos que filtran datos personales.

## 5. Protección de `main`

GitHub no permite reglas de protección de ramas en repositorios **privados** del plan gratuito (verificado el 2026-11-13: la API responde *"Upgrade to GitHub Pro or make this repository public"*). Hasta que eso cambie (ver incógnita U-11 en [INCOGNITAS.md](../roadmap/INCOGNITAS.md)):

- La regla "todo por PR, solo ian fusiona" se cumple por proceso: ninguna sesión de Claude hace push a `main` ni fusiona PRs.
- El job `main-via-pr` del CI falla en cualquier push a `main` cuyo commit no esté asociado a un PR fusionado por ian. Es un control de **detección**, no de prevención: el commit ya está en `main` cuando falla, y ian revierte. Cada push a `main` tiene su propio grupo de concurrencia, así que un push posterior no puede cancelar ni ocultar su corrida. Excepción única y registrada: el commit inicial `634f5ad` (repo vacío, necesario para poder abrir el primer PR).
- Con GitHub Pro (o repo público) se activan: PR obligatorio, 1 aprobación, checks obligatorios G01–G23 vigentes, sin force-push, historial lineal.

## 6. Costo de CI

Los repos privados del plan gratuito tienen un cupo mensual de minutos de GitHub Actions. Mutación completa, soak y ARM64 por QEMU son costosos, por eso:

- En PR: mutación solo sobre archivos cambiados, carga de humo, ARM64 desde el Sprint 9.
- En cierre de sprint: las versiones completas, lanzadas manualmente (`workflow_dispatch`).
- Las corridas vinculantes de carga van en la máquina de referencia (§0). Si el cupo se agota, las demás corridas largas también.
