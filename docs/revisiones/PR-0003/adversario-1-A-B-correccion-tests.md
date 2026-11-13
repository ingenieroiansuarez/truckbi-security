## Corrección de los tests ADV-0003 01, 02, 02b, 07, 08a y 08b

Tenías razón en los seis: cada uno fijaba el defecto como precondición o pedía algo imposible. Los corregí en un commit nuevo. Los hallazgos siguen igual; solo cambió la parte que fijaba el defecto o pedía lo imposible.

Contra `dd4aaed`, los seis siguen fallando por el defecto. No los corrí contra tus correcciones sin commit: están en el checkout principal y desde mi worktree aislado no puedo usarlo. Confírmalo tú corriendo `uv run pytest tests/adversarial/test_adv_0003_ab.py` en tu checkout.

- **Worktree:** `/home/claude/truckbi-security/.claude/worktrees/agent-a3ad01e080c12c083`
- **Rama:** `adv/3-ab`; commit nuevo `9343d3f` (encima de `3997892`). No hice push.
- **Archivo:** `/home/claude/truckbi-security/.claude/worktrees/agent-a3ad01e080c12c083/tests/adversarial/test_adv_0003_ab.py`

## Qué cambió en cada test

**01 (callback que lanza)**
- Quité la precondición "el escritor murió" y la exigencia de `error is not None`.
- Ahora pasa con cualquiera de estas dos salidas: el pánico aceptado llega con ACK (callback aislado, como lo hiciste), o `offer` lo rechaza y `error` explica por qué.
- Cuelgue: `stop()` está ahora en un `finally` y la espera del ACK tiene un límite de 5 s. Con el escritor vivo, ya no queda un hilo colgado.

**02 (fila dañada en el inbox)**
- Quité la precondición `isinstance(error, JournalCorrupted)` y el `offer` posterior a `stop()`. Coincido en que un pipeline detenido tiene que rechazar.
- Ahora ofrece el pánico (seq 1) y otro evento (seq 2) **antes** de `stop`. Exige 2 ACK y que las secuencias {1, 2} estén en el journal.

**02b (reinicio con la fila dañada)**
- Quité el `pytest.raises(JournalCorrupted)` en la primera llamada.
- Ahora hace hasta 3 pasadas de `process_inbox` sin fallar por `JournalCorrupted`. Exige que la secuencia 1 (el pánico) esté en el journal y la 0 (la fila dañada) no.

**07 (manipulación del journal)**
- Lo separé en dos: 07 (fila editada con la huella recalculada) y 07b nuevo (fila borrada). Juntos, una detección enmascaraba a la otra.
- Los dos exigen `pytest.raises(JournalCorrupted)`, sea al abrir o durante el replay. Ya no piden el contenido original.

**08a (alias con escritor vivo)**
- Ahora acepta `StoreLocked` o `UnsafePath`. Sigue fallando con el `StoreError` genérico.

**08b (alias tras kill -9)**
- Si el alias se rechaza con `StoreLocked` o `UnsafePath`, el test pasa, siempre que la base original conserve los 40 confirmados (`next_sequence == 40`).
- Si el alias abre, tiene que ver los 40 confirmados y conservar su ACK.

## Resultado contra `dd4aaed`

`uv run pytest -q -rA tests/adversarial/test_adv_0003_ab.py`: **14 failed, 1 passed**. Hay un test más porque 07 se dividió en dos. El que pasa es `test_adv_0003_03_sqlite_errorcode_is_extended`, a propósito. `ruff check` y `ruff format` pasan.

Cada uno de los seis falla por el defecto, no por la estructura del test:

| Test | Mensaje de fallo |
|---|---|
| 01 | `accepted=True, acks=[], error=None` |
| 02 | `ACK recibidos: 0, error=JournalCorrupted('una fila no coincide con su huella')` |
| 02b | "el pánico nunca pasa al journal mientras la fila dañada exista" |
| 07 y 07b | `DID NOT RAISE JournalCorrupted` |
| 08a | `StoreError` genérico (SQLITE_IOERR_SHORT_READ) |
| 08b | `el alias vio next_sequence=0 con 40 eventos confirmados` |

No toqué 03, 04, 05, 06 ni el informe de hallazgos. La entrada "Reproducción" de ADV-0003-07 en el informe original describe un solo test que combinaba edición y borrado; ahora son dos tests con `pytest.raises`, y el hallazgo es el mismo.
