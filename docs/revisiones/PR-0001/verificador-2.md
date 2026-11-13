<!-- Salida literal del segundo verificador independiente, sin editar. Verificó el commit 53b0fbf contra V-01..V-12 (ronda de 6a3cc98). Las rutas /tmp/... son del entorno de revisión. -->

## Segunda verificación de PR-0001 (6a3cc98 → 53b0fbf)

No modifiqué el repo. Mis fixtures están en `/tmp/claude-0/-home-claude/b6d37696-9887-5411-9218-f65856822fad/scratchpad/verif2/`: `clone/` (copia sin `.gitleaksignore`), `reg/`, `bat/`, `gl2/`, `t5/` y `mut.toml`.

**Lo que reproduje en HEAD:**
- check-jsonschema 0.39.0: metaschema ok, 6 válidos ok, escenarios ok.
- `check-invalid-examples.sh`: 21/21 eventos y 11/11 escenarios inválidos fallan con su error esperado (rc=0).
- markdownlint-cli2: 0 issues en 41 archivos.
- gitleaks 8.30.1 con `.gitleaks.toml` y `.gitleaksignore`: "no leaks found" con `git` (7 commits) y con `dir`.
- Los 32 fixtures JSON de `adv/` y `adv2/` dan el mismo resultado con los schemas de 6a3cc98 y con los de HEAD: los schemas no se debilitaron.

### 1. Estado de V-01 a V-12

| ID | Estado | Evidencia |
|---|---|---|
| V-01 | VERIFICADO, con un residuo | METODOLOGIA:194, CLAUDE.md regla 5 y MVP regla 4 vuelven a decir "decisión", con la excepción estrecha y marcada como "decisión 6" de ian. Residuo: ADR-0010:40 todavía dice "no contradice INV-06, porque la nube no participa en la **detección**", el marco que V-01 rechazó. |
| V-02 | VERIFICADO para `verificador.md`, pero el mismo error se repite (W-01) | `PR-0001/verificador.md` existe. Ahora `links.py` da `MISSING docs/revisiones/PR-0001.md PR-0001/verificador-2.md`. |
| V-03 | VERIFICADO | Una llave AWS sintética puesta en `scenarios/`, `examples/invalid/`, `examples/scenarios-invalid/`, `docs/revisiones/PR-0001/` y `tools/gitleaks-fixtures/` da `aws-access-token` en las 5 rutas. Con la config de 6a3cc98 solo se detectaba en 2. El PIN de prueba sigue silenciado en las rutas permitidas: las allowlists por regla funcionan. |
| V-04 | VERIFICADO | Con la regla nueva se detectan `CC 1032456789`, `cc1032456789`, `cc: …`, `cc-…-conductor`, `C.C. …`, `c.c.…`, `CC. …` y `cedula: …`, y el secreto que se reporta es el número. PIN y UID de 4, 7 y 10 bytes se siguen detectando. Mutación: si se vuelve a poner el grupo capturante, el conteo cae a 3 y el paso del CI fallaría. No se detectan, ni antes ni ahora: `Cédula de ciudadanía 1032456789`, `cc 1.032.456.789` y `CC No. 1032456789` (W-06). |
| V-05 | PARCIAL | `cancel-in-progress: ${{ github.event_name == 'pull_request' }}` (docs-ci.yml:18) solo evita cancelar la corrida en curso (W-02). La aclaración de que es un control de detección está solo en un comentario del YAML. QUALITY_GATES:87 sigue diciendo "falla en cualquier push a main", sin esa salvedad. |
| V-06 | VERIFICADO | QUALITY_GATES:13 lo marca como relajación ("decisión 7"). La DoD (METODOLOGIA:135) remite a G19. METODOLOGIA §7 pide para bajar un umbral "PR propio, dos adversarios y aprobación de ian", pero el registro solo pide la decisión de ian. |
| V-07 | VERIFICADO | `verif/ev/v02` se rechaza por `$.payload.security_state` y `v04` por `$.payload.to_state`. `v01` (cierre que cita cualquier acción) sigue pasando el schema, como se espera: la regla de ingest ya está en PROTOCOLO:28. Hay 2 inválidos nuevos con un `.expect` específico. Introduce W-04. |
| V-08 | VERIFICADO | Se rechazan `w01`, `w02` y `w06` (por `final.security` y por `invariants`). `w03` (count 1 con 3 kinds) sigue pasando, y PR-0001.md:45 ya no lo sobredeclara ("lo verifica el runner"). La lista de ID S04/S05/S06/S15/S20 coincide con los escenarios que marcan "02" en ESCENARIOS:27-43. |
| V-09 | VERIFICADO | ROADMAP:161, :173, :233, :313 y :322 llevan "(zona crítica)". La regla global de ROADMAP:12 implica 2 adversarios, aunque sus líneas *Adv* no lo repiten. |
| V-10 | PARCIAL | Se corrigieron ADR-0006, ADR-0010, METODOLOGIA:47 y ROADMAP:163. **METODOLOGIA:23 sigue diciendo "(S01–S20)"**, una ubicación que V-10 nombraba. El registro lo da por "Corregido". |
| V-11 | PARCIAL | Los 4 commits nuevos llevan `Refs: #1`, pero ninguno lleva ámbito (`docs:` y `ci:`, frente a `<tipo>(<ámbito>)` en §4.2). El cuerpo de 2cd7aa0 dice "Corrige V-01 a V-12", y V-06 está pendiente de ian. Que el título y el cuerpo del squash sigan §4.2 no se puede verificar: el PR no existe aquí. |
| V-12 | PARCIAL | Corregido: los 6 `event_id` son únicos, §3.2 va antes de §3.3, T22 va antes de T23, el origen de `camera_occluded` está en PROTOCOLO:28 y el `.expect` vacío o de una sola línea da rc=1 (`t5`). Faltan dos cosas: (a) se quitó la agregación de `identity.failed` y eso debilita T25 (W-03); (b) PR-0001 dice "tope de 12 h con test en el Sprint 6", pero el Sprint 6 del ROADMAP no planifica ese test. |

