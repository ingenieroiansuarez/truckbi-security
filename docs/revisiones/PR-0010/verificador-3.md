# PR #10: tercer verificador (sobre `3784257`)

- Rama verificada: `feat/sprint-03-reducer-reglas`, commit `3784257`. Diff revisado: `git diff af1842d..3784257` (commits `4537244`, `9a63f74` y `3784257`).
- Worktree propio: `/tmp/claude-0/verif-0010c`, rama local `verif/0010c` (sin push).
- Alcance: V2-0010-01, V2-0010-04, V2-0010-05 y V0010-01. Son los hallazgos marcados "Corregido" en las tablas de verificación 1 y 2 de `docs/revisiones/PR-0010.md`. La descripción original está en `docs/revisiones/PR-0010/verificador-1.md` y `verificador-2.md`.
- No escribí el código ni los hallazgos. No modifiqué código de producción ni tests existentes. No corrí mutación: leí el log del job G08 del CI sobre `3784257` y, para tres mutantes, apliqué el cambio a mano en una copia del dominio en el scratchpad.

**Resultado:**

| Hallazgo | Veredicto |
|---|---|
| V2-0010-01 | VERIFICADO para el caso reportado. La corrección introduce V3-0010-01 |
| V2-0010-04 | VERIFICADO (con observaciones menores de documentación) |
| V2-0010-05 | VERIFICADO |
| V0010-01 | VERIFICADO: decisiones y `state_hash` idénticos a `9a63f74` y el test ya no es inestable. La rama del tope que toca la corrección no tiene test que la mate (V3-0010-02) |

| Nuevo | Sev. | Veredicto | Test |
|---|---|---|---|
| V3-0010-01 | Baja | CONFIRMADO (lo introduce `4537244`) | `test_v3_0010_01_…` (`xfail` estricto) |
| V3-0010-02 | Baja | CONFIRMADO (hueco de tests; los mutantes sobreviven en el CI de `3784257`) | `test_v3_0010_02_…` (verde; mata los 3 mutantes) |

## Commits nuevos en `verif/0010c` (sin push)

- `ce9d38f` test(domain): rojo del tercer verificador del PR #10 (V3-0010-01)
- `ceb3da0` test(domain): rama de V0010-02 que ningún test mataba (V3-0010-02)

Los dos agregan un solo archivo, `tests/adversarial/test_verif3_0010.py`. `ruff check`, `ruff format --check` y `mypy` pasan sobre él.

## Comandos ejecutados y resultados reales

Antes de uv: `export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS`. Para comparar commits extraje `packages/domain/src` de `171ce13`, `af1842d`, `9a63f74` y `3784257` con `git archive` en `scratchpad/v3/<commit>/` y los cargué con `PYTHONPATH` (comprobé con `guardian_domain.__file__` que se carga la copia correcta).

