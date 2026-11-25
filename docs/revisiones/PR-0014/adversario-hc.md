# Revisión adversarial PR #14 (commit a17029e), enfoques H y C

- Zona: `apps/investor-site` (sitio para inversionistas).
- Diff revisado: `git diff origin/main...HEAD` (26 archivos, +7.239).
- Referencias contrastadas: CLAUDE.md, METODOLOGIA §9, PRUEBAS_ADVERSARIALES §5–6, MVP_Y_FASES, ROADMAP, INCOGNITAS, ADR-0007, ADR-0010, ADR-0016, HARDWARE.md, ESCENARIOS.md, SPRINT-03.md, REGISTRO_RIESGOS.md y el reducer real (`packages/domain/src/guardian_domain/{rules,reducer}.py`).
- Tests adversariales: `/tmp/claude-0/adv-0014-hc/adv-0014-hc.test.ts`, fuera del repo. No modifiqué el repo.
- Comando: `cd /home/claude/truckbi-security/apps/investor-site && pnpm exec vitest run --root /tmp/claude-0/adv-0014-hc --dir /tmp/claude-0/adv-0014-hc`
- Resultado real: **7 tests, 7 fallan** (detalle en cada hallazgo).
- La suite del autor (`pnpm test`) da 57 de 57 en verde y 100 % de cobertura. Por eso los hallazgos 01 a 03 no los detecta: sus tests fijan el comportamiento equivocado.

---

### ADV-0014-01: en la demostración, un evento de pérdida de señal sube la seguridad. El reducer real y ADR-0016 lo prohíben

- Severidad: **Alta**
- Enfoque: C (INV-02) y H
- Veredicto: CONFIRMADO
- Ubicación: `src/lib/guardian-sim.ts`, `escalate()` y `signalChange()`, que llama a `escalate` en cada `cellular_*`/`gnss_*`. El test del autor `tests/unit/guardian-sim.test.ts` («la evidencia previa sube la seguridad cuando luego cae la señal») fija este comportamiento como correcto.
- Reproducción:
  - Test `ADV-0014-01`: `step(run(["power_main_lost"]), "gnss_lost")` → `SUSPICIOUS`, cuando se esperaba que la seguridad no cambiara (`NORMAL`).
  - La búsqueda exhaustiva a 4 pasos encuentra, entre otras, `cellular_lost > cellular_restored > power_main_lost > cellular_lost: NORMAL->SUSPICIOUS`.
  - Contradicciones textuales:
    - ADR-0016 decisión 2: «Un evento de señal (`connectivity.*`) no mueve el reloj de reglas ni aplica vencimientos: cambia solo la conectividad (ADR-0010 regla 2)».
    - ADR-0016 decisión 3: «La evidencia es la misma con o sin pérdida de señal. […] La señal no entra nunca a la lista, así INV-02 se cumple por construcción».
    - `reducer.py:883`: «un evento de señal cambia solo la conectividad».
    - Frente a eso, el sitio, en el mismo paso, muestra la regla «Pérdida de señal solo cambia la conectividad (INV-02)» y el resultado «la seguridad pasa a SUSPICIOUS».
  - `escalate()` además codifica «dos [evidencias] a ALERT» como consecuencia de la señal degradada. Lo afirma el test del autor «una evidencia con señal degradada lleva a SUSPICIOUS y dos a ALERT».
- Impacto: la pieza interactiva que el sitio presenta como «versión simplificada de las reglas v1 del sistema» enseña al inversionista justo el acoplamiento que ADR-0016 eliminó: que perder señal es lo que convierte evidencia en sospecha. El log se contradice a sí mismo en el mismo renglón. No afecta al camión, pero es un resultado incorrecto en el caso más realista de la demo, sobre la invariante central del producto.
- Corrección propuesta:
  - Que las acciones de señal cambien solo `cellular`/`gnss` y nunca llamen a `escalate`.
  - Que la escalada ocurra al llegar la evidencia, con o sin señal (R-003/R-004), como en ADR-0016 d3.
  - Agregar una propiedad: ninguna acción de señal cambia `security`, desde cualquier estado alcanzable.

### ADV-0014-02: el corte de energía con el vehículo desatendido sigue en NORMAL; el sistema real lo lleva a ALERT (R-005)

