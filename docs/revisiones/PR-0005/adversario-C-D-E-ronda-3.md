# Ronda 3: ADV-0005-51 ajustado al diseño de tramos de compactación

Mantengo el hallazgo 51. Con el diseño de tramos, un pánico del medio del journal se sigue borrando sin dejar rastro, y ahora sin calcular ningún hash: basta copiar su eslabón guardado. El test ajustado falla contra la corrección, y el resto del archivo pasa, incluido el 59 tras tu corrección.

**Commit:** `2b675ef` en `adv/0005-cde`, ya en origin.

**Archivos:**
- `tests/adversarial/test_adv_0005_cde.py`
- `docs/revisiones/PR-0005/test_adv_0005_cde.ronda2.py.txt`: copia literal de `8c70c1c:tests/adversarial/test_adv_0005_cde.py`. Por el aislamiento de mi worktree la dejé en mi rama, no en tu working tree; hay que traerla de ahí.
- La versión original ya la tenías en `docs/revisiones/PR-0005/test_adv_0005_cde.original.py.txt`.

## Resultados reales

| Contra | Comando | Resultado |
|---|---|---|
| Código original del PR (mi worktree) | `uv run pytest -q -p no:randomly tests/adversarial/test_adv_0005_cde.py` | 12 failed, 1 passed (el 59, que no aplica sin sal) |
| Working tree corregido (`/home/claude/truckbi-security`, sin commit) | `/home/claude/truckbi-security/.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider tests/adversarial/test_adv_0005_cde.py` desde mi worktree; los paquetes salen de `/home/claude/truckbi-security/packages` | 12 passed, 1 failed |

- El único que falla contra la corrección es `test_adv0005_51_forged_compaction_hides_a_panic_without_trace`, con `el pánico desapareció sin rastro; replay = ['door.opened', 'door.opened']` y `PriorityEvidence(events=(), damaged=0, rolled_back=False)`.
- El 59 pasa contra la corrección: la búsqueda de un id libre sin tope lo resuelve.
- `ruff check` y `ruff format` quedaron limpios.

## Nota literal de qué cambié

- **Nombre.** `test_adv0005_51_forged_tombstone_hides_a_panic_without_trace` pasa a llamarse `test_adv0005_51_forged_compaction_hides_a_panic_without_trace`.
- **Escenario.** Era latido, pánico, latido. Ahora es `heartbeat(0), door(1), panic(2), door(3)`, con una sola compactación (`compact_heartbeats() == 1`).
  - Así el pánico queda rodeado de eventos que no son latidos, lejos de cualquier tramo real.
  - Eso demuestra que el ataque no depende de que el pánico esté pegado a un latido.
- **La manipulación depende del esquema que encuentra el test.**
  - Si existe `journal_gaps` (diseño nuevo), `_hide_panic_as_gap`:
    - lee `position` y `chain` de la fila del pánico;
    - la borra (`DELETE`);
    - inserta `journal_gaps(position, position, 1, chain)` copiando el eslabón ya guardado, sin calcular ningún hash;
    - sube en 1 `heartbeat_summaries.count` y `compactions.heartbeats`.
  - Si no existe (lápidas), `_hide_panic_as_tombstone` aplica las mismas dos sentencias de la ronda 2.
  - El test sigue rojo contra los dos diseños.
- **Aserción.** No cambió: o `replay()` da `JournalCorrupted`, o `p0_conflicts().rolled_back` es `True`.
- **Ningún otro test cambió.**

## Hallazgos (actualizados y nuevos)

### ADV-0005-51 (actualizado): un tramo forjado borra cualquier fila del journal sin calcular hashes

- Severidad: Alta
- Enfoque: E, D
- Veredicto: CONFIRMADO contra el working tree corregido.
- Ubicación: `sqlite_store.py`.
  - `_verify_chain` retoma la cadena desde `journal_gaps.chain` (líneas 1428-1447 de la versión leída).
  - `_verify_gaps` solo compara la suma de `journal_gaps.heartbeats` con `heartbeat_summaries` y `compactions`, y exige que ningún tramo tape una fila viva.
  - `_SQL_RECEIVED` suma los latidos de los tramos, y `_chain_at` usa `after`.
  - Ninguna de esas comprobaciones sabe qué tipo de fila había en la posición del tramo.
