<!-- Salida literal del verificador independiente, sin editar. Verificó el commit 6a3cc98 contra los hallazgos sobre 71120ed. Las rutas /tmp/... son del entorno de revisión. -->

## Informe de verificación independiente: PR-0001 (71120ed → 6a3cc98)

No modifiqué el repo. Todos los fixtures y herramientas que usé están en `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/verif/`: `ev/` (eventos v01–v13), `sc/` (escenarios w01–w06), `ci/` (casos negativos del script), `gl*/` (pruebas de gitleaks), `tools/links.py` y `bin/gitleaks` 8.30.1 (release oficial).

**Base que reproduje en 6a3cc98:**
- check-jsonschema 0.39.0: metaschema ok, 6 válidos ok, S06 ok.
- `tools/check-invalid-examples.sh`: 19/19 eventos inválidos y 9/9 escenarios inválidos fallan con su error esperado (rc=0).
- markdownlint-cli2 0.24.1: 0 issues en 41 archivos.
- gitleaks `git` sobre todo el historial con `.gitleaks.toml`: "no leaks found".
- Los SHA de las 4 acciones coinciden con sus tags (`git ls-remote`). El digest de la imagen de gitleaks coincide con el del registro. uv 0.11.32 existe.

### 1. Estado de cada hallazgo

