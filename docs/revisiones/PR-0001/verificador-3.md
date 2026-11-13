<!-- Salida literal del tercer verificador independiente, sin editar. Verificó el commit 1019704 contra W-01..W-07 y A-01. Las rutas /tmp/... son del entorno de revisión. -->

## Tercera verificación de PR-0001 (53b0fbf → 1019704)

No modifiqué el repo: sin commits y sin push. Trabajé sobre un clon en `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/verif3/clone`. Los scripts y las mutaciones están en `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/verif3/scripts/step.sh` (una réplica del paso de regresión del CI con el binario local en lugar de Docker), `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/verif3/mut/`, `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/verif3/var/` y `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/verif3/noign/`. Antes leí CLAUDE.md, METODOLOGIA.md y PRUEBAS_ADVERSARIALES.md.

**Gates ejecutados en 1019704 (todos en verde):**
- **check-jsonschema 0.39.0:** metaschema ok, 6 ejemplos válidos ok y escenarios ok.
- **`check-invalid-examples.sh`:** 21/21 eventos y 11/11 escenarios inválidos se rechazan con su error esperado (rc=0). El diff no toca schemas, escenarios ni el script.
- **markdownlint-cli2 v0.18.1:** 0 errores en 41 archivos. La versión que fija la acción v25 puede ser otra.
- **`links.py`:** rc=0, sin MISSING.
- **gitleaks 8.30.1:**
  - `git`: 8 commits, no leaks found.
  - `dir`: no leaks found.
  - Sin `.gitleaksignore`: 1 solo hallazgo, con la huella exacta de la excepción.

### Estado por hallazgo

| ID | Veredicto | Evidencia |
|---|---|---|
| W-01 | **VERIFICADO** | `docs/revisiones/PR-0001/verificador-2.md` existe y `links.py` ya no da MISSING. Es idéntico, salvo la cabecera `<!-- … -->` y una línea en blanco, a `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/v2.txt`. Esa cabecera es la misma convención que usan las otras salidas literales. No sé de dónde salió `v2.txt`, así que no puedo garantizar que sea la salida original del verificador 2. Ahora el registro (línea 10) habla de "el commit siguiente", y es un solo commit (1019704), así que es correcto. |
| W-02 | **VERIFICADO (análisis estático)** | `group: docs-ci-${{ github.event_name == 'push' && github.sha \|\| github.ref }}`. Cada push a main tiene un grupo propio, así que ningún push con otro SHA puede dejar su corrida pendiente ni cancelarla. Los PR siguen agrupados por ref y con cancelación. Es el único workflow. QUALITY_GATES:87 ahora dice "control de **detección**, no de prevención". No lo ejecuté en GitHub. |
| W-03 | **VERIFICADO, con un problema nuevo (X-01) y una salvedad (X-02)** | ADR-0012 reconoce que T08 no acota `unknown_credential`, `challenge_failed`, `replay_detected` ni `locked_out`. Define una agregación por motivo y ventana (N individuales y luego un resumen P0 auditable). Pide un test de inundación por cada motivo que verifique que `tamper.detected`, `config.applied` y `maintenance.*` se siguen guardando. T25 y el Sprint 2 están alineados. Los 5 motivos coinciden con el enum del schema (el ADR escribe "PIN incorrecto" por `bad_pin`). Pero la corrección quitó la exclusividad de la sub-reserva de pánico (ver X-01). |
| W-04 | **VERIFICADO** | En el ejemplo, `causation_id` = `action_event_id` = `c2d3e4f5…`, y ese valor ya está en `source_event_ids`. Es el `event_id` de `incident-action-operator-close.json` (`close`, mismo `incident_id`). El ejemplo sigue pasando el schema y no hay `event_id` repetidos. |
| W-05 | **No aplica** (registrado como "Pendiente de ian", no como corregido) | El registro es correcto. Pero `.gitleaksignore:3` todavía afirma sin condición "como el merge es squash, este commit no llega a main", y la línea 4 remite a "(V-04)" cuando el hallazgo ahora es A-01 (ver X-04). |
| W-06 | **VERIFICADO** | El paso replicado da `exit=1 hallazgos=15 PASA`, con un `diff` idéntico a `positivos.expected`. Probé cinco mutaciones de `.gitleaks.toml` y el paso FALLA en todas, porque el `diff` detecta la diferencia: (m1) regex de cédula anterior, 12 hallazgos; (m4) keywords de PIN que nunca coinciden, 13; (m5) sin UID de 20 hex, 14; (m6) sin "de ciudadanía", 14; (m2) regex de PIN inválida, gitleaks no escribe `r.json` y `set -e` corta el paso: falla del lado seguro. Las 15 líneas se detectan con la regla esperada. Problemas menores en X-03. |
| W-07 | **VERIFICADO** | Ningún documento fuera de `docs/revisiones/` dice "S01–S20". ADR-0010:40 ahora habla de "decisión" y de la excepción de INV-06. G10 pide el hash desde el Sprint 3, coherente con INV-04 (Sprint 3, estado). ROADMAP H1 mide P6 contra los umbrales que fija H0. |
| A-01 | **VERIFICADO en lo técnico** | Sin `.gitleaksignore`, gitleaks `git` da exactamente un hallazgo: `2cd7aa0…:docs/revisiones/PR-0001.md:guardian-colombian-id:90`, que es la excepción. El contenido de 2cd7aa0, línea 90, es la fila V-04 con el número. 3d056d4 la quitó. En HEAD el número solo aparece en el fixture y en las salidas literales, que son rutas permitidas. La regex ampliada no agregó hallazgos nuevos en el historial. El registro ya dice que lo encontró el autor y lo deja "Para verificar". No verificable: que no se permitiera reescribir la historia. Queda pendiente el comentario de `.gitleaksignore` (X-04). |