- Reproducción: el test de arriba, con cuatro sentencias SQL que solo copian valores. La cadena, `journal_head`, los recibidos y la marca de agua de `.writer` cierran, porque la fila borrada pasa a contar como un latido del tramo.
- Impacto:
  - Con el diseño de main, borrar una fila del medio obligaba a recalcular la cadena de todas las siguientes; el residual sin hashes de R22 era solo la cola.
  - Ahora el eslabón guardado de cualquier fila sirve como `chain` de un tramo falso. Cualquier P0 en cualquier posición se borra sin hashes y sin que la marca de agua lo vea.
  - Es más barato que el diseño de lápidas: allí había que cambiar el tipo; aquí basta copiar una columna.
- Cita que contradice. ADR-0014 §10 (sin cambios en el working tree) dice que la marca de agua "Detecta … un `DELETE` o un `UPDATE` de evidencia, por ejemplo un pánico sustituido por un evento P2".
- Corrección propuesta:
  - **Atar el tramo a las huellas de lo que borró, para que forjarlo obligue a calcular hashes.** Por ejemplo, que `journal_gaps` guarde una cadena propia sobre los `raw_sha256` de los latidos borrados, y que `heartbeat_summaries` guarde, por ventana, la misma cadena de huellas: el replay exige que coincidan.
  - **Llevar la cuenta y la cadena de los tramos a la marca de agua de `.writer`.** Así un tramo que aparece después de la última apertura sin una compactación registrada en la marca es una vuelta atrás.
  - **Si ian acepta el riesgo hasta la firma del journal,** corregir §10 y subir R23 a impacto Alto, porque deja de ser "reescritura coherente" y pasa a ser "copiar una columna".
- Estado: Abierto. Lo decide ian, junto con la elección entre tramos y lápidas.

### ADV-0005-60 (nuevo): la documentación sigue describiendo lápidas

- Severidad: Media (H)
- Enfoque: H
- Veredicto: CONFIRMADO por cita.
- Ubicación: en el working tree de `/home/claude/truckbi-security`:
  - `docs/arquitectura/adr/0014-journal-sqlite.md` §10 dice "La retención del PR B no borra filas del journal (§11: un latido compactado queda como lápida con su huella y su eslabón), así que la marca no se mueve y sigue valiendo".
  - §11, punto "Compactación", dice "su fila queda como lápida: sin bytes, con la misma huella y el mismo eslabón … El replay rechaza una lápida que no es latido P2".
  - `docs/seguridad/REGISTRO_RIESGOS.md`, R23: "un latido compactado es una lápida sin bytes … El replay exige que toda lápida sea `device.heartbeat`/P2".
  - `adr/0012-presupuesto-disco-y-retencion.md` y `SPRINT-02-PLAN.md` también mencionan lápidas. Por grep los tres tienen "lápida"; no revisé cada frase.
- Contradicción: `docs/sprints/SPRINT-02-PLAN.md` §5.5, "Compactación": "la fila del latido se borra del journal. Por cada tramo de posiciones borradas queda una fila en `journal_gaps`…". Y el código ya no tiene la columna `compacted`.
- Impacto: el ADR que fija la garantía de la marca de agua describe un mecanismo que ya no existe. Lo que promete (que la marca no se mueve porque no se borran filas, y que se rechaza una lápida que no es latido) ya no protege nada.
- Corrección propuesta: reescribir ADR-0014 §10 y §11 y R23 según el diseño que elija ian, con el residual de 51 dicho explícitamente.
- Estado: Abierto

### ADV-0005-59: corregido según mi corrida

- Contra el working tree, `test_adv0005_59_occupying_every_summary_id_suppresses_the_summary` pasa.
- No lo marco como Verificado: eso lo confirma un verificador distinto.

## Lo que no revisé del diseño nuevo, y por qué

- **El borde de `_chain_at` con `_INSIDE_GAP`.** Al ver un tramo creado después de la marca, la vuelta atrás no compara eslabón. Sospecho que un WAL viejo combinado con un tramo forjado que tape la fila marcada también pasaría, pero no lo reproduje.
- **El tope de crecimiento de `compacted_ranges` con secuencias salteadas.** Sería el análogo de 53b; tampoco lo probé.