| Comando | Resultado |
|---|---|
| `uv run pytest tests/unit tests/spec --cov --cov-branch --cov-report=term-missing --cov-fail-under=100` (comando de CI, con mis tests) | 3530 passed, 1 skipped; salida 0; cobertura 100,00 % (2965 sentencias, 754 ramas) |
| `uv run pytest --ignore=tests/load --ignore=tests/unit --ignore=tests/spec` (integración, E2E, invariantes, adversariales, seguridad, fallas) | 367 passed, 10 xfailed (3:13) |
| `pytest tests/adversarial/test_verif2_0010.py tests/adversarial/test_verif_0010.py -k "v2_0010_01 or v0010_03"` con el dominio de `af1842d` / `9a63f74` / `3784257` | `af1842d`: 1 failed (V2-0010-01), 1 passed; `9a63f74`: 2 passed; `3784257`: 2 passed |
| `diff test_verif2_0010.original.py.txt tests/adversarial/test_verif2_0010.py` | Solo se quitó el `xfail` de V2-0010-01. Ninguna aserción cambió |
| Fuzzer diferencial `scratchpad/v3/diff_fuzz.py`: 1500 semillas × 400 eventos sin `identity.failed` y 1000 semillas × 400 eventos con `identity.failed`. Huella por paso: `sha256(repr(decisiones) + state_hash)` | `3784257` contra `9a63f74`: **0 semillas distintas** en las dos corridas. Contra `af1842d`: 0 de 1500 sin identidad y 902 de 1000 con identidad (es lo esperado por el cambio de R-007). Contra `171ce13`: 1500 de 1500 distintas (le faltan las correcciones de `af1842d`, por ejemplo V0010-02) |
| Cobertura del fuzzer sobre R-040 (`scratchpad/v3/stats.py`, 300 semillas) | 120 000 pasos, 16 899 `SensorFaultDetected`, 3447 pasos con varias fallas en el mismo evento, 1315 pasos en que R-040 hace actuar el tope de fallas, 10 404 estados con el tope lleno |
| Diferencial dirigido `scratchpad/v3/targeted.py`: perfil `distinct` (30 000 eventos), mezcla de reglas (20 000) y N puertas que vencen juntas (N = 1, 2, 31, 32, 33, 40, 64, 200; con 0, 10 o 32 fallas previas) | Hash acumulado idéntico en `3784257`, `9a63f74` y `af1842d`: `937977cd…c09869` |
| `scratchpad/v3/ratio.py` (razón del test de -52; 200 corridas por versión, máquina cargada, loadavg de unos 4,4) | `3784257`: mín. 2,29, mediana 3,97, máx. 5,02, 0 de 200 ≥ 20. `9a63f74`: mín. 9,38, mediana 14,01, máx. 19,67, 0 de 200 ≥ 20 (el máximo queda a 2 % del límite) |
| `test_adv_0010_52_per_event_cost…` repetido 30 veces con la máquina cargada (loadavg 4,4) | 30 de 30 verdes |
| El mismo test repetido 10 veces con `--cov --cov-branch --cov-fail-under=0` | 10 de 10 verdes |
| `scratchpad/v3/slow3.py 1 1 1 2 2 2 3` (regla de latencia contra la base, con el reducer ×1, ×2 y ×3 por repetición de `reduce`; loadavg 1,0) | ×1: `regressed=False` 3 de 3 (medianas 4,9e-5, 5,7e-5 y 5,4e-5 s). ×2: `True` 3 de 3. ×3: `True` |
| `scratchpad/v3/spin.py` (ralentización uniforme por espera activa) | ×1,3: 1 de 2 `True`; ×1,5: 0 de 3; ×2: 2 de 2 |
| `pytest tests/load/test_reducer_load.py -k "rule_evaluation_regression_rule or latency_regression_rule"` ×3 | 2 passed, 3 de 3 |
| `gh api repos/…/commits/3784257/check-runs` | Todo verde salvo **G08 mutación: failure**. En `171ce13`, `af1842d`, `4537244` y `9a63f74`, G08 quedó `cancelled` |
| Log de G08 (`gh api …/actions/jobs/134347728858/logs`) | Termina con `error: packages/contracts/src/guardian_contracts/__init__.py: ningún mutante medido y no está en EXEMPT` (código 1). `guardian_domain` 93,01 % (umbral 90 %). Sobreviven `_detect_stuck_doors` 9, `_Faults.__init__` 6 y 7, `_Faults.commit` 9 y `_Faults.mark` 15 (ver V3-0010-02) |

## Veredicto por hallazgo

### V2-0010-01: VERIFICADO para el caso reportado (con V3-0010-01)

- El test del verificador 2 está verde en `3784257` y en `9a63f74`, y rojo con `af1842d`. Solo se le quitó el `xfail`.
- `test_v0010_03_…` sigue verde: no se reabrió V0010-03 en el caso original.
- El unitario nuevo `test_close_consumes_only_identity_failures_that_formed_evidence` cubre las dos ramas de `_unconsumed_failures`: sin evidencia formada se conservan los dos fallos, y con evidencia formada se consumen todos.
- El fuzzer con `identity.failed` no mostró excepciones.
- **Reserva:** `_unconsumed_failures` busca el fallo que formó la evidencia dentro de `state.evidence`, que tiene su propio tope de 256. Si el tope ya sacó la evidencia `identity`, la corrección no consume nada y V0010-03 vuelve (V3-0010-01).

### V2-0010-04: VERIFICADO