| ID | Estado | Evidencia |
|---|---|---|
| 01 | VERIFICADO (en documentación) | INV-01 ampliada con (a)/(b)/(c) en METODOLOGIA:189; también en CLAUDE.md:13, MVP regla 1, ROADMAP Sprint 4, H5:295 y TB-3. Los tests todavía no existen (no hay código). |
| 02 / 54 | VERIFICADO, con sobredeclaración (V-08) | Fixtures adv2 `e17` y adv `ev_*`: se rechazan. `kind: other` eliminado. ADR-0010:26-33 tiene la lista cerrada y la regla para la nube. PROTOCOLO:28 tiene la regla de ingest. S06 afirma `final.security: NORMAL`. Pero el schema **no** exige NORMAL: `w01` (SUSPICIOUS) y `w02` (RECOVERY) pasan. |
| 03 / 50 | VERIFICADO, con huecos (V-01, V-07) | `e08` → "'action_event_id' is a required property". `v06` (el conductor cierra) y `v07` (operador por canal `local`) se rechazan. `v03` (regla + acción a la vez) se rechaza por el oneOf. S08 está redefinido en ESCENARIOS:31. |
| 04 | PARCIAL | Regla global A/B/C en ROADMAP:11 y PRUEBAS §3. Quedan zonas críticas sin marcar (V-09). |
| 05 | VERIFICADO | METODOLOGIA:11 dice "todos los sprints". Sprint 11, H0–H6 y C0–C5 tienen líneas de Seguridad, Carga y Adv. |
| 06 | VERIFICADO (en documentación) | METODOLOGIA §3.3 (líneas 71-79), PRUEBAS §1 y §4.6, PROMPT, plantilla de PR, CLAUDE.md. |
| 07 | VERIFICADO (en documentación) | QUALITY_GATES §0. La máquina concreta sigue pendiente de U-11. Introduce V-06. |
| 08 | VERIFICADO | ROADMAP:83 (el Sprint 1 no afirma estado), :104/:107 (Sprint 3: S01–S07, S10, S21), :131 (el Sprint 5 usa S07) y :95 (S11/S12 por sprint). |
| 09 | VERIFICADO | Columna *Desde* en METODOLOGIA §9 y en QUALITY_GATES. Queda un residuo menor: G10 exige "hash de estado" desde el Sprint 1, cuando todavía no hay reducer. |
| 10 / 65a | VERIFICADO, pero aparece un enlace roto nuevo (V-02) | `PR-0001.md` existe. |
| 11 / 51 | PARCIAL | `ev_raw_uid`, `ev_pin`, `e01`, `e02` y `e03` se rechazan (`^drv-[0-9a-f]{32}$`, `nombre@hash12`). `e04`/`v10` (datos personales en `id` libres) pasan; es el residual 51b. Su control compensatorio ("lo cubre gitleaks") falla para la cédula (V-04). |
| 12 / 53 | VERIFICADO, con sobredeclaración (V-08) | Los 8 `s0*` y los 2 `sc_*` se rechazan. `w05` (gnss desde cámara) se rechaza. |
| 13 | VERIFICADO | Tipos `incident.action`, `maintenance.*`, `security.state_changed` y `config.applied` en el enum (25 tipos). |
| 14 / 58 | VERIFICADO (no se agregaron fixtures de compatibilidad hacia adelante) | ADR-0008:10-16 y PROTOCOLO §3.5. `e13` se rechaza por el patrón `^1\.(0\|[1-9][0-9]{0,2})$`. `e12` sigue rechazándose; ahora está documentado. |
| 15 | VERIFICADO | QUALITY_GATES:5, ROADMAP:98, H0:237, F2-02 y F2-04 (P6). Residuo: H1:247 todavía lista "umbrales de carga propios de la Pi". |
| 16 | VERIFICADO | METODOLOGIA:21. |
| 17 | VERIFICADO | grep de `\b(S[0-9]\|T[1-3])\b` fuera de las revisiones: 0 coincidencias ambiguas. |
| 18 | VERIFICADO | F1-05 (30 días), S21 en el Sprint 3, monitor de latidos en el Sprint 4, compactación P2 en ADR-0012. |
| 19 | VERIFICADO | MVP: la Fase 2 solo exige la Fase 1 cerrada. Los requisitos de instalación pasan a salida de C0. |
| 20 | VERIFICADO | ROADMAP:65 y SPRINT-00 dicen "solicitada". |
| 21 | PARCIAL | Existe el job `main-via-pr`, pero se puede evadir (V-05). |
| 22 / 65d | PARCIAL | La rama es `docs/sprint-00-fundacion`. El commit 6a3cc98 usa el ámbito `sprint-00`, que no está en la lista de §4.2, y no lleva `Refs:` (V-11). |
| 23 | VERIFICADO (en documentación) | INV-01 (b): puerto de salida instrumentado. |
| 24 / 52 | VERIFICADO | El script nuevo sobre c1/c2/c3 da "Falta .expect", "No hay ejemplos" y "No existe el schema". JSON truncado con `.expect` → rc=1 "Error de parseo". Directorio inexistente → rc=2. Un válido declarado inválido → rc=1. Detalle: una línea de mensaje vacía en `.expect` acepta cualquier mensaje (t5 → rc=0). |
| 25 | VERIFICADO | Las 12 ADR tienen la línea de revisión. README aclara el cambio del campo *Estado*. |
| 26 | Pendiente de ian (correcto) | Marcado como interpretación propuesta en METODOLOGIA:41. |
| 55 | PARCIAL | `e05`, `e09` y `e14` se rechazan por `source`. No se documenta rechazar `simulation` en el ingest de producción: `v09` (pánico con `source: simulation`) pasa. `tamper.detected` admite `camera`. |
| 56 | VERIFICADO | `e07` → "'open' was expected" + ALERT/INCIDENT. Ciclos y `causation_id` quedan documentados como validación de ingest (PROTOCOLO:28). |
| 57 | VERIFICADO | `e10` con `--disable-formats` se rechaza por el patrón. `e11` (UUID nil) se rechaza. El 30 de febrero (`v11`) solo lo rechaza `format`, como documenta PROTOCOLO:26. |
| 59 | VERIFICADO | `e18` → `method` 'nfc' is not one of ['nfc_pin']. |
| 60 | VERIFICADO | SHA y digest comprobados contra el origen, `persist-credentials: false`, uv fijado, `timeout-minutes`, amenaza T26. Las dependencias transitivas de check-jsonschema siguen sin lock (omitido). |
| 61 | VERIFICADO (en documentación) | T23–T25, ADR-0010 regla 7, sub-reserva en ADR-0012. |
| 62 | PARCIAL | Detecta PIN y UID de 4/7/10 bytes. No detecta la cédula con "cc" y aplica la allowlist a todas las reglas (V-03, V-04). |
| 63 | VERIFICADO | Conté 12 P0 + 12 P1 + 1 P2 = 25, igual que el enum. |
| 64 | PARCIAL | Plazos, alcance y casos críticos agregados. El canal sigue sin nombrarse: se difiere a U-16. |
| 65b | Documentado, no corregido | Sin `$id`. La nota está en la descripción del schema. |
| 65c | VERIFICADO | `e15` → máximo 2147483648. El `bbox` invertido queda documentado como validación del adaptador. |

