# Metodología de ingeniería

Estado: **Obligatoria** desde el Sprint 0. Dueño: ian. Toda sesión de Claude, persona o herramienta que contribuya al repositorio la sigue sin excepción. Una excepción solo existe si está escrita en el PR que la usa y ian la aprueba de forma explícita.

## 1. Principios

1. **Toda línea de código tiene test unitario.** No se fusiona código que no esté ejecutado y verificado por al menos un test unitario.
2. **Toda función que funciona tiene test de integración.** Cada caso de uso, puerto y adaptador se prueba contra sus dependencias reales o su doble oficial (SQLite real, mock-cloud real, reloj virtual).
3. **Todo tiene test end-to-end.** Cada capacidad visible (escenario, endpoint, pantalla del simulador) tiene al menos un E2E que la ejerce de punta a punta.
4. **El autor nunca valida su propio trabajo.** Quien escribe el código no decide que está bien. Agentes adversariales independientes intentan romperlo y un humano (ian) fusiona. Ver [PRUEBAS_ADVERSARIALES.md](PRUEBAS_ADVERSARIALES.md).
5. **Seguridad y carga en todos los sprints.** Todo sprint ejecuta y reporta pruebas de seguridad y de carga con umbrales. Un sprint que no entrega código ni hardware (por ejemplo, solo documentación) declara en su PR qué prueba de seguridad hizo y pide una exención explícita para la de carga, que solo vale si ian la aprueba por escrito. Ver [QUALITY_GATES.md](QUALITY_GATES.md).
6. **Todo entra por PR, documentado.** No hay pushes directos a `main`. Cada PR actualiza la documentación que su cambio afecta.
7. **La evidencia manda.** Nada se marca como hecho si el comando no pasó de verdad. No se afirma desempeño real con datos sintéticos.
8. **Las reglas de seguridad física no se negocian.** Ver sección 9.

## 2. Pirámide de pruebas y qué significa cada nivel

| Nivel | Nombre | Qué prueba | Herramienta (Python / TS) | Cuándo corre |
|---|---|---|---|---|
| L0 | Estático | Formato, lint, tipos, reglas de arquitectura, secretos | ruff, mypy `--strict`, import-linter, gitleaks / eslint, `tsc --strict` | Cada push |
| L1 | Unitario | Una función o clase aislada. Se permite E/S local efímera (SQLite en memoria, directorio temporal); no se permite red, procesos externos ni servicios | pytest + hypothesis / vitest | Cada push |
| L2 | Integración | Un caso de uso o adaptador con SQLite real, mock-cloud real o sistema de archivos real | pytest con fixtures reales | Cada push |
| L3 | Escenario (E2E de dominio) | Un escenario completo (S01–S21) con reloj virtual, replay determinista | runner de escenarios + pytest | Cada push |
| L4 | Inyección de fallas | Crash en mitad de escritura, disco lleno, red caída, 429/500, reloj desfasado | pytest + harness de fallas | Cada PR |
| L5 | E2E de sistema | Edge + mock-cloud + simulador web levantados con Docker Compose; flujos de usuario | Playwright, httpx | Cada PR |
| L6 | Seguridad | SAST, dependencias, contenedores, abuso de API, fuzzing | bandit, semgrep, pip-audit, osv-scanner, trivy, hypothesis/atheris, ZAP | Cada PR y cierre de sprint |
| L7 | Carga y rendimiento | Throughput, latencia p95, soak, backlog de sincronización | k6, pytest-benchmark, harness propio | Cada PR (humo) y cierre de sprint (completo) |
| L8 | Hardware en el lazo (HIL) | Software real sobre hardware real en banco | pytest + fixtures de banco | Fase 2 en adelante |
| L9 | Campo | Camión real, piloto | Telemetría del piloto | Fase 3 |

### 2.1 Cómo se cumple "toda línea tiene test unitario"