- **La base nueva no está inflada.** Con loadavg de 1,0, el reducer sin cambios da medianas de 4,9e-5 a 5,7e-5 s, contra la base de 5,1e-5 s.
- **La afirmación de `perf/REFERENCIA.md` se cumple.** Un ×2 se detecta en 3 de 3 (y 2 de 2 con ralentización uniforme), un ×3 se detecta y sin cambios no hay falsos rojos (3 de 3). Un ×1,5 uniforme no se detecta (0 de 3); el documento ya lo dice ("del orden de ×2, no del 10 %").
- **`loadavg_1m`** queda registrado por `_machine()` y aparece en la base.
- **Observaciones menores, no las convierto en hallazgo:**
  - La base dice que se midió "en reposo", pero registra `loadavg_1m: "2.59"` en una máquina de 4 CPU. Ningún documento fija qué carga invalida una base ("una base con carga alta no sirve" no da un número). Mis mediciones en reposo coinciden con la base, así que no la invalida.
  - `REFERENCIA.md` dice que el IC es de ±20 %. El IC de la base es asimétrico: [−1,5 %, +42 %] alrededor de la mediana, por la muestra 7,31e-5. Por eso la regla exige un mínimo de unos ×1,42.
  - El riesgo del runner alojado (más lento o más rápido) queda solo documentado, no resuelto. `REFERENCIA.md` lo reconoce y las bases siguen `binding: false` hasta U-11.

### V2-0010-05: VERIFICADO

ADR-0016 decisión 4 (`docs/arquitectura/adr/0016-reglas-v1-y-tiempo-del-reducer.md:17`) ahora dice:
- que el orden de falla se guarda en `fault_order`, que entra en `state_hash`;
- que el sensor descartado vuelve a OK;
- que su puerta abierta sale de `doors_open`;
- que el descarte no deja ninguna decisión, y por qué es la dirección segura.

`grep -rn fault_order docs/` (sin `revisiones`) solo lo encuentra en el ADR. Ningún otro documento lista los campos internos del estado (`doors_open`, `closed_ids`, `identity_failures`), así que no falta en otro lugar. El comportamiento descrito coincide con el código (`_Faults.mark`) y con `test_fault_cap_evicts_the_oldest_and_its_open_door`. Con más de 32 puertas, "se descarta el más viejo" sigue siendo ambiguo para las puertas, pero eso es V2-0010-03 (abierto).

### V0010-01: VERIFICADO (con V3-0010-02)

**Equivalencia con el código anterior:**
- El fuzzer diferencial (2500 secuencias, 1 millón de pasos en total, con tope de fallas, varias fallas por evento y descartes dentro de R-040) da **decisiones y `state_hash` idénticos** paso a paso entre `3784257` y `9a63f74`. El diferencial dirigido (perfiles de carga y N puertas que vencen juntas) da el mismo hash en `3784257`, `9a63f74` y `af1842d`.
- Con `171ce13` hay diferencias, pero vienen de las correcciones de `af1842d` (V0010-02: el descarte saca la puerta abierta), no del refactor. `af1842d` y `9a63f74` coinciden con `3784257` en todo lo que no es `identity.failed`.

**Revisión del código:**
- `_Faults` copia `sensors`, `fault_order` y `doors_open` al empezar. Dentro del bucle nada más escribe esos tres campos: `run.emit` y `set_dimension(health)` solo tocan `decisions` y `health`. Así, el `commit` final con `replace(run.state, …)` conserva el cambio de salud.
- `faults.status` lee el estado ya editado, igual que antes leía `run.state.sensor(...)` después de cada `replace`. El bucle recorre la tupla original de `doors_open` en las dos versiones, así que un sensor descartado en medio del bucle puede volver a declararse igual que antes.
- Llamar directamente a `set_dimension(health, DEGRADED)` equivale a `_update_health`: justo después de `mark(STUCK)` siempre hay un sensor en falla.
- Una diferencia teórica: `self.order.remove(x)` quita la primera aparición, y la versión anterior quitaba todas. Solo importa si `fault_order` trae repetidos, y el reducer nunca los produce: `mark` siempre quita antes de agregar.

**Inestabilidad:**
- La razón del test bajó de una mediana de 14 (máximo 19,7, a 2 % del límite de 20) a una mediana de 4 (máximo 5).
- El test pasó 30 de 30 con la máquina cargada y 10 de 10 bajo cobertura. El CI no corre `tests/adversarial` bajo cobertura (`ci.yml:100`).

**Reserva:** la rama del descarte que reescribe esta corrección no tiene test que la mate (V3-0010-02).