### 2. Los tres puntos que pediste revisar

**La excepción de `.gitleaksignore` es estrecha y está justificada.**
- Es una sola huella exacta: `2cd7aa0…:docs/revisiones/PR-0001.md:guardian-colombian-id:90`, es decir, commit, archivo, regla y línea. Es lo más estrecho que permite gitleaks.
- Lo probé en una copia sin el archivo: aparece exactamente 1 hallazgo y su huella es idéntica a la de la excepción. Con `--gitleaks-ignore-path` apuntando al archivo original, el resultado es 0.
- El número ya no está en HEAD. `grep 1032456789` solo lo encuentra en el fixture y en las salidas literales, que están en rutas permitidas.
- Hay dos afirmaciones de la justificación que no se sostienen solas:
  - "con el squash no llega a main": depende de un ajuste del repo que no está forzado (W-05).
  - "no se permitió reescribir la historia": no se puede verificar.
- El flag de 53b0fbf es redundante, porque gitleaks carga solo el `.gitleaksignore` de la fuente, pero no hace daño.

**El paso de regresión funcionaría en GitHub Actions.**
- Permisos: revisé la configuración de la imagen por su digest en Docker Hub (manifiesto amd64 `b109bc5f…`). No tiene `USER`, así que corre como root, y trae `git config --global --add safe.directory '*'`. No hay problema de permisos ni de "dubious ownership". El `chmod 777` sobra, pero no molesta. `r.json` se crea con 0644, así que el usuario `runner` lo puede leer.
- `jq`: viene preinstalado en ubuntu-latest. Si falta `r.json`, `set -e` hace fallar el paso, así que falla del lado seguro. Sin hallazgos, gitleaks escribe `[]` (lo probé), así que el conteo daría 0 y el paso fallaría.
- Conteo de 7: con 8.30.1, `dir <archivo>` da rc=1 y 7 hallazgos, todos `guardian-*` y uno por línea (4 a 10). La allowlist `^tools/gitleaks-fixtures/` no aplica sobre `/scan/positivos.txt`, que es justamente para lo que se copia el fixture.
- Debilidad: se verifica el total y no qué regla detecta cada línea, y el fixture no cubre `C.C.`, `cedula` sin tilde, `nfc_uid`/`card_uid`, UID de 4 o 10 bytes ni `pin=` (W-06).

**Ninguna corrección debilitó un control que ya funcionaba, con una excepción.**
- Comprobé que no se debilitaron:
  - los schemas (los 32 fixtures dan lo mismo y los inválidos siguen fallando);
  - gitleaks (más cobertura que antes);
  - el script de inválidos (ahora es más estricto).