### 2. Regresiones y hallazgos nuevos

**ADV-0001-V-01: invariante no negociable INV-06 reescrita sin marcarla para ian**
- Severidad: Alta. Veredicto: CONFIRMADO.
- Ubicación: METODOLOGIA:194, CLAUDE.md regla 5, MVP_Y_FASES regla 4.
- Reproducción: con `git diff 71120ed..6a3cc98 -- CLAUDE.md docs/metodologia/METODOLOGIA.md` se ve el cambio:
  - Antes: "Ninguna **decisión** de seguridad depende de la nube…" y "La nube nunca es dependencia para una decisión de seguridad".
  - Ahora: "Ninguna **detección**…", más la excepción "Cerrar un incidente sí requiere al operador por la nube".
- Impacto: el autor redefinió una invariante "no negociable" para que encajara con su corrección de ADV-03. La versión nueva es más estrecha: una decisión que no sea "detección" (desescalar, suprimir) ya no queda cubierta. Puede que el cambio sea correcto en el fondo (fallar del lado seguro), pero `PR-0001.md` no lo menciona y no lo deja para decisión de ian.
- Corrección propuesta: agregarlo al registro como cambio de invariante para decisión explícita de ian. Volver a escribir "decisión", y escribir la excepción de forma estrecha: "salvo el cierre, que nunca puede reducir la protección".

**ADV-0001-V-02: enlace roto a una salida de verificador que no existe; G23 quedaría rojo**
- Severidad: Media. Veredicto: CONFIRMADO.
- Ubicación: `docs/revisiones/PR-0001.md:7`.
- Reproducción: `python3 -I verif/tools/links.py <repo>` → `MISSING docs/revisiones/PR-0001.md PR-0001/verificador.md`. `--exclude-path` de lychee excluye entradas, no destinos.
- Impacto: el CI de documentación falla. Además, el registro afirma que existe una verificación que todavía no se había hecho.
- Corrección propuesta: guardar esta salida, literal, en `PR-0001/verificador.md`, o quitar el enlace hasta que exista.

**ADV-0001-V-03: la allowlist global de `.gitleaks.toml` desactiva también las reglas por defecto en tres rutas**
- Severidad: Media. Veredicto: CONFIRMADO.
- Ubicación: `.gitleaks.toml`, bloque `[allowlist]`.
- Reproducción: puse una llave AWS sintética aleatoria en `scenarios/`, en `packages/contracts/examples/invalid/` y en `docs/revisiones/PR-0001/` (`verif/gl2`). gitleaks solo la reporta en `scenarios/` (aws-access-token y generic-api-key). Sin la config la reporta en las tres rutas (6 hallazgos).
- Impacto: las salidas literales de los agentes (`docs/revisiones/PR-NNNN/`), que se pegan sin editar, quedan sin ningún escaneo de secretos. Antes, `examples/invalid/` sí se escaneaba con las reglas por defecto, así que esto es una regresión de G14.
- Corrección propuesta: usar allowlists por regla (`[[rules.allowlists]]`) solo en las tres reglas `guardian-*`.

**ADV-0001-V-04: la regla de cédula no detecta la forma más común**
- Severidad: Media. Veredicto: CONFIRMADO.
- Ubicación: regla `guardian-colombian-id`.
- Reproducción (`verif/gl3`):
  - No detecta: `CC 1032456789`, `cc1032456789`, `cc: 1032456789`, `cc-1032456789-juan` (la forma de `e02`).
  - Sí detecta: `C.C. 1032456789` y `cédula 1032456789`.
- Causa probable: el grupo de captura hace que el "secreto" sea `cc` (2 caracteres) y gitleaks lo descarta.
- Impacto: ni T20, ni G14, ni el residual 51b están cubiertos como afirma el registro.
- Corrección propuesta: usar un grupo no capturante `(?:cc|…)` y agregar un fixture positivo de regresión para la regla.