## Hallazgos nuevos

### V3-0010-01 (Baja, CONFIRMADO; lo introduce la corrección de V2-0010-01, `4537244`)

- **Qué pasa:** `_unconsumed_failures` (`reducer.py:627`) busca el fallo que formó la evidencia mirando las evidencias `("identity",)` que siguen en `state.evidence`. `evidence` tiene tope: `_add_evidence` guarda las últimas 256, `SOURCE_LIMIT`. Si llegan 255 evidencias más después de la evidencia `identity`, esta sale del estado, `formed` queda vacío y `last = -1`. R-007 entonces no consume ninguno de los fallos que la formaron.
- **Consecuencia:** el escenario de V0010-03 vuelve. Un solo `identity.failed` después del cierre (1 de 3) suma con los tres de antes, reactiva la clave `identity` y, con una relectura de s1, R-004 abre un incidente nuevo en RECOVERY.
- **Reproducción** (`scratchpad/v3/evict.py`, en marcha y con conductor):
  1. tres `identity.failed` y un tamper de s1 → ALERT;
  2. *k* relecturas de s1 en 130 s;
  3. cierre del operador;
  4. un `identity.failed` y un tamper de s1.

  | Código | *k* | Evidencia `identity` al cerrar | Fallos conservados | Final | Incidentes nuevos |
  |---|---|---|---|---|---|
  | `3784257` | 0 o 254 | 1 | 0 | RECOVERY | 0 |
  | `3784257` | 255, 256 o 300 | 0 | 3 | ALERT | 1 |
  | `af1842d` | cualquiera | — | 0 | RECOVERY | 0 |

- **Test:** `test_v3_0010_01_failures_that_formed_evicted_evidence_are_consumed_by_the_close`, con `xfail(strict=True)`.
  - Es rojo en `3784257`, en la última aserción: `ALERT is RECOVERY`.
  - Pasa con `af1842d` (`XPASS(strict)`).
- **Impacto:** es una falsa alarma, en la dirección segura. Hacen falta más de 255 evidencias en la ventana de 600 s entre la formación y el cierre, algo posible con un tamper que rebota o con un tamper agregado de muchos sensores. Contradice lo que dice el comentario de `_close` ("se consumen solo los que ya formaron evidencia").
- **Corrección propuesta:** marcar el consumo en el propio `IdentityFailure`, o guardar en el estado el `event_id` del último fallo que formó evidencia, sin depender de que la evidencia siga dentro del tope. Otra opción: consumir los fallos con `at` menor o igual que el instante de la última evidencia `identity` formada, guardado aparte. Va con S3-03, que decide ian.

### V3-0010-02 (Baja, CONFIRMADO; hueco de tests en la rama del tope que reescribe V0010-01)

- **Qué pasa:** el descarte de la puerta abierta del sensor sacado por el tope de fallas (la corrección de V0010-02, que ahora vive en `_Faults.mark` y `_Faults.commit`) no tiene ningún test que lo mate. En todos los tests existentes, la puerta del sensor más viejo ya salió antes por el tope de `doors_open` (`_door`, `others[-31:]`). Por eso `all(d.sensor_id != "z-old" …)` de `test_fault_cap_evicts_the_oldest_and_its_open_door` se cumple aunque `_Faults` no quite la puerta.
- **Evidencia del CI:** el log de G08 sobre `3784257` marca 🙁 (sobrevive) a `_Faults.commit` 9, `_Faults.mark` 15 y `_detect_stuck_doors` 9. Generé el texto de esos mutantes con `mutmut.mutation.file_mutation.mutate_file_contents`, sin correr mutación:

  | Mutante | Cambio |
  |---|---|
  | `_Faults.commit` 9 | quita `doors_open=self.doors` del `replace` |
  | `_Faults.mark` 15 | `d.sensor_id != oldest` → `== oldest` |
  | `_detect_stuck_doors` 9 | `continue` → `break` |
  | `_Faults.__init__` 6 y 7 | `changed = None` / `changed = True`: son equivalentes (solo cambian el costo) |