- Severidad: **Media**
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: `src/lib/guardian-sim.ts`, caso `power_main_lost`. El test del autor «el corte sin pérdida de señal queda como evidencia sin cambiar la seguridad» lo fija.
- Reproducción:
  - Test `ADV-0014-02`: `step(INITIAL_STATE, "power_main_lost")` (conductor no autenticado, que la demo trata como desatendido, igual que en la regla de puerta) → `NORMAL`. Se esperaba `ALERT`.
  - Con el conductor autenticado → `NORMAL`. Se esperaba `SUSPICIOUS` (R-003).
  - Textos de referencia:
    - `rules.py`: `Rule("R-005", … "corte de energía principal desatendido lleva a ALERT")`.
    - ADR-0016 d3: «Pánico (R-001), puerta desatendida (R-002 …) y corte de energía desatendido (R-005) no necesitan una segunda evidencia».
    - Lo que muestra el sitio: «Queda registrado como evidencia; la seguridad sigue en NORMAL.»
- Impacto: un corte de energía en un camión estacionado y sin conductor es un patrón realista de robo. La demo muestra que Guardian no reacciona, lo que subestima el sistema real y contradice sus reglas v1.
- Corrección propuesta: modelar R-005 (desatendido → `ALERT` con incidente `power_cut`) y R-003 (atendido → `SUSPICIOUS`).

### ADV-0014-03: el operador «cierra» una sospecha sin incidente: SUSPICIOUS → RECOVERY, una transición prohibida

- Severidad: **Media**
- Enfoque: H y C (ADR-0010 regla 5)
- Veredicto: CONFIRMADO
- Ubicación: `src/lib/guardian-sim.ts`, caso `operator_close`. Solo excluye `NORMAL` y `RECOVERY`.
- Reproducción:
  - Test `ADV-0014-03`: desde `SUSPICIOUS` con `incident === null`, `operator_close` → `RECOVERY`. Después, `operator_confirm` muestra «El incidente queda cerrado y auditado» sin que haya existido ningún incidente.
  - `rules.py` `_ALLOWED` solo permite `ALERT→RECOVERY` e `INCIDENT→RECOVERY` (R-007). `(SUSPICIOUS, RECOVERY)` no está, así que es prohibida («los que no están arriba son prohibidos»). La salida real de `SUSPICIOUS` es R-006, por vencimiento de la evidencia.
- Impacto: la demo muestra un cierre humano de algo que no es un incidente y registra «incidente cerrado» sin incidente. Eso contradice INV-03: «todo cierre se rastrea hasta una acción humana sobre un incidente».
- Corrección propuesta: `operator_close` solo actúa si `incident !== null` y `security ∈ {ALERT, INCIDENT}`.

### ADV-0014-04: con el pánico sin señal, el sitio dice que «el operador recibe el aviso»

- Severidad: **Media**
- Enfoque: C (INV-06, nube) y H
- Veredicto: CONFIRMADO
- Ubicación: `src/lib/guardian-sim.ts`, caso `panic_pressed`, texto fijo.
- Reproducción:
  - Test `ADV-0014-04`: `run(["cellular_lost","gnss_lost"])` y luego `panic_pressed` muestra «INCIDENT en modo silencioso. La cabina no muestra nada; el operador recibe el aviso.»
  - La misma demo, en `operator_close`, reconoce que sin enlace celular nada llega («La orden firmada del operador no llega sin enlace celular»).
- Impacto: en el escenario que la demo invita a probar («Apague la señal… presione el pánico»), el sitio afirma que el aviso llega al operador. Le da al inversionista una garantía de entrega inmediata que la arquitectura no tiene: el incidente queda en el outbox hasta que vuelve la red, y el Sprint 4 aún no está terminado. También es inconsistente con la propia demo.
- Corrección propuesta: condicionar el texto («el operador recibe el aviso en cuanto haya enlace; mientras tanto queda en el outbox»).

### ADV-0014-05: los precios del hardware (USD 600–1.000 por kit y 600–1.200 por unidad) se atribuyen a la BOM de HARDWARE.md, que no tiene ningún precio

