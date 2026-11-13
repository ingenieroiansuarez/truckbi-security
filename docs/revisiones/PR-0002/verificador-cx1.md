# Verificación independiente de CX-1: `model_copy` con `None` explícito en vínculos opcionales

**Veredicto: Verificado.** El hallazgo era real en `175e410` y `9977406` lo corrige. No encontré variantes abiertas ni regresiones.

Trabajé en un clon aparte en `/tmp/claude-0/ver-cx1`, en el commit `9977406`. El repositorio original no se tocó: sigue en `9977406` y `git status --short` devuelve 0 líneas. No hice commits ni push.

## 1. El hallazgo era real en 175e410

En el clon puse el `events.py` de `175e410` y corrí una sonda (`/tmp/claude-0/probe.py`). La sonda primero pone un vínculo con `model_copy(update={k: UUID(int=7, version=4)})` y después pide `update={k: None}`.

```
== 175e410 events.py
correlation_id None -> 00000000-0000-4000-8000-000000000007
correlation_id None in json -> True
causation_id None -> 00000000-0000-4000-8000-000000000007
causation_id None in json -> True
both None -> (UUID('...0007'), UUID('...0007'))
MappingProxy -> 00000000-0000-4000-8000-000000000007
custom Mapping None -> 00000000-0000-4000-8000-000000000007
deep=True -> 00000000-0000-4000-8000-000000000007
```

El ID original se conservaba sin ningún aviso. La causa es la que señala el hallazgo: `_to_json_dict(self)` ya trae el vínculo, y `_plain_envelope(update)` descarta el `None`, así que `data.update` no lo pisa.

## 2. La corrección lo cierra

Con el `events.py` de `9977406` y la misma sonda:

```
correlation_id None -> None
correlation_id None in json -> False
causation_id None -> None
causation_id None in json -> False
both None -> (None, None)
one None other kept -> (None, UUID('00000000-0000-4000-8000-000000000007'))
MappingProxy -> None
custom Mapping None -> None
deep=True -> None
```

**El test fallaría sin la corrección.** Lo corrí con el `events.py` de `175e410` y el test de `9977406`:

```
$ uv run -q pytest -q -p no:cacheprovider "tests/unit/contracts/test_events.py::test_model_copy_with_explicit_none_clears_the_link"
E       AssertionError: assert UUID('00000000-0000-4000-8000-000000000007') is None
FAILED tests/unit/contracts/test_events.py::test_model_copy_with_explicit_none_clears_the_link[correlation_id]
FAILED tests/unit/contracts/test_events.py::test_model_copy_with_explicit_none_clears_the_link[causation_id]
2 failed in 0.40s
```

Después restauré el archivo de `9977406`; `git status` quedó limpio.

**Mutantes evidentes (razonados, no ejecutados).** No corrí mutation testing; esto es un razonamiento sobre el código:
- Si se quita el bucle `pop`, o si se cambia `is None` por `is not None`, el test falla, porque el vínculo se conserva.
- Si se quita `key in update and`, sale `KeyError` al poner el vínculo y el test falla.
- La última aserción del test (el update de `sequence` conserva el vínculo) mata un mutante que quitara el vínculo siempre.

## 3. Variantes y regresiones buscadas

Todo con `9977406`, sondas `/tmp/claude-0/probe.py` y `/tmp/claude-0/probe2.py`.

| Caso | Resultado | Valoración |
|---|---|---|
| Campos obligatorios a `None` (`event_id`, `tenant_id`, `sequence`, `payload`, `occurred_at`, `schema_version`, `boot_id`) | `ContractViolation $.<campo>: no cumple la regla 'type' del schema` | Correcto: se siguen rechazando y no se borran. El bucle solo actúa sobre `_OPTIONAL_LINKS`. Era igual en `175e410`. |
| Clave desconocida `{"foo": 1}` y `{"foo": None}` | `ContractViolation $: ... additionalProperties` | Correcto: el `None` en una clave desconocida no se descarta en silencio. |
| Clave que no es cadena `{1: None}` | `ContractViolation $: clave de objeto que no es cadena` | Correcto. |
| `{"causation_id": None, "correlation_id": UUID(8)}` | `correlation=...0008`, `causation=None` | Correcto. |
| `{"causation_id": None, "event_id": None}` | `ContractViolation $.event_id` | Correcto: el `pop` no deja pasar una actualización inválida. |
| `MappingProxyType` y un `Mapping` propio (no `dict`) | Vínculo quitado | Correcto. |
| `update={}` y `update=None` | Copia igual al original | Correcto. |
| UUID inválido, `pin` en el payload, `source` fuera del enum | `ContractViolation` (`oneOf`, `additionalProperties`, `enum`) | `model_copy` sigue validando todo contra el schema. |
| `deep=True` con `None` | Vínculo quitado | Correcto. |
| El original tras la copia | `original intacto: ...0007` | Sin efecto lateral: `update` no se modifica, solo el `data` local. |
| Coherencia con las otras vías | `validate_event` con `"correlation_id": null`, `GuardianEvent(**d)` y `model_validate(d)` dan `correlation_id=None` | `model_copy` ahora se comporta igual que las demás vías de construcción. |

**Observación menor (no es un defecto):** `_to_json_dict` sigue repitiendo la tupla literal `("correlation_id", "causation_id")` en lugar de usar `_OPTIONAL_LINKS`. Si un día se añadiera otro vínculo opcional, habría que cambiarlo en dos sitios. No afecta al comportamiento actual.

## 4. Comandos requeridos (en `/tmp/claude-0/ver-cx1`, commit 9977406, con `UV_SYSTEM_CERTS=1` y sin `UV_NATIVE_TLS`)

```
$ uv run pytest -q -p no:cacheprovider tests/unit tests/spec --cov
...
packages/contracts/src/guardian_contracts/events.py        113      0     26      0  100.00%
...
TOTAL                                                      718      0    180      0  100.00%
Required test coverage of 100.0% reached. Total coverage: 100.00%
1616 passed in 55.26s
exit=0

$ uv run ruff check . && uv run mypy
All checks passed!
Success: no issues found in 16 source files
exit=0
```

## Conclusión

- **Estado de CX-1: Verificado.** El defecto existía en `175e410`, `9977406` lo cierra, y el test nuevo lo detecta: falla sin la corrección y pasa con ella.
- No encontré regresiones. Los campos obligatorios, las claves desconocidas y la validación completa contra el schema se comportan igual que antes.
- **Riesgo que queda:** no corrí mutation testing en esta verificación. La matanza de mutantes del apartado 2 es razonada; confírmenla con la herramienta de mutación del proyecto.