- **Comprobación a mano** (copia del dominio en el scratchpad con cada mutante aplicado, `PYTHONPATH`):

  | Mutante | `tests/unit tests/spec` | `tests/adversarial tests/invariants` | `test_v3_0010_02` |
  |---|---|---|---|
  | `commit` 9 | 3530 passed | 255 passed, 10 xfailed | falla |
  | `mark` 15 | 3530 passed | 255 passed, 10 xfailed | falla |
  | `_detect_stuck_doors` 9 | 3530 passed | solo falla `test_v3_0010_02` | falla |

- **Test:** `test_v3_0010_02_fault_cap_drops_the_open_door_of_the_evicted_sensor` (verde).
  - X se reabre antes de quedar STUCK. Así queda al final de `doors_open` aunque es la primera falla.
  - Con C como falla 33, el tope descarta X. Su puerta tiene que salir y R-040 no debe declararla otra vez en el evento siguiente.
  - Pasa en `3784257`, `9a63f74` y `af1842d`, y falla en `171ce13` (antes de V0010-02) y con los tres mutantes.
- **Impacto:**
  - el código actual está bien (fuzzer diferencial);
  - una regresión futura que vuelva a dejar la puerta haría que R-040 declare otra vez el sensor descartado, y ninguna suite lo detectaría;
  - la mutación no la cuenta como fallo de la compuerta porque `guardian_domain` está en 93 %.
- **Corrección propuesta:** llevar este escenario (o uno equivalente) a `tests/unit/domain/test_reducer.py`, que es lo que mide mutmut (`pytest_add_cli_args_test_selection = ["tests/unit", "tests/spec"]`).

## Observaciones fuera de alcance

- **G08 (mutación) está rojo en `3784257`.** La causa no es ninguna de estas correcciones: `packages/contracts/src/guardian_contracts/__init__.py` cambió en el PR (`e80f332`), no tiene mutantes medidos y no está en `EXEMPT` de `tools/check_mutation.py`. Los commits anteriores del PR tienen G08 `cancelled`, así que es la primera corrida completa de mutación en el PR. `PR-0010.md` no lo menciona. Nada está hecho si el comando no pasó.
- **Sobreviven en unit+spec `_close` 45 (quitar `evidence=()` en R-007) y `_close` 66–68, 74, 75 y 83 (rama R-008).** Ya existían antes de estas correcciones (esas líneas estaban así en `af1842d`) y los cubren tests adversariales, que mutmut no corre. Lo dejo para el responsable de la compuerta de mutación.

## Lo que intenté sin encontrar problema

- Desigualdades entre `_Faults` y el `_set_sensor` anterior:
  - sensores repetidos en `doors_open`;
  - descarte del tope en medio del bucle de R-040 y nueva declaración del sensor descartado;
  - salud en `FAULT` o `HEALTHY` antes de R-040;
  - R-041 (cierre de una puerta pegada) a través de `_set_sensor`.

  El fuzzer y el diferencial dirigido no muestran ninguna diferencia.
- Que `_unconsumed_failures` consuma de más (la dirección insegura): solo consume fallos cuyo `event_id` formó una evidencia `identity` que sigue en el estado, y los anteriores a ellos. No encontré una ruta que se lleve fallos posteriores bajo el umbral. La evidencia y su fallo vencen juntos porque tienen el mismo `at` y la misma ventana.
- Que el test de V2-0010-01 se haya debilitado: solo se le quitó el `xfail`.
- Falsos rojos de la regla de latencia con la base nueva: 3 de 3 sin regresión y 3 de 3 del test real de carga.

## Lo que no pude revisar

- **Mutación:** no la corrí, por instrucción. Usé el log del CI y apliqué tres mutantes a mano.
- **El job `load` en el runner del CI** contra la base de este contenedor: G19 está verde en `3784257`, pero no medí ese runner.
- **Las 902 semillas en que `af1842d` y `3784257` difieren con `identity.failed`:** es lo esperado por el cambio de R-007. No revisé una por una que cada diferencia sea correcta; la corrección se juzgó con los tests dirigidos y con V3-0010-01.
- **Los scripts del scratchpad** (`/tmp/claude-0/-home-claude/053a1619-4830-50f9-9f55-538ff9b03d3e/scratchpad/v3/`: `diff_fuzz.py`, `stats.py`, `targeted.py`, `ratio.py`, `evict.py`, `slow3.py`, `spin.py`) no están en el repo y pueden borrarse. Las dos reproducciones que importan están en `tests/adversarial/test_verif3_0010.py`.
