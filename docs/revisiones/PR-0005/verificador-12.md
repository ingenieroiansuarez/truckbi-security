# Verificador 12 (V9-05 y V11-02)

Revisé el commit `a90dff4`, que es el merge del PR #9 en `main`. `git ls-remote origin main` devuelve `a90dff43c627ffd690342a09ca27952baeab1da2 refs/heads/main`, y es el `HEAD` de la copia de trabajo. La ref local `main` está desactualizada: apunta a `bd6189d`, el PR #1. Por eso no la usé. No modifiqué nada del repo: `git status --short` termina vacío.

## Veredictos

| Hallazgo | Severidad | Veredicto | Resumen |
|---|---|---|---|
| V9-05 | Baja | **VERIFICADO** | El docstring C2b del spec ya no dice "solo logra que entren filas de 64 B", y `SPRINT-02.md:57` dice "de tamaño mayor o igual". Las dos cosas coinciden con §5.5 y con `count_admitted` |
| V11-02 | Baja | **VERIFICADO** | `SPRINT-02.md:57` ya no tiene la regla de la ronda 10. Ahora describe la regla de la reserva entre límites y dice que ian aceptó V10-01 y V11-01 |
| V12-01 (nuevo) | Info | CONFIRMADO | C7, en el spec y en el plan, dice "hasta que entre uno de ese tamaño". C2b y el código borran con un tamaño mayor o igual |
| V12-02 (nuevo) | Baja | CONFIRMADO | El docstring C2b del spec y el de `count_admitted` siguen con la frase que el verificador 11 dijo que no es literal. El plan ya la precisó |

## Evidencia

### Historia de los cambios

```
$ git log --oneline -5 -- tests/spec/test_retention_saturation_spec.py docs/sprints/SPRINT-02.md
768081c docs(revision): ian acepta como riesgo V10-01 y V11-01 (R24)
390b81c docs(revision): consolida PR-0005 con los verificadores 6 a 11
90b81fb fix(adapters): el borrado hacia arriba exige la reserva entre límites (V9-01)
ffcf53d fix(adapters): degraded marca el store saturado (V3-01)
$ git diff 90b81fb HEAD -- tests packages | wc -l
0
```

- **`390b81c` y `768081c`:** solo tocan documentación: `PR-0005.md`, `verificador-11.md`, `SPRINT-02-PLAN.md`, `SPRINT-02.md` y `REGISTRO_RIESGOS.md`.
- **Código y tests:** desde `90b81fb` no cambió ningún test ni el código. Ningún test se debilitó con estas correcciones.

### Regla de referencia en el código

`packages/adapters/src/guardian_adapters/_retention.py:390-398` (`count_admitted`):

```python
    limit_cls = _LIMIT_OF[cls]
    own = policy.limit(limit_cls)
    if own is None:
        return
    for higher in _LIMITS[_LIMITS.index(limit_cls) :]:
        ...
        if 0 < stored <= size and (higher is limit_cls or own + stored <= _limit(policy, higher)):
```

- **Su propio límite:** se borra si `tamaño ≥ guardado`.
- **Un límite más alto:** además hace falta que `limit(propio) + guardado ≤ limit(alto)`.
- **Sin presupuesto:** no se borra nada.

### V9-05: VERIFICADO

Lo que citó el verificador 9 (`verificador-9.md:366-367`) y cómo está ahora:

1. **Spec.** El texto viejo era "Un emisor externo solo logra que entren filas de 64 B…". Se ve en `test_retention_saturation_spec.antes-v9-01.py.txt:27`. El texto actual está en `tests/spec/test_retention_saturation_spec.py:27-41`:
   - L27: "C2b (Cuándo se borra). Cuando entra un evento de tamaño mayor o igual al guardado".
   - L37-40: "Un agregado de un emisor externo cobra filas de 64 B, que no borran el rechazo de un latido; un evento suyo `ACCEPTED` (por ejemplo un `tamper.detected` de hasta 499 B, S-20) solo entra si había lugar para su tamaño."
   - `grep -n "solo logra"` sobre `tests/` y `docs/sprints/` no devuelve nada.

   El texto coincide con `SPRINT-02-PLAN.md:275` y `:278`.
2. **`SPRINT-02.md:57`.** Ahora dice "se borra cuando entra un evento de tamaño mayor o igual". Coincide con `stored <= size`.
3. **Búsqueda fuera de los registros de revisión.** Corrí `grep -rn "sigue cabiendo\|cabe también después\|de ese tamaño"` sobre `docs`, `packages` y `tests`, excluyendo `docs/revisiones/PR-0005/`.
   - No queda ningún "de ese tamaño" que describa C2b.
   - Solo aparece en C7: plan `:284`, spec `:53`, `:1516` y `:1545`. Eso es otra regla y va en V12-01.

### V11-02: VERIFICADO

```
$ grep -n "sigue cabiendo" docs/sprints/SPRINT-02.md
(sin salida)
```