- Severidad: **Media**
- Enfoque: H (cifra sin respaldo, con fuente que no la contiene)
- Veredicto: CONFIRMADO
- Ubicación:
  - `src/data/costs.ts`, F2 «Tres kits de banco…», nota «USD 600 a 1.000 por kit, BOM candidata».
  - `src/data/costs.ts`, F3 «USD 600 a 1.200 por unidad a bajo volumen».
  - `README.md` §Modelo de costos: «**Hardware**: BOM candidata de `docs/hardware/HARDWARE.md`, USD 600 a 1.000 por kit de banco…».
  - `index.astro` §Supuestos: «Hardware a precios de lista de la BOM candidata».
- Reproducción:
  - `grep -rn "USD" docs --include=*.md | grep -v revisiones` solo devuelve el objetivo «USD 350–700», en HARDWARE.md §3, R11 y U-04.
  - HARDWARE.md §2 (BOM candidata) no tiene columna de costo, e INCOGNITAS U-04 dice: «BOM real: componentes, costos en Colombia, proveedores… Abierta».
  - No existen «precios de lista de la BOM candidata».
- Impacto: un inversionista lee como respaldados por la documentación unos precios que son supuestos del autor. Esos precios entran en COP 19–36 M del total.
- Corrección propuesta: rotularlos como «supuesto del autor, sin cotizar (U-04)» y quitar la atribución a HARDWARE.md.

### ADV-0014-06: el selector de tasa de cambio deja fijos en COP los rubros que el modelo define en USD

- Severidad: **Baja**
- Enfoque: H (coherencia interna del modelo)
- Veredicto: CONFIRMADO
- Ubicación: `src/data/costs.ts` (extras F2 y F3 precalculados a 4.000 COP/USD) y `src/components/CostExplorer.tsx` (convierte todo con la tasa elegida).
- Reproducción:
  - Test `ADV-0014-06`: con la tasa en 5.000, «Tres kits» (USD 1.800–3.000 según su propia nota) se muestran como `US$1 mil` a `US$2 mil`.
  - La nota de la misma fila sigue diciendo «USD 600 a 1.000 por kit».
- Impacto: al mover la tasa, el modelo se contradice a sí mismo en la misma fila. El hardware importado debería encarecerse en COP al subir la tasa, y el modelo hace lo contrario en USD.
- Corrección propuesta: guardar esos rubros en USD y convertirlos a COP con la tasa elegida, o declarar que la tasa no los afecta.

### ADV-0014-07: el sitio afirma en presente capacidades que aún no existen

- Severidad: **Media**
- Enfoque: H
- Veredicto: CONFIRMADO, por cita
- Ubicación y citas:
  - `index.astro` §Proyecto, «Documenta»: «Los clips de video del incidente se cifran con llaves que no viven en el disco.» Hero: «guarda la evidencia cifrada dentro del vehículo».
    - Su propio `content.ts` dice: Evidencia cifrada, Sprint 7, `pending`.
    - KeyStore simulado: «En software (solo desarrollo)».
    - F2-08 (llaves en elemento seguro) es criterio de Fase 2.
  - «Reporta»: «Al volver la señal, cada incidente llega a la nube una sola vez, sin pérdidas ni duplicados.» El Outbox está en el Sprint 4, `active`. INV-05 se exige «Desde Sprint 4». F1-05 (72 h offline) no se ha demostrado.
  - «Lo que Guardian nunca hace… Son reglas del diseño, verificadas por tests en cada cambio», que incluye «ni envía órdenes al Teltonika».
    - METODOLOGIA §9, INV-01: (b) «el adaptador del Teltonika solo envía ACK de lectura» es de «TB-3 y Sprint H5», y (c), la lista negativa de rutas de nube, es del Sprint 4.
    - Hoy solo existe INV-01 (a), el test de arquitectura sin puertos de actuación.
  - `Assembly3D.tsx`: «Batería de respaldo y BMS: Mantiene el equipo con el camión apagado», cuando la autonomía no está medida (F2-06).
- Impacto: el pie del sitio dice «Ninguna cifra afirma desempeño en campo», pero el cuerpo describe como hechos funciones de los Sprints 4, 7 y H4–H5. Para un inversionista, esa es la diferencia entre «diseñado» y «hecho».
- Corrección propuesta: redactar en futuro o como diseño («se cifrarán… Sprint 7»), y decir que lo verificado hoy es INV-01 (a).

### ADV-0014-08: el costo «para dimensionar la inversión» incluye trabajo ya hecho, y las duraciones no salen de la derivación que declara

