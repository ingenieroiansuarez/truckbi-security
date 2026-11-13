# ADV-0005 A/B, ronda 3: ajuste del 14 y un hallazgo nuevo (ADV-0005-15)

Ajusté la precondición del test 14 y encontré un hallazgo nuevo en la corrección, ADV-0005-15, de severidad Media. Las correcciones del 13 y del 14 cierran lo que pedían sus tests.

- **Commit:** `12824c4` en `adv/0005-ab`, ya en origin (antes era `7f2422a`).
- **Versión anterior literal:** `docs/revisiones/PR-0005/test_adv_0005_ab.ronda2.py.txt`, sacada con `git show 7f2422a:tests/adversarial/test_adv_0005_ab.py`.
- **Lint:** `ruff check`, `ruff format` y `mypy` en verde.

**Cómo lo corrí:** volví a copiar tu árbol de trabajo a `/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/fixed` (sin `.git`, `.venv` ni `mutants`), con `PYTHONPATH` apuntando a sus `src`, y corrí:

`UV_SYSTEM_CERTS=1 uv run pytest -q -p no:cacheprovider tests/adversarial/test_adv_0005_ab.py`

## Resultados reales contra la corrección de la ronda 3

`2 failed, 13 passed in 11.90s`.

| Test | Resultado |
|---|---|
| 01, 02, 02b, 02c, 03, 04, 05, 07, 08, 09, 10 | Pasan |
| 13 | Pasa: `forged_summary` se cuenta con alcance `"*"` |
| 14 (ajustado) | Pasa: el pánico que llega tarde entra `ACCEPTED` y llega al journal |
| 06 | Falla. Sigue abierto y lo decide ian |
| 15 (nuevo) | Falla (abajo) |

## Nota literal de qué cambié y por qué

- **14:** dentro del bucle de 260 vueltas, el `identity.failed` ahora puede recibir `AGGREGATED` o `REFUSED`; antes se exigía `AGGREGATED`. Al llegar al tope, el agregado que abriría otro rango recibe `REFUSED` (ronda 3), así que la condición vieja ya no vale. La aserción del hallazgo no cambió: el pánico que llega tarde tiene que recibir `ACCEPTED` y aparecer en `replay()`. Agregué al comentario del test una nota que explica el ajuste.
- **15:** es un test nuevo para el hallazgo de abajo.
- No toqué ningún otro test.

---

## Hallazgo nuevo contra la corrección

### ADV-0005-15: con el tope de 256 rangos lleno, la agregación queda desactivada para siempre en ese dispositivo y nada lo avisa

- Severidad: Media
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación:
  - `_retention.py` `ranges_full`: decide `REFUSED` cuando agregar abriría un rango más.
  - `aggregated_ranges` no se poda nunca.
  - `budget().degraded` no tiene en cuenta el tope.
- Reproducción: `test_adv_0005_15_full_range_cap_disables_aggregation_forever`, con `flood_individual_limit=1` y sin presupuesto.
  - 260 vueltas en las que se alterna un `identity.failed` con un `door.opened` aceptado; así el tope de 256 queda lleno.
  - Un día después (ventana nueva), llega una inundación de 5 `tamper.detected` con secuencias seguidas.
  - Resultado: `[ACCEPTED, REFUSED, REFUSED, REFUSED, REFUSED]` y `degraded=False`.
- Mecanismo: el primer evento después de N abre un rango y recibe `REFUSED`, sin avanzar `next_sequence`. El siguiente tampoco toca ningún rango, así que también recibe `REFUSED`. Como el tope nunca baja, reintentar no sirve.
- Contradicción: ADR-0012 dice que los eventos de desborde "no se guardan uno a uno: cada desborde incrementa, en la misma transacción en que se recibe, un contador persistido de la ventana". Con el tope lleno, ningún desborde se cuenta.
- Impacto:
  - Llenar el tope cuesta unos 16 KiB del espacio general, y el atacante lo hace una sola vez.
  - Desde ahí, ese dispositivo nunca más agrega `tamper.detected` ni `identity.failed` más allá de N, en ninguna ventana. Esos eventos no entran a ningún resumen y no hay señal de salud que lo muestre.
  - Para el reducer, una inundación de tamper real se ve igual que N eventos aislados.
- Corrección propuesta: que los rangos viejos venzan o se compacten de forma segura, por ejemplo podando los que quedan por debajo de la secuencia más baja todavía pendiente, o llevar una marca baja por dispositivo. Además, que un `REFUSED` causado por el tope encienda `degraded`.

## Lo que revisé y no encontró problema

- En la ronda 3 no se funde ningún rango, así que ningún hueco queda tapado (el 14 pasa).
- Los agregados que extienden o unen rangos siguen recibiendo `AGGREGATED`.
- `forged_summary` se cuenta con alcance `"*"` (el 13 pasa).

**No revisé:** mutantes, cobertura ni la suite completa contra la corrección. Solo corrí `tests/adversarial/test_adv_0005_ab.py`.