**ADV-0001-V-05: el job `main-via-pr` se puede evadir y solo detecta después del hecho**
- Severidad: Media. Veredicto: CONFIRMADO por lectura; el efecto en GitHub es PLAUSIBLE.
- Ubicación: `docs-ci.yml`, bloque `concurrency` y job `main-via-pr`.
- Reproducción:
  - (a) Con `cancel-in-progress: true` y el grupo `docs-ci-${{ github.ref }}`, un segundo push a main cancela la corrida del primero. Un push directo seguido de un merge legítimo termina "cancelado", no "fallido".
  - (b) Un evento `push` ejecuta el workflow del commit empujado, así que un push directo puede borrar o modificar el job.
- Impacto: el control de "solo ian fusiona" es evadible por quien precisamente debe controlar.
- Corrección propuesta: `cancel-in-progress: ${{ github.event_name == 'pull_request' }}`. Documentar que es un control de detección, no de prevención, y que mientras siga U-11 se apoya en la revisión de ian.

**ADV-0001-V-06: G19 relajado dentro de este PR y DoD inconsistente**
- Severidad: Media. Veredicto: CONFIRMADO.
- Ubicación: QUALITY_GATES:12-13 y :39; METODOLOGIA:135.
- Reproducción:
  - Antes: "Umbrales de la §3 y sin regresión > 10 % en p95".
  - Ahora: "×2 en runner alojado" y una regresión que además exige que los IC del 95 % no se superpongan.
  - La DoD (METODOLOGIA:135) sigue diciendo "> 10 % en p95".
- Impacto: según QUALITY_GATES:3, bajar un umbral requiere un PR propio y la aprobación de ian. El registro no lo presenta como bajada de umbral.
- Corrección propuesta: listarlo para decisión de ian y alinear la DoD.

**ADV-0001-V-07: un cierre de incidente no está ligado a una acción de cierre del operador**
- Severidad: Media. Veredicto: CONFIRMADO.
- Ubicación: `payload_incident_updated` y PROTOCOLO:28.
- Reproducción (todos dan `ok`):
  - `verif/ev/v01`: `closed` citando un `action_event_id` cualquiera, que no coincide con el del ejemplo de acción del operador.
  - `v02`: `closed` con `security_state: INCIDENT`.
  - `v04`: `security.state_changed` de INCIDENT a NORMAL directo, por regla.
- Impacto: la lista "lo que se valida en el ingest" no incluye comprobar que `action_event_id` es un `incident.action` con `close`, de operador, por `remote_signed` y del mismo `incident_id`. La protección contra coacción queda solo en el reducer, sin control en la nube.
- Corrección propuesta: agregar esa validación a PROTOCOLO §1, con tests en los Sprints 3 y 4. En el schema, si `from_state` es INCIDENT, exigir `to_state` RECOVERY.

**ADV-0001-V-08: el registro y la documentación sobredeclaran lo que exige el schema de escenarios**
- Severidad: Baja. Veredicto: CONFIRMADO.
- Ubicación: METODOLOGIA:190 ("final.security: NORMAL … exigido por el schema"); en `PR-0001.md`, "`kinds` coherente con `count`".
- Reproducción (los cuatro pasan):
  - `w01`/`w02`: INV-02 con `final` SUSPICIOUS o RECOVERY.
  - `w03`: `count: 1` con 3 `kinds`.
  - `w06`: S06 sin la etiqueta INV-02 y con `security_never: [RECOVERY]`. La regla depende de una etiqueta que el propio escenario declara.
- Corrección propuesta: if/then por `id ∈ {S04,S05,S06,S15,S20}` ⇒ INV-02 y `final.security: NORMAL`. Corregir el texto.

**ADV-0001-V-09: zonas críticas sin marcar en el roadmap**
- Severidad: Baja. Veredicto: CONFIRMADO.
- Ubicación: ROADMAP H0 (:233, acondicionamiento de señales: límites de hardware), C0 y C1 (arnés e instalación en el camión), Sprint 8 (escenarios, ahora zona crítica según §3.2) y Sprint 9 (`ConfigurationProvider`, que alimenta ADR-0010 regla 7).
- Corrección propuesta: marcarlos o justificar por escrito.