- Severidad: **Media**
- Enfoque: H (supuestos del modelo)
- Veredicto: CONFIRMADO, por cita y aritmética
- Ubicación: `src/data/costs.ts` (F1 `months: [5, 6]`, F2 `[4, 5]`), `README.md` §Duración e `index.astro` §Costos y §Supuestos.
- Reproducción:
  - El sitio dice «Alcance idéntico al roadmap: 12 sprints de software» y «rango para dimensionar la inversión». Pero los Sprints 0 a 3 ya están cerrados (ROADMAP: «✓ PR #1 … #10 y #11»), y el mismo sitio muestra «Sprint 4 de 12». En ningún lugar se dice que el total incluye ese trabajo ya ejecutado.
  - Derivación del README: «Fase 1, 5 a 6 meses (12 sprints de 1 a 2 semanas)». Pero 12 × 1–2 semanas son 12–24 semanas, es decir 2,8–5,5 meses: el bajo (5) queda casi en el máximo nominal y el alto (6) lo excede.
  - En Fase 2, «7 sprints» son 1,6–3,2 meses frente a 4–5 meses en el modelo. El «con compras» no cuantifica la diferencia.
  - Por otro lado, el «Escenario bajo: menos meses» no corresponde a la cota baja del roadmap.
- Impacto: el rango de COP 1.692–3.443 M se puede leer como necesidad de inversión pendiente, cuando incluye una parte ya hecha. Y los meses, que son el multiplicador principal, no se pueden reproducir desde el supuesto escrito.
- Corrección propuesta: separar «costo total contrafactual» de «costo restante desde el Sprint 4», y escribir el supuesto real de meses (por ejemplo, velocidad de un equipo externo con incorporación, compras y plazos de laboratorio).

### ADV-0014-09: «la misma exigencia de pruebas» no está costeada

- Severidad: **Baja**
- Enfoque: H
- Veredicto: PLAUSIBLE (es un juicio sobre la suficiencia del supuesto)
- Ubicación: `index.astro` §Costos, «con el mismo alcance y la misma exigencia de pruebas», y el equipo de `costs.ts`.
- Reproducción:
  - METODOLOGIA y ROADMAP exigen que el autor nunca se valide a sí mismo, al menos dos adversarios independientes en zona crítica (casi todos los sprints) y verificadores distintos del autor. El Sprint 3 usó «dos adversarios y 10 verificadores».
  - El modelo no tiene un rubro de revisión independiente: solo QA de 0,5–1 FTE y seguridad de 0,2–0,3 FTE.
  - Tampoco cubre el Sprint 10 (visión/ML) ni la visita de inspección F2-10.
- Impacto: posible subestimación sistemática bajo una promesa explícita de paridad de exigencia.
- Corrección propuesta: agregar el rubro de revisión independiente, o retirar «la misma exigencia de pruebas».

### ADV-0014-10: los textos de la BOM se apartan de HARDWARE.md

- Severidad: **Baja**
- Enfoque: H
- Veredicto: CONFIRMADO, por cita
- Ubicación: `src/data/content.ts` `BOM`.
- Reproducción:
  - Lector NFC. Sitio: `candidate: "DESFire EV3 o NTAG 424 DNA"`, que son credenciales, no lectores. HARDWARE.md §2: «Clase PN532 o lector compatible con DESFire EV3 / NTAG 424 DNA».
  - El sitio omite «Enfriamiento: Activo (Prueba térmica F2-04)» y la fuente de banco certificada, que sí están en la BOM candidata de HARDWARE.md §2.
- Impacto: un lector técnico del inversionista encuentra un error de categoría, y la lista no es la BOM que dice citar.
- Corrección propuesta: copiar el candidato del lector y los ítems omitidos tal como están en HARDWARE.md.

### ADV-0014-11 (fuera del enfoque): los tests del sitio no corren en CI y no hay mutation testing

- Severidad: **Media**
- Enfoque: H (metodología declarada) y G08
- Veredicto: CONFIRMADO
- Ubicación: `.github/workflows/ci.yml` (no hay ningún paso `pnpm` ni de `apps/investor-site`) y `apps/investor-site/package.json` (sin Stryker).
- Reproducción:
  - `grep -n "pnpm\|investor" .github/workflows/*.yml` no devuelve nada.
  - QUALITY_GATES G08 exige «≥ 80 % en el resto», y CLAUDE.md exige «mutation testing sobre el umbral».
  - El README del sitio promete un «umbral de 100 %», pero ese umbral solo se cumple si alguien corre `pnpm test` a mano. Lo mismo pasa con el E2E y con axe.
- Impacto: una regresión del contenido o de la demo (por ejemplo, que se reintroduzca el hallazgo 01 después de corregirlo) pasaría sin que lo detecte ninguna compuerta automática.
- Corrección propuesta: agregar un job de CI para `apps/investor-site` con `check`, `test`, `build` y `e2e`, y Stryker sobre `src/lib` y `src/data` con el umbral de G08.

---

## Lo que intenté y no encontró problema

- **Actuación (INV-01, ADR-0007).** Revisé `content.ts`, `index.astro`, `Assembly3D`, `HeroScene` y `PortsSwap` buscando relé, actuador, bloqueo, motor, inmovilización y CAN. No hay ningún texto ni lógica que sugiera actuar sobre el vehículo. El roadmap repite que la inhibición de arranque sería un proyecto aparte, igual que ROADMAP y ADR-0007. Ningún puerto de `PORTS` es de salida.
- **Conductor y cierre.** La demo nunca deja al conductor sacar la seguridad de `INCIDENT`, y la búsqueda del autor a 5 pasos lo confirma. Sin celular, `operator_close` y `operator_confirm` no cambian nada, en la dirección segura.
- **Pérdida de señal sola.** Ninguna secuencia formada solo por acciones de señal sale de `NORMAL`, ni en la búsqueda del autor a 6 pasos ni en la mía. El problema de ADV-0014-01 es la combinación de señal con evidencia previa.
- **ML.** El sitio no atribuye decisiones a ML. El Sprint 10 aparece como experimento que no bloquea, igual que en ROADMAP.
- **Criterios de salida de las tres fases.** Coinciden con F1-01…F1-13, F2-01…F2-09 y F3-01…F3-09 de MVP_Y_FASES: 21 escenarios, 1.000 kill -9, 72 h, 500 cortes, 8 h a 60 °C (provisional), 99 % de clips, 0 incidentes, ≥ 99 % de disponibilidad, simulacros al 100 %.
- **Estado de los sprints.** Sprint 4 activo y 0 a 3 cerrados, igual que la línea «Sprint activo» de ROADMAP. Los nombres de H0–H6 y C0–C5 coinciden.
- **Cifras del repositorio.** 4.023 tests (SPRINT-03 L1), 100 % de líneas y ramas, 17 ADR numerados (0001–0017) y 21 escenarios (S01–S21 en ESCENARIOS.md). Nota informativa: tres ADR siguen con «Estado: Propuesto» en el repo aunque se fusionaron. Es desfase de la documentación, no del sitio.
- **Meta de USD 350–700.** Está bien rotulada como no validada (R11).
- **Aritmética del modelo.** Los totales del README (1.692 / 3.443) los recalcula el código y los fija un test. Las fórmulas (tarifa × FTE × meses, más extras, más contingencia de 15/20 %) son coherentes, y los kits (3 × 600–1.000 × 4.000) y las unidades (5 × 600–1.200 × 4.000) cuadran con sus notas a la tasa por defecto. Las exclusiones (IVA, TruckBI, certificación, 24/7) están declaradas.
- **Tests vacíos.** Los tests del autor verifican valores concretos. El problema no es que no prueben nada, sino que prueban el comportamiento equivocado (hallazgos 01 a 03).

## Lo que no pude revisar y por qué

- **E2E con Playwright y axe.** No los corrí (requieren `build` y `preview`, fuera del enfoque H/C), así que no verifiqué que el texto renderizado coincida con el fuente en móvil.
- **Despliegue en Vercel.** No revisé las cabeceras CSP de `vercel.json` ni la protección de despliegue. Es enfoque de seguridad web, no H/C.
- **Tarifas por perfil.** No validé contra el mercado colombiano 2026 las tarifas (COP 7–42 M por mes) ni los extras de laboratorio y legales. No hay fuente en el repo y no consulté fuentes externas: las trato como supuestos del autor, que el README declara como tales.
- **Las 4.023 pruebas sobre `main`.** No las volví a ejecutar. Acepté la cifra de SPRINT-03.md. El único PR posterior (#12) es solo de documentación.