### Fidelidad del registro frente a las salidas literales (sección 4 de verificador-2)

**Corregidas:**
- Los conteos ahora aclaran qué filas el verificador 1 dio por VERIFICADO con salvedades.
- Las filas 04, 21 y 55 mencionan el PARCIAL.
- V-05 está como "Parcial".
- V-10 dice "tras W-07".
- V-11 está como "Pendiente (squash)".
- V-12 menciona W-03 y el tope de 12 h, que ya está en los unitarios del Sprint 6 (ROADMAP:141).
- V-06 cita §7 (PR propio y dos adversarios).
- V-04b pasó a llamarse A-01: hallazgo del autor, "Para verificar".
- La fila 51b ya no sobredeclara gitleaks.
- Los conteos de W (3 medios, 3 bajos, 1 info) y la lista de PARCIAL (V-05, V-10, V-11, V-12) coinciden.

**Desvíos menores que quedan (Info):**
- **(a) Regresión de gitleaks.** El registro dice que el verificador 2 confirmó que el paso "funciona en Actions". La salida literal dice "funcionaría", lo dedujo sin Docker y lo declara en su §5.
- **(b) Controles que no se debilitaron.** El registro omite la salvedad "con una excepción" (ADR-0012/T25). W-03 sí está en la tabla.
- **(c) V-01 y V-07.** La fila V-01 no menciona el residuo de ADR-0010, aunque ya está corregido en W-07. La fila V-07 no dice que esa corrección introdujo W-04.
- **(d) Ámbito de los commits.** V-11 dice que los commits "de esta ronda llevan además ámbito". El único commit es `docs(revisiones):`, y `revisiones` no está en la lista cerrada de ámbitos de METODOLOGIA §4.2. Ver X-05.

### Problemas nuevos introducidos por las correcciones

**ADV-0001-X-01: la sub-reserva de pánico dejó de ser exclusiva**
- Severidad: Media.
- Enfoque: C/D (y E).
- Veredicto: PLAUSIBLE. Es diseño y todavía no hay código.
- Ubicación: ADR-0012:18 y :31; MODELO_AMENAZAS T25.
- Reproducción:
  - En 53b0fbf, la tabla decía "sub-reserva **exclusiva** para `panic.pressed` e `incident.*` que ningún otro tipo puede usar".
  - En 1019704 dice "sub-reserva protegida para todos los tipos P0 salvo `identity.failed`".
  - Ahora `tamper.detected`, `security.state_changed`, `evidence.ready`, `identity.authenticated` y el registro de auditoría comparten la sub-reserva con el pánico.
  - Un atacante con acceso físico puede generar `tamper.detected` sin límite documentado: abrir y cerrar el gabinete, o tapar y destapar la cámara (`camera_occluded`). El antirrebote del ESP32 filtra el rebote, no la repetición deliberada.
  - La única agregación es la de `identity.failed`, y el test de inundación solo prueba `identity.failed`.
- Impacto: una inundación de tamper puede llenar el espacio que antes estaba garantizado para `panic.pressed`. Es justo el escenario de T25, cambiando de tipo de evento.
- Corrección propuesta:
  - Mantener una sub-reserva anidada y exclusiva para `panic.pressed` e `incident.*`.
  - Extender la agregación por ventana, u otro tope, a todo tipo P0 que se pueda disparar desde afuera (`tamper.detected`, y los `security.state_changed` que derivan de él).
  - Agregar un test de inundación de tamper.