`docs/sprints/SPRINT-02.md:57` dice ahora, literal: "ian aceptó como riesgo los dos residuales, V10-01 y V11-01, el 2026-11-14. […] Por cada límite se guarda el rechazo más grande, y se borra cuando entra un evento de tamaño mayor o igual. En un límite más alto, solo si la reserva entre los dos límites alcanza para el rechazo."

- **La regla:** el texto equivale a `own + stored <= _limit(policy, higher)`. No copia la fórmula, pero la fórmula sí está en `SPRINT-02-PLAN.md:275`.
- **Los dos residuales:** el texto los nombra como decididos por ian. Es coherente con `PR-0005.md:23,82,84` ("Aceptado como riesgo (ian, …)") y con `REGISTRO_RIESGOS.md:30` (R24). Yo no puedo confirmar la decisión de ian en sí: solo que los documentos la registran de forma coherente.
- **Cambio en `768081c`:** solo cambió "Quedan dos residuales para ian" por "ian aceptó como riesgo…". Lo vi con `git log -L57,57:docs/sprints/SPRINT-02.md`.

### No se rompió nada

```
$ export UV_SYSTEM_CERTS=1; unset UV_NATIVE_TLS
$ uv run pytest -q -p no:cacheprovider --no-cov tests/spec/test_retention_saturation_spec.py tests/unit/adapters/test_sqlite_store_retention.py
158 passed in 32.19s
```

Son los mismos 158 que `verificador-11.md` informó sobre el working tree (`run_against.sh wt → 158 passed`). No corrí la suite completa, porque desde `90b81fb` no cambió código ni tests. El verificador 11 ya informó la suite completa sobre ese código: 3151 passed y 100 % de cobertura.

## Hallazgos nuevos

### V12-01: C7 dice "uno de ese tamaño" y la regla es "de ese tamaño o más"

- **Severidad:** Info (documentación).
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `SPRINT-02-PLAN.md:284`: "o hasta que entre uno de ese tamaño".
  - `tests/spec/test_retention_saturation_spec.py:53`, el mismo texto en C7.
  - El mismo spec en `:1516` ("se borra cuando entra uno de ese tamaño (C2b)").
- **Reproducción:** `grep -n "de ese tamaño" docs/sprints/SPRINT-02-PLAN.md tests/spec/test_retention_saturation_spec.py`, y comparar con L27 ("de tamaño mayor o igual") y con `stored <= size` en `_retention.py:397`.
- **Por qué importa poco:** el spec copia fielmente al plan, y "hasta que" admite que el primero que entre sea más grande. Pero es la misma imprecisión que V9-05 corrigió en `SPRINT-02.md`.
- **Corrección propuesta:** decir "o hasta que entre uno de ese tamaño o más" en el plan y, por el especificador, en el spec.

### V12-02: el docstring C2b del spec y el de `count_admitted` dicen que el límite de abajo "nunca ocupa" la reserva

- **Severidad:** Baja (documentación, sin efecto en el código).
- **Veredicto:** CONFIRMADO.
- **Ubicación:**
  - `tests/spec/test_retention_saturation_spec.py:33-34`: "Lo que entra al límite de abajo nunca ocupa esa reserva, así que el rechazo cabe aunque después se llene".
  - `packages/adapters/src/guardian_adapters/_retention.py:386`: "el espacio de abajo no la puede ocupar, así que el rechazo cabe aunque después se llene".
- **El antecedente:** `verificador-11.md:235` explicó que esa frase no es literal: eventos `protected`, o P0 más chicos, sí pueden ocupar la reserva, solo con `used ≥ límite general`, y entonces `degraded` ya es `True`. El plan ya está precisado en `SPRINT-02-PLAN.md:275`: "Mientras `degraded` está en `False`, lo usado no pasa del límite general […] Un evento `protected` sí puede ocupar la reserva crítica, pero solo con `used ≥ límite general`". Los dos docstrings no se actualizaron.
- **Reproducción:** `grep -rn "no la puede ocupar\|nunca ocupa esa" packages tests`, y comparar con `SPRINT-02-PLAN.md:275`.
- **Corrección propuesta:** alinear los dos docstrings con el texto de §5.5:
  - el del spec, el especificador;
  - el de `count_admitted`, el autor.
  
  No cambia ningún test ni el código.

## Archivos revisados (no modificados)

- `/home/claude/truckbi-security/docs/sprints/SPRINT-02.md`
- `/home/claude/truckbi-security/docs/sprints/SPRINT-02-PLAN.md`
- `/home/claude/truckbi-security/tests/spec/test_retention_saturation_spec.py`
- `/home/claude/truckbi-security/packages/adapters/src/guardian_adapters/_retention.py`
- `/home/claude/truckbi-security/docs/revisiones/PR-0005.md`
- `/home/claude/truckbi-security/docs/revisiones/PR-0005/verificador-9.md`
- `/home/claude/truckbi-security/docs/revisiones/PR-0005/verificador-11.md`
- `/home/claude/truckbi-security/docs/seguridad/REGISTRO_RIESGOS.md`

**Pendiente de consolidar:** `PR-0005.md:81` y `:85` siguen con V9-05 y V11-02 como "Corregido, sin verificar". Hay que pasarlos a verificados, citando este informe.