**ADV-0001-V-10: S21 nuevo pero el texto sigue diciendo "S01–S20"**
- Severidad: Baja. Veredicto: CONFIRMADO.
- Ubicación: METODOLOGIA:23 y :47, ADR-0010:52, ADR-0006:23 ("S01–S20") y ROADMAP:163 ("los 20 escenarios"), frente a MVP F1-01 ("21").

**ADV-0001-V-11: el commit no sigue §4.2 y el registro dice que sí**
- Severidad: Baja. Veredicto: CONFIRMADO.
- Ubicación: `git log -1 6a3cc98`.
- Reproducción: ámbito `sprint-00`, que no está entre los permitidos; sin `Refs: #`. Además dice "Corrige los 42 hallazgos", pero ADV-26 sigue pendiente.

**ADV-0001-V-12: detalles menores (Info, CONFIRMADO)**
- 4 ejemplos válidos repiten `event_id` `a2451842…` y `sequence` 42.
- ADR-0012 agrega en un conteo los `identity.failed` P0, lo que contradice "nunca se borra sin sincronizar" y la traza de fuerza bruta (T08).
- `tamper.detected` con `source: camera` no aclara si `camera_occluded`, que podría venir de un modelo de ML, basta para producir un incidente (INV-06).
- §3.3 aparece antes que §3.2, y T26 antes que T22.
- `maintenance.window_opened` acepta `expires_at` en 2099 (`v12`). El límite de 12 h queda solo en el edge, y eso está bien, pero no tiene test planificado explícito.

### 3. Diferencias entre el registro consolidado y las salidas literales

- **Omisiones:** no registra el cambio de INV-06 (V-01) ni la relajación de G19 (V-06), los dos cambios a reglas o umbrales que solo puede aprobar ian.
- **Desvíos de la corrección propuesta que no se declaran:**
  - ADV-03 proponía bloquear S08 hasta resolver U-12, y ADV-50 pedía decidir U-12 antes de la regla 5. El autor eligió otra solución ("el conductor nunca cierra") sin decirlo como desvío.
  - ADV-55 pedía rechazar `simulation` en el ingest de producción: omitido.
  - ADV-58 pedía fixtures de compatibilidad hacia adelante: omitidos.
  - ADV-60 señalaba dependencias transitivas sin lock: omitido.
- **Estados inflados:**
  - 62 "Corregido": la regla de cédula no funciona (V-04).
  - 64 "Corregido": el canal sigue sin definirse (U-16).
  - 65b "Corregido (documentado)": no se agregó `$id`.
  - 22 "siguen §4.2": no los siguen (V-11).
  - 02 "El schema … lo exige" y 53 "`kinds` coherente con `count`": sobredeclarados (V-08).
- **Afirmaciones que no se podían verificar en el momento:** que existe `PR-0001/verificador.md` (V-02) y "Se probó a mano con 5 casos negativos (ver el PR)" (yo reproduje 7 casos y el script se comporta bien).
- **Conteos:** correctos (12/21/7/2). La salida literal del adversario 1 dice en su resumen "13 Medias, 5 Bajas", pero sus propias entradas suman 14 y 4; el registro usa las cifras correctas. Las agrupaciones conservan la severidad más alta.

### 4. Lo que no pude verificar

- lychee no lo ejecuté. Tampoco comprobé cómo trata `--exclude-path` en la versión que usa la acción v2.9.0. El enlace roto lo confirmé con mi propio verificador.
- gitleaks lo ejecuté como binario, no dentro de Docker: no hay daemon. Queda sin confirmar el posible error "dubious ownership" con el `-v $PWD:/repo` del job.
- El comportamiento real de `main-via-pr` en GitHub: la API `commits/{sha}/pulls` con squash, los permisos y la cancelación por concurrencia.
- Los límites de los runners de GitHub (ADV-07).
- El título y el cuerpo reales del PR (no tengo acceso al PR) y las ADR futuras (canal firmado, Sprint 4).
- Todo lo de comportamiento (reducer, ingest, INV-02/03/05) es diseño, no ejecución: todavía no hay código.