- **Cobertura de líneas 100 %** en todo el código Python y TypeScript de producción. CI falla con 99,9 %.
- **Cobertura de ramas 100 %** en `packages/domain` y `packages/contracts`; **≥ 95 %** en el resto.
- La cobertura se mide **solo con tests L1** para el gate unitario. Que una línea la toque un test de integración no cuenta como test unitario.
- La cobertura sola se puede engañar con tests que no verifican nada, por eso se exige además **mutation testing**: puntaje de mutación **≥ 90 %** en `packages/domain` y **≥ 80 %** en el resto (mutmut / Stryker). Un mutante sobreviviente sin justificación es un hallazgo.
- `# pragma: no cover` o `/* istanbul ignore */` solo con comentario que explique por qué, enlazado a una excepción aprobada en el PR. El adversario revisa cada uno.

### 2.2 Cómo se cumple "toda función que funciona tiene test de integración"

- Cada **caso de uso público** (servicio de aplicación), cada **puerto** y cada **adaptador** tiene al menos un test L2. Las funciones internas de un caso de uso quedan cubiertas por el test L2 de ese caso de uso más sus propios tests L1. *Esta interpretación de "toda función que funciona tiene test de integración" fue aprobada por ian el 13 de noviembre de 2026 (decisión 2 del PR #1).*
- Se mantiene una **matriz de trazabilidad** en [`docs/trazabilidad/MATRIZ.md`](../trazabilidad/MATRIZ.md) (creada en el Sprint 1 y verificada en CI por `tools/check_traceability.py`): requisito o invariante → caso de uso → tests L1/L2/L3/L5 que lo cubren. Un caso de uso sin fila en la matriz bloquea el merge.
- Un test de integración no usa mocks del componente que está probando. Puede usar los dobles oficiales del proyecto (reloj virtual, mock-cloud, fuentes simuladas), que a su vez tienen sus propios tests.

### 2.3 Cómo se cumple "todo tiene E2E"

- Cada escenario S01–S21 es un E2E de dominio (L3) que corre en CI.
- Cada endpoint HTTP (edge local y mock-cloud) tiene un E2E de contrato que lo llama por la red.
- Cada pantalla o flujo del simulador tiene un E2E en Playwright.
- Un E2E verifica resultado observable (estado, incidente, outbox, respuesta HTTP, pantalla), nunca detalles internos.

## 3. Flujo de trabajo de un cambio

```text
Issue / tarea del roadmap
   │
   ├─ 1. Plan corto en el issue o PR (alcance, archivos, riesgos, incógnitas)
   ├─ 2. Tests de especificación escritos por un agente distinto al autor (cuando aplique, ver 3.1)
   ├─ 3. Autor implementa + tests L1/L2 propios, en una rama
   ├─ 4. CI verde (todos los gates)
   ├─ 5. Revisión adversarial independiente (≥ 1 agente; ≥ 2 en zonas críticas)
   ├─ 6. Autor corrige; un adversario nuevo verifica cada corrección
   ├─ 7. Registro de hallazgos en docs/revisiones/PR-XXXX.md y resumen en el PR
   └─ 8. ian revisa y fusiona (squash). Nadie más fusiona.
```

### 3.1 Tests de especificación

Para **toda zona crítica** (§3.2) un agente que **no** es el autor escribe primero los tests de aceptación a partir de la documentación (escenarios, invariantes, protocolo). Es obligatorio, no opcional, y no lo decide el autor. El autor implementa contra esos tests y no puede modificarlos; si cree que un test está mal, lo reporta y decide ian. Esto evita que el autor escriba tests a la medida de su propio código.

### 3.2 Zonas críticas

Requieren **dos adversarios independientes** y revisión explícita de ian:

- `packages/domain` (reducer de estados, motor de reglas, invariantes de seguridad).
- Journal, inbox/outbox, migraciones SQLite.
- Identidad, autenticación, credenciales, cifrado de evidencia, manejo de llaves.
- Ingesta del mock-cloud y aislamiento de tenants.
- Cualquier cosa que toque límites de hardware (Fase 2+).
- Contratos y schemas (`packages/contracts`) y escenarios.
- La propia metodología, los gates de CI, sus scripts (`tools/`) y este documento.

En el roadmap, cada sprint que toca una zona crítica lo indica con **(zona crítica: 2 adversarios)**.

### 3.3 Independencia del proceso

El autor no controla su propia revisión:

- La **zona y los enfoques** de cada adversario salen del sprint en el roadmap y de los archivos que toca el diff, no de lo que el autor elija. El adversario puede ampliar el alcance si lo ve necesario.
- La **salida literal** de cada adversario y de cada verificador se guarda sin editar en `docs/revisiones/PR-NNNN/`. El resumen que escribe el autor en `PR-NNNN.md` debe poder contrastarse con esa salida.
- Solo **ian** puede marcar un hallazgo como *Rechazado* o un test rojo como *inválido*.
- El **verificador** es siempre una sesión distinta del autor y del adversario que encontró el hallazgo.
- Quién lanza los agentes (el autor, el coordinador o ian) no cambia estas reglas.

## 4. Ramas, commits y PRs

### 4.1 Ramas

- `main` está protegida: solo se modifica por PR fusionado por ian.
- Nombre: `<tipo>/sprint-<NN>-<descripcion-corta>`, por ejemplo `feat/sprint-02-event-journal`, `fix/sprint-03-reducer-panic-order`, `docs/sprint-00-fundacion`.
- Una rama, un objetivo. Un PR grande se divide.

### 4.2 Commits

Formato [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/), mensaje en español:

```text
<tipo>(<ámbito>): <resumen en imperativo, ≤ 72 caracteres>

<cuerpo: qué y por qué, no cómo>

Refs: #<issue>
```

Tipos: `feat`, `fix`, `test`, `docs`, `refactor`, `perf`, `build`, `ci`, `chore`, `security`. Ámbitos: `domain`, `contracts`, `edge`, `simulator`, `mock-cloud`, `adapters`, `vision`, `maintenance`, `ci`, `docs`, `hw`.

### 4.3 Pull requests

- Usan la plantilla [`.github/pull_request_template.md`](../../.github/pull_request_template.md) completa. Una sección que no aplica dice "No aplica" y por qué.
- Tamaño objetivo: ≤ 400 líneas de código de producción cambiadas (tests y docs aparte). Más grande requiere justificación.
- Merge por **squash**. El título del PR es un Conventional Commit.
- El PR incluye: comandos ejecutados y su resultado real, cobertura, puntaje de mutación, resultado de seguridad y carga, resumen de hallazgos adversariales con su estado.

## 5. Definición de Hecho (DoD)

Un cambio está **hecho** solo cuando se cumple todo lo que ya esté **vigente** según la columna *Desde* de [QUALITY_GATES.md](QUALITY_GATES.md) y de la tabla de invariantes (§9). Lo no vigente se marca "No aplica todavía (desde Sprint N)" en el PR:

- [ ] Criterios de aceptación del issue o del sprint cumplidos y demostrados.
- [ ] Tests L1 con 100 % de líneas y el umbral de ramas de su paquete.
- [ ] Puntaje de mutación sobre el umbral del paquete.
- [ ] Tests L2 para cada caso de uso, puerto o adaptador nuevo o cambiado.
- [ ] E2E (L3 y/o L5) para cada capacidad visible nueva o cambiada.
- [ ] Inyección de fallas (L4) para todo cambio en persistencia, sincronización o reloj.
- [ ] Gates de seguridad (L6) en verde, sin hallazgos altos o críticos abiertos.
- [ ] Prueba de carga (L7) de humo en verde según G19 y la regla de regresión de QUALITY_GATES §0.
- [ ] Revisión adversarial completa; todos los hallazgos críticos y altos cerrados y verificados por un adversario distinto.
- [ ] Documentación actualizada: ADR si hay decisión de arquitectura, contrato si cambia un evento o API, escenarios si cambia comportamiento, modelo de amenazas si cambia la superficie de ataque, matriz de trazabilidad.
- [ ] Invariantes de seguridad física intactas (sección 9) y su test de arquitectura en verde.
- [ ] Sin secretos, credenciales ni datos personales reales en el repo.
- [ ] ian aprobó y fusionó.

### 5.1 Definición de Hecho de un sprint

- [ ] Todos los PRs del sprint fusionados con su DoD.
- [ ] Informe de cierre en `docs/sprints/SPRINT-NN.md`: objetivo, entregado, no entregado y por qué, métricas (cobertura, mutación, seguridad, carga), hallazgos adversariales, riesgos nuevos, incógnitas resueltas o nuevas.
- [ ] Prueba de carga completa del sprint ejecutada y comparada con la línea base anterior.
- [ ] Barrido de seguridad completo del sprint (SAST, dependencias, contenedores, secretos, abuso de API) y modelo de amenazas revisado.
- [ ] [ROADMAP.md](../roadmap/ROADMAP.md) e [INCOGNITAS.md](../roadmap/INCOGNITAS.md) actualizados.
- [ ] ian firma el cierre.

## 6. Documentación obligatoria

| Cambio | Documento que se actualiza |
|---|---|
| Decisión de arquitectura, librería nueva, cambio de stack | ADR nuevo en `docs/arquitectura/adr/` |
| Evento, campo, API | `docs/contratos/` y schema en `packages/contracts/schemas/` |
| Comportamiento del motor de reglas | `docs/simulador/ESCENARIOS.md` y el escenario afectado |
| Superficie de ataque, datos, credenciales | `docs/seguridad/MODELO_AMENAZAS.md` y `REGISTRO_RIESGOS.md` |
| Incógnita resuelta | `docs/roadmap/INCOGNITAS.md` |
| Fin de sprint | `docs/sprints/SPRINT-NN.md` |

El código público lleva docstrings con tipos; los comentarios explican el *por qué*, no el *qué*.

## 7. Trabajo con agentes de IA

- Toda sesión de Claude empieza leyendo [`CLAUDE.md`](../../CLAUDE.md), este documento y el sprint activo del roadmap.
- Una sesión es **autora** o **adversaria** en un PR, nunca ambas.
- Una sesión no fusiona PRs, no desactiva tests, no baja umbrales y no marca como resueltos sus propios hallazgos.
- Bajar un umbral de CI es un cambio de metodología: requiere PR propio, dos adversarios y aprobación de ian.
- Las limitaciones de los agentes se reconocen: varios agentes del mismo modelo comparten puntos ciegos. Por eso la revisión adversarial se complementa con herramientas automáticas (mutación, fuzzing, SAST), con la revisión de ian y con revisiones externas de especialistas en las compuertas de fase (ver [MVP_Y_FASES.md](../producto/MVP_Y_FASES.md)).

## 8. Ambientes

| Ambiente | Para qué | Datos |
|---|---|---|
| Local (Windows + WSL2 + Docker Compose) | Desarrollo y demo | Sintéticos |
| CI (GitHub Actions, linux/amd64; arm64 por QEMU o runner ARM) | Gates | Sintéticos |
| Banco (Fase 2) | HIL con Raspberry Pi y sensores reales | Sintéticos y de banco |
| Piloto (Fase 3) | Camiones reales | Reales, con consentimiento y retención definida |

Nunca se usan credenciales ni datos de producción de TruckBI en local o CI.

## 9. Invariantes de seguridad física (no negociables)

Cada una tiene un test automático que corre en cada PR desde el sprint indicado:

| ID | Invariante | Cómo se verifica | Desde |
|---|---|---|---|
| INV-01 | No existe ningún puerto, adaptador, endpoint ni comando de actuación sobre el vehículo: corte de motor, inhibición de arranque, bloqueo de puertas, interferencia RF, escritura CAN/J1939, **órdenes al Teltonika** ni **llamadas a funciones de inmovilización de TruckBI o de terceros**. | (a) Test de arquitectura: import-linter, búsqueda de símbolos y dependencias prohibidas (librerías de escritura CAN, etc.). (b) Toda salida del edge (HTTP, serial, sockets) pasa por un puerto de salida instrumentado; el test verifica en todos los escenarios que cada mensaje enviado pertenece a una lista permitida de tipos que no actúan, y que el adaptador del Teltonika solo envía ACK de lectura. (c) El adaptador de nube tiene una lista negativa de rutas (inmovilización, comandos) con test. | Sprint 1 (a); Sprint 4 (b, c para nube); TB-3 y Sprint H5 (Teltonika y TruckBI) |
| INV-02 | La pérdida de señal (GNSS, celular o ambas), o la ausencia de latidos en la nube, por sí sola nunca produce `ALERT`, `INCIDENT` ni un robo confirmado, ni en el edge ni en la nube. Solo cuenta como "otra evidencia" la de la lista cerrada de ADR-0010 (regla 2), que excluye todo lo que es consecuencia de la propia pérdida de señal. | Escenarios S04, S05, S06, S15, S20 con `final.security: NORMAL` y `security_never: [ALERT, INCIDENT]` (exigido por el schema de escenarios) + test de propiedades: ninguna secuencia formada solo por `connectivity.*`, latidos ausentes y fallas de sensor por enlace llega a `ALERT` o `INCIDENT` + validación en el ingest de la nube: todo incidente y toda escalada de seguridad a `ALERT` o `INCIDENT` tiene al menos una fuente de la lista cerrada de ADR-0010 regla 2, del mismo vehículo (alineado en el PR #13, ADV-0013-51/52). | Sprint 3 (edge); Sprint 4 (nube) |
| INV-03 | Todo incidente y todo cambio de estado de seguridad se puede rastrear hasta los eventos fuente que lo causaron; todo cierre se rastrea hasta una acción humana (`incident.action`). | Schema (fuentes obligatorias, cierre exige `action_event_id`) + test de propiedades: toda traza apunta a eventos existentes en el journal, sin ciclos, sin incluirse a sí misma. | Sprint 3 |
| INV-04 | Repetir la misma secuencia de eventos produce exactamente el mismo estado. | Replay ×3 de cada escenario con hash de estado + test de propiedades con semillas aleatorias. | Sprint 2 (journal); Sprint 3 (estado) |
| INV-05 | Entregas duplicadas a la nube no duplican efectos. | Tests de idempotencia en mock-cloud y en el outbox. | Sprint 4 |
| INV-06 | Ninguna decisión de seguridad depende de la nube ni de un modelo de ML. El ML solo aporta evidencia. Única excepción, y solo en la dirección segura: **cerrar** un incidente requiere al operador por la nube; sin nube el incidente sigue abierto. Ninguna decisión que cierre o suprima un incidente puede tomarse sin esa acción humana. *Redacción ajustada en el Sprint 0 y aprobada por ian el 13 de noviembre de 2026 (decisión 6 del PR #1).* | Escenarios offline + test de arquitectura (el dominio no importa adaptadores de nube ni de visión) + escenario S21: una detección de persona sola no cambia el estado de seguridad. | Sprint 1 (arquitectura); Sprint 3 (S21) |
| INV-07 | Ningún evento, log ni archivo del repo contiene PIN, UID crudo de NFC, datos biométricos, nombre ni documento del conductor. | El schema **solo mitiga**: bloquea campos no declarados y fija formatos (`driver_ref` = `drv-` + 32 hex). Se verifica además con: test de propiedades que inyecta PIN y UID conocidos en el flujo de identidad y busca esos valores en todos los eventos, logs y archivos producidos; reglas de gitleaks propias (G14). | Sprint 0 (schema, gitleaks); Sprint 6 (propiedades) |

Si cualquier persona o agente pide implementar algo que viole INV-01, se documenta como estudio futuro de seguridad funcional y **no** se implementa. Ver [ADR-0007](../arquitectura/adr/0007-aislamiento-actuadores.md).