- La excepción es ADR-0012 y T25: se quitó una mitigación (W-03).

### 3. Regresiones y problemas nuevos

**ADV-0001-W-01: enlace roto a `verificador-2.md` (el mismo error que V-02)**
- Severidad: Media. CONFIRMADO.
- Ubicación: `docs/revisiones/PR-0001.md:9`.
- Reproducción: `python3 -I verif/tools/links.py .` da `MISSING docs/revisiones/PR-0001.md PR-0001/verificador-2.md`. lychee solo excluye como entradas los archivos dentro de `PR-NNNN/`, y PR-0001.md no está ahí.
- Impacto: G23 queda en rojo, y el registro da por hecha una verificación que todavía no existía. Además dice "el commit siguiente", cuando las correcciones están en 4 commits.
- Corrección: guardar esta salida, literal, como `PR-0001/verificador-2.md` antes de empujar, o quitar el enlace.

**ADV-0001-W-02: en main todavía se pueden cancelar corridas pendientes**
- Severidad: Media. PLAUSIBLE: comportamiento documentado de GitHub, no lo ejecuté.
- Ubicación: docs-ci.yml:15-18.
- Reproducción: con `cancel-in-progress: false`, si hay una corrida en curso en el grupo, la siguiente queda *pending*, y una tercera cancela a la *pending*. La secuencia "merge legítimo (en curso) → push directo (pending) → otro merge" deja el push directo como **cancelado**: es la misma evasión de V-05(a), solo que exige tres pushes.
- Corrección: no agrupar los push a main. Por ejemplo, `group: docs-ci-${{ github.event_name == 'push' && github.sha || github.ref }}`. Actualizar también QUALITY_GATES:87 con la salvedad de "detección".

**ADV-0001-W-03: quitar la agregación de `identity.failed` debilita T25 con una justificación falsa**
- Severidad: Media. PLAUSIBLE: es diseño, todavía no hay código.
- Ubicación: ADR-0012:18 y MODELO_AMENAZAS T25.
- Reproducción, por lectura:
  - El texto nuevo dice que "el bloqueo progresivo (T08) acota el volumen", pero `payload_identity_failed.reason` admite `unknown_credential`, `challenge_failed`, `replay_detected` y `locked_out`. Estos no los limita el bloqueo de PIN: cada intento durante el bloqueo emite un `locked_out`, y acercar una tarjeta desconocida no consume intentos.
  - El bloqueo llega en el Sprint 6, pero el "test de inundación del Sprint 2" se presenta como su verificación.
  - La sub-reserva solo protege `panic.pressed` e `incident.*`. `tamper.detected`, `config.applied` y `maintenance.*` quedan expuestos a que la reserva P0 se llene.
- Corrección: volver a una agregación **sin pérdida**, es decir, un resumen P0 por ventana con conteo, primero, último y motivos, registrado como evento auditable. Así no se contradice "nunca se borra". O bien un tope por ventana que cubra todos los `reason`. Y un test de inundación por cada `reason`.

**ADV-0001-W-04: el ejemplo válido de cierre contradice la regla de ingest de `causation_id`**
- Severidad: Baja. CONFIRMADO.
- Ubicación: `examples/valid/incident-updated-closed-by-action.json` y la descripción de `source_event_ids` (schema:1193, PROTOCOLO:28).
- Reproducción: `causation_id` = `c2d3e4f5…` (la acción), pero `source_event_ids` = `["0b7e4c1d…"]`. La regla "causation_id ∈ source_event_ids" rechazaría el ejemplo canónico.
- Corrección: agregar el `action_event_id` a `source_event_ids`, o definir que en los cierres `causation_id` = `action_event_id` y ajustar la regla.

**ADV-0001-W-05: "con el squash no llega a main" no está forzado**
- Severidad: Baja. PLAUSIBLE.
- Ubicación: `.gitleaksignore:3` y PR-0001.md, fila V-04b.
- Impacto: si ian fusiona con merge commit, 2cd7aa0 entra a main y la excepción lo silencia para siempre. El número es sintético, así que el daño real es bajo.
- Corrección: dejar solo "squash merging" en los ajustes del repo (ese ajuste también está en el plan gratuito; no lo comprobé) y registrarlo, o reescribir la rama antes del merge.