**ADV-0001-X-02: la agregación "sin pérdida" pierde el conteo si el proceso muere antes de cerrar la ventana**
- Severidad: Baja.
- Enfoque: D.
- Veredicto: PLAUSIBLE.
- Ubicación: ADR-0012, viñeta "Agregación de `identity.failed`".
- Reproducción, por lectura: los eventos que pasan de N "no se guardan uno a uno" y el resumen se escribe "al cerrar la ventana". Un kill -9 o un corte de energía a mitad de la ventana pierde ese conteo, y el corte de energía es parte de T03.
- Impacto: se pierde la evidencia de un ataque de fuerza bruta, y se contradice "nunca se descarta P0 en silencio".
- Corrección propuesta: persistir el resumen de forma transaccional, escribiéndolo en el primer desborde y actualizándolo después, y agregarlo a los tests L4 del Sprint 2.

**ADV-0001-X-03: la regla de cédula ampliada trata distinto a los números con puntos**
- Severidad: Info.
- Enfoque: E.
- Veredicto: CONFIRMADO.
- Ubicación: `.gitleaks.toml:33`.
- Reproducción: `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/verif3/var/v.txt`.
  - Falsos positivos: la rama con puntos `(?:[0-9]{1,3}\.){1,3}[0-9]{3}` acepta 4 o 5 dígitos, así que `cc 1.234` y `cc 10.100` se detectan. La rama sin puntos exige de 6 a 10.
  - No se detectan: `Cédula de Ciudadanía número N`, `CC Nro. N`, `CC N.º N`, `documento N`, `identificación N`, `"cedula": "N"` y `"documento": "N"`.
- Impacto: ruido menor. La regla sigue siendo heurística, como dice el propio archivo.
- Corrección propuesta: exigir al menos 6 dígitos también en la rama con puntos, por ejemplo `[0-9]{1,3}(?:\.[0-9]{3}){1,3}` con un mínimo de 2 grupos, y valorar si se agregan `n(?:ú|u)mero|nro\.?|n\.º` y los campos JSON.

**ADV-0001-X-04: el comentario de `.gitleaksignore` quedó desactualizado**
- Severidad: Info.
- Enfoque: H.
- Veredicto: CONFIRMADO.
- Ubicación: `.gitleaksignore:3-4`.
- Reproducción: el archivo afirma sin condición que "como el merge es squash, este commit no llega a main" y remite a "(V-04)". El registro ahora dice que eso solo se cumple si ian fusiona con squash (W-05), y la entrada se llama A-01.
- Impacto: el comentario contradice el registro.
- Corrección propuesta: condicionar la frase y remitir a A-01 y W-05.

**ADV-0001-X-05: el ámbito del commit nuevo no está en la lista de §4.2**
- Severidad: Info.
- Enfoque: H.
- Veredicto: CONFIRMADO.
- Ubicación: commit 1019704 y PR-0001.md, fila V-11.
- Reproducción: el título es `docs(revisiones): …`, y METODOLOGIA:115 cierra la lista de ámbitos sin incluir `revisiones`.
- Impacto: la afirmación de V-11 ("llevan ámbito") es literalmente cierta, pero el ámbito no es válido. El impacto real se limita al squash.
- Corrección propuesta: usar `docs(docs)`, o agregar `revisiones` a la lista de ámbitos por el procedimiento de cambio de metodología.

### Lo que no pude verificar

- **Docker y GitHub Actions:** no hay daemon de Docker. El paso de regresión lo repliqué con el binario gitleaks 8.30.1, que es la misma versión, en lugar de la imagen por digest. No ejecuté nada en Actions.
- **Concurrencia en GitHub:** W-02 queda verificado solo por análisis estático de la expresión y por la semántica documentada de los grupos de concurrencia.
- **lychee:** no lo ejecuté. Los enlaces los revisé con `links.py`.
- **markdownlint:** usé markdownlint-cli2 0.18.1. No confirmé que sea la versión que fija la acción v25.0.0.
- **Origen de verificador-2.md:** no sé de dónde salió `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/v2.txt`, así que no puedo garantizar que el archivo del repo sea la salida literal original del verificador 2. Solo confirmé que son idénticos, salvo la cabecera.
- **Squash y reescritura de historia:** el ajuste de métodos de merge del repo (W-05) y si de verdad se prohibió reescribir la historia (A-01).
- **Diseño sin código:** la agregación, las sub-reservas, el bloqueo de PIN, el comportamiento de tamper y la inundación (W-03, X-01, X-02) son diseño, y no hay código que ejecutar.