**ADV-0001-W-06: la regresión de gitleaks cuenta el total y cubre pocas variantes**
- Severidad: Baja. CONFIRMADO.
- Ubicación: docs-ci.yml, paso "Regresión", y `positivos.txt.fixture`.
- Impacto:
  - Una regla puede dejar de detectar sin que el conteo cambie si otra regla agrega un hallazgo en otra línea.
  - Las variantes que el fixture no cubre pueden dejar de detectarse sin que nadie lo note.
  - Las formas `Cédula de ciudadanía N`, `cc 1.032.456.789` y `CC No. N` no se detectan.
- Corrección: comparar `jq -r '.[]|"\(.StartLine):\(.RuleID)"' | sort` con una lista esperada, agregar al fixture las variantes que faltan y ampliar la regex para las formas con puntos y "No.".

**ADV-0001-W-07: residuos que no se corrigieron ni se registraron**
- Severidad: Info. CONFIRMADO.
- METODOLOGIA:23 dice "S01–S20" (V-10).
- ADR-0010:40 usa el marco de "detección" (V-01).
- QUALITY_GATES:30 sigue exigiendo "hash de estado" a G10 desde el Sprint 1 (residuo de la fila 09 del verificador).
- ROADMAP:247 sigue listando "umbrales de carga propios de la Pi" en H1 (residuo de la fila 15).

### 4. El registro (PR-0001.md) frente a la salida literal del primer verificador

- **Resumen de conteos (línea 23):** las cifras son exactas (28, 7, 1 y 1, y 1/6/4/1 por severidad). Pero reduce a "VERIFICADO" filas que el verificador calificó:
  - "con sobredeclaración" (02, 12);
  - "con huecos" (03);
  - "pero aparece un enlace roto" (10);
  - "no se agregaron fixtures" (14);
  - "en documentación" (01, 06, 07, 23, 61).
- **Filas que siguen en "Corregido" aunque el verificador las dio por PARCIAL:** 04, 21 y 55 conservan "Corregido" sin mencionarlo. Las filas 22, 62 y 64 sí se ajustaron.
- **V-05 "Corregido (mitigado)":** el verificador proponía también documentar el carácter de detección. Eso solo está en el YAML, y QUALITY_GATES:87 sigue sobredeclarando. Además queda W-02. El estado justo es PARCIAL.
- **V-10 "Corregido":** es falso, porque METODOLOGIA:23 sigue igual.
- **V-11 "Corregido en el squash":** pone como corregido algo que todavía no existe. El verificador había señalado justamente las afirmaciones no verificables. Debería decir "Pendiente (squash)".
- **V-12 "Corregido":** omite que se eligió quitar la agregación, un cambio de diseño que debilita T25 (W-03). Promete un test de 12 h en el Sprint 6 que el ROADMAP no tiene.
- **V-06:** el registro no menciona el requisito de §7 (PR propio y dos adversarios).
- **V-03 y V-04:** son fieles a la salida literal. Lo confirmé.
- **V-04b:** **no es un hallazgo del verificador.** La salida literal no tiene V-04b: lo encontró el autor, por el CI o al ejecutar gitleaks. Ponerle un ID "V-" hace parecer que viene de la ronda de verificación. Además, el autor lo marca como "Corregido (excepción puntual)" él mismo, lo que choca con "no cierres tus propios hallazgos" (CLAUDE.md; METODOLOGIA §7). Debería ir con un ID del autor y en estado "Para verificar". La severidad Baja es razonable, porque el dato es sintético.
- **Fila 51b:** sigue diciendo "Lo cubren gitleaks y el test de propiedades". Gitleaks solo cubre la cédula con prefijo, no nombres ni placas en los `id` libres: `e04` y `v10` siguen pasando.

### 5. Lo que no pude verificar

- No pude ejecutar Docker (no hay daemon). Los permisos y el usuario del contenedor los deduje de la configuración real de la imagen, por su digest. gitleaks lo ejecuté como binario 8.30.1, la misma versión.
- No ejecuté lychee. El enlace roto lo detecté con el verificador de enlaces del primer verificador.
- El comportamiento real de la concurrencia y de `main-via-pr` en GitHub, y el ajuste de métodos de merge del repo.
- El título y el cuerpo del PR, y si existen ahí las "decisiones 6 y 7".
- Si de verdad se prohibió reescribir la historia en la sesión del autor.
- Todo el comportamiento de reducer, ingest, bloqueo de intentos e inundación es diseño. No hay código.
