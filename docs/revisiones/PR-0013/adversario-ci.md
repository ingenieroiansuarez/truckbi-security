# Revisión adversarial ADV-0013-CI: CI de G08 en trozos y G19 P3 (PR #13)

- Revisor: subagente adversarial nuevo. No soy el autor y no recibí su razonamiento.
- Cambio: `git diff 3bd7dad e8d50d2` (980f857, 7f4d1e5, 69b138d, 18d32c2, e8d50d2).
- Zona: `.github/workflows/ci.yml` (mutation-plan, mutation-shard, mutation, load, load-p3), `tools/g08_shards.py`, `tests/unit/test_g08_shards.py`, `EXEMPT` en `tools/check_mutation.py`.
- Enfoques: A, B, C, E y F. Amplié a H (documentación) y a `long-runs.yml`.
- Copia de trabajo: worktree `/tmp/adv-ci`, rama local `adv/0013-ci`, commit `baa52cc`. No hice push.
- Reproducciones: `tests/adversarial/test_adv_0013_ci.py`. Con `uv run pytest tests/adversarial/test_adv_0013_ci.py -q -p no:cacheprovider` dan **6 rojos y 1 verde**. El verde es un test de guarda que falta en la suite del autor.
- Evidencia externa: API REST de GitHub, run `47460394793` (commit 18d32c2) y run `49548214886` (e8d50d2, todavía en curso al revisar).

---

### ADV-0013-CI-01: un archivo fuente renombrado y modificado se salta G08 entero

- Severidad: Alta
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `.github/workflows/ci.yml:179`, `git diff --name-only --diff-filter=AM "$BASE_SHA"...HEAD`
- Reproducción:
  - Test: `test_adv_0013_ci_01_a_renamed_and_edited_source_is_still_mutated`. Extrae el comando literal del job `mutation-plan` y lo corre sobre un repo temporal donde `store.py` pasa a `store_v2.py` con un cambio de lógica.
  - Resultado: `assert [] == ['packages/ad.../store_v2.py']`. `git diff --name-status` informa `R097`, y el filtro `AM` lo excluye porque git 2.43 detecta renombres por omisión.
- Impacto:
  - Si el PR solo renombra y modifica, `files` queda vacío, el plan emite `shards=[]` y el job `mutation` imprime "sin código fuente cambiado: G08 no aplica". La compuerta da verde sin mutar nada.
  - Si el PR toca además otros archivos, el renombrado queda fuera del cálculo sin aviso.
  - Basta una similitud del 50 % para que git lo trate como renombre, así que el cambio de lógica puede ser grande. Es realista en un refactor, por ejemplo partir `sqlite_store.py`.
  - La única red es la mutación completa de cierre de sprint, que hoy no puede terminar en runners alojados (ADV-0013-CI-04).
  - La línea ya existía antes del PR, pero está en la zona revisada y el PR reescribió este job.
- Corrección propuesta:
  - Usar `--no-renames --diff-filter=AM` o `--diff-filter=d`, y agregar `-z` (ver ADV-0013-CI-02).
  - El job `mutation` debería afirmar que cada archivo de `FILES` tiene `mutant_glob` o está declarado fuera de alcance.
- Estado: Abierto

### ADV-0013-CI-02: un nombre de archivo no ASCII llega citado y se descarta en silencio

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: `.github/workflows/ci.yml:179`, junto con `tools/check_mutation.py` (`mutant_glob` y `files_without_mutants`).
- Reproducción:
  - Test: `test_adv_0013_ci_02_a_non_ascii_source_name_reaches_the_gate_unquoted`.
  - Con `core.quotePath` por omisión, git emite `"packages/adapters/src/guardian_adapters/se\303\261al.py"`, comillas incluidas.
  - `mutant_glob` ve el sufijo `.py"`, devuelve `None`, y `files_without_mutants` lo salta con `continue`.
- Impacto: si el PR trae además otro archivo, el nuevo módulo no se muta ni se marca. Es poco probable, porque CLAUDE.md pide nombres de archivo en inglés.
- Corrección propuesta: `git -c core.quotePath=false diff -z ...` con `mapfile -d ''`.
- Estado: Abierto

### ADV-0013-CI-03: `load` y `load-p3` corren a la vez y reintroducen la contención que ADR-0015 resolvió

- Severidad: Media
- Enfoque: F
- Veredicto: CONFIRMADO, por lectura y por test
- Ubicación: `.github/workflows/ci.yml:324` y `:345`. Los dos jobs tienen el mismo `needs` y ninguno depende del otro.
- Reproducción:
  - Test: `test_adv_0013_ci_04_f_load_profiles_do_not_run_at_the_same_time` (rojo).
  - Las dos frases que se contradicen:
    - ci.yml:340: "Mismas dependencias que G19 para medir sin contención en el runner propio (ADR-0015)".
    - ADR-0015, Consecuencias: "G19 corrió a la vez que los otros 8 jobs y falló dos veces por contención (822 y 878 ev/s frente a la base de 1375)".
  - Con el mismo `needs`, los dos jobs de carga arrancan juntos en el runner propio.
- Impacto:
  - Con `CI_RUNNER=self-hosted`, P1/P2 (throughput) y P3 (drenaje de 15 min) se miden compitiendo entre sí. Es el mismo modo de falla que documenta el ADR.
  - Da rojos falsos y mediciones no comparables con la línea base.
  - En runners alojados no ocurre, porque cada job tiene su VM.
- Corrección propuesta: `load-p3: needs: [..., load]`, o al revés.
- Estado: Abierto

### ADV-0013-CI-04: la mutación completa de cierre de sprint (`long-runs.yml`) no cabe en un runner alojado y no tiene el tope de memoria

- Severidad: Media
- Enfoque: F
- Veredicto: CONFIRMADO, por cita y por la medición del propio PR
- Ubicación: `.github/workflows/long-runs.yml:27-40`. Es un solo job, con `timeout-minutes: 300`, sin `ulimit -v`, y corre `tools/mutation.py run` sobre todo el repo.
- Reproducción:
  - Test: `test_adv_0013_ci_05_f_full_mutation_has_the_memory_cap_of_the_pr_shards` (rojo).
  - Medición, run 47460394793:
    - Los 16 trozos sumaron **517 min** de runner para 5 336 mutantes.
    - Cada trozo tiene unos 7 min de preparación, así que la mutación pura fue de unos 405 min.
    - El total del repo es 9 306 mutantes (contador `272/9306` de mutmut), es decir, unos 700 min en un job. Eso supera los 300 min del timeout y el límite de 6 h.
  - El propio PR lo dice:
    - ci.yml:171: "el PR #13 (9 306 mutantes) no cabía en un job".
    - ci.yml:231-234: sin el tope, un mutante "llenaba los 16 GB del runner y GitHub lo apagaba".
  - QUALITY_GATES G08 exige la mutación "completo al cierre de sprint".
- Impacto:
  - Desde el 2026-12-03 el CI corre en `ubuntu-latest` (RUNNER_LOCAL, Estado). En esas condiciones la compuerta de cierre de sprint no puede pasar: se corta por tiempo o el runner muere por memoria.
  - Es justo la red que debería atrapar ADV-0013-CI-01.
- Corrección propuesta: reutilizar `g08_shards.py plan/names/merge` en `long-runs.yml` con todos los archivos de `source_paths`, y con `ulimit -v`.
- Estado: Abierto

### ADV-0013-CI-05: los tiempos están calibrados para runners de 4 vCPU (repo público), y la documentación dice repo privado con 2 vCPU

- Severidad: Media
- Enfoque: F / H
- Veredicto: PLAUSIBLE para la proyección de tiempos; CONFIRMADO para la contradicción entre documentos.
- Ubicación: ci.yml:171, 335, 342-347; `tools/g08_shards.py:3`; QUALITY_GATES §0; ADR-0015.
- Reproducción:
  - Lo que dicen los documentos:
    - ci.yml:171: "Los runners de GitHub tienen 4 vCPU".
    - QUALITY_GATES §0: "en repos privados el runner estándar tiene 2 vCPU compartidas".
    - ADR-0015: "El repo es privado".
  - Lo que dice la API: `gh api repos/ingenieroiansuarez/truckbi-security` devuelve `{"private":false,"visibility":"public"}`.
  - Las medidas del PR (P3 de unos 24 min, trozo más lento de 117 min) se tomaron con el repo público.
- Impacto:
  - Si el repo vuelve a ser privado (2 vCPU, 7 GB), P3 tardaría unos 2× (≈ 20 min de armado + 22 de drenaje + 6 de verificación ≈ 48 min). Eso supera `timeout-minutes: 45` y el job termina "cancelled" por tiempo, no rojo con la medida.
  - Los trozos de G08 (≈ 234 min en el peor caso) todavía caben en 340.
- Corrección propuesta:
  - Dimensionar `load-p3` para 2 vCPU.
  - En los comentarios, dejar dicho de qué visibilidad dependen las medidas.
  - Actualizar ADR-0015 y QUALITY_GATES §0 con el estado real del repo.
- Estado: Abierto

### ADV-0013-CI-06: el comentario de `load-p3` supone que el drenaje se corta a los 15 min, pero el test no tiene plazo

- Severidad: Baja
- Enfoque: F
- Veredicto: CONFIRMADO, por cita
- Ubicación: ci.yml:342-345 frente a `tests/load/test_sync_backlog_load.py:126` y `:137`.
- Reproducción:
  - El comentario dice: "45 min deja margen para el peor caso del drenaje (15 min)".
  - El test hace `while edge.outbox_state().pending:` sin límite, y recién después afirma `assert drain_s <= DRAIN_LIMIT_S`.
  - El peor caso del drenaje no está acotado a 15 min.
- Impacto:
  - Un drenaje lento consume el timeout del job y la conclusión queda "cancelled", no rojo con `drain_s`.
  - Ya se observó "cancelled" por timeout en el job `load` del run 47460394793, cortado a los 15 min exactos.
- Corrección propuesta: cortar el bucle al superar `DRAIN_LIMIT_S` y fallar con la medida. No cambia el umbral.
- Estado: Abierto

### ADV-0013-CI-07: repo público con runners propios todavía registrados; se cumplió la condición de revisión de ADR-0015

- Severidad: Alta
- Enfoque: E
- Veredicto: PLAUSIBLE. No pude consultar runners ni la política de aprobación de forks porque el proxy devolvió 403.
- Ubicación: ADR-0015 §Consecuencias; RUNNER_LOCAL §Estado; todos los `runs-on` de ci.yml.
- Reproducción:
  - El repo es público según la API.
  - RUNNER_LOCAL: "Los runners del PC quedan instalados por si hay que volver", con el usuario `runner` "en los grupos `sudo` y `docker`".
  - ADR-0015: "Esto es aceptable mientras el repo sea privado y con un solo autor. **Se vuelve a revisar el día que el repo acepte PR de otra persona.**"
  - En `pull_request`, el workflow que corre es el de la rama del PR, así que un fork puede escribir `runs-on: [self-hosted, truckbi]` aunque `vars.CI_RUNNER` no le llegue.
  - Según community discussion #44322, las variables no se pasan a PR de forks. Por eso el vector no es la variable, sino editar el `runs-on`.
- Impacto: si algún runner `truckbi-wsl-*` está en línea y la aprobación de forks lo permite, un PR externo ejecuta código en el PC de ian con un usuario equivalente a root (sudo y docker).
- Corrección propuesta:
  - Mientras el repo sea público, dar de baja o detener los runners `truckbi-wsl-*`.
  - Exigir aprobación para todos los colaboradores externos.
  - Actualizar ADR-0015.
- Estado: Abierto

### ADV-0013-CI-08: un PR que solo toca un archivo de `EXEMPT` deja G08 en rojo

- Severidad: Baja
- Enfoque: A
- Veredicto: CONFIRMADO
- Ubicación: job `mutation` de ci.yml, junto con `check_mutation.check()` (`if not result:`).
- Reproducción:
  - Test: `test_adv_0013_ci_03_...` (rojo para las dos entradas de `EXEMPT`).
  - Ningún trozo sube `.meta` ("no tiene mutantes", confirmado en el log del trozo de `guardian_mock_cloud/__init__.py`), y `check_mutation --only <exento>` termina en "no hay resultados de mutmut".
- Impacto: es un rojo falso; la compuerta falla del lado seguro. La exención que agrega este PR solo funciona si el mismo PR cambia otro archivo.
- Corrección propuesta: si todos los archivos de `--only` están en `EXEMPT` o no se mutan, informar "no aplica" y salir con 0.
- Estado: Abierto

### ADV-0013-CI-09: los tests de `g08_shards.py` no fijan el tamaño de trozo por omisión; `tools/` queda fuera de cobertura y de mutación

- Severidad: Baja
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `tools/g08_shards.py:32` (`DEFAULT_PER_SHARD`) y `:89` (valor por omisión de `--mutants`).
- Reproducción:
  - Mutación manual contra `tests/unit/test_g08_shards.py`:
    - Sobreviven `DEFAULT_PER_SHARD = 600 → 6000` y `Path("mutants") → Path("mutantz")`.
    - Mueren: ignorar `--per-shard`, quitar el `continue` del conflicto, `ceil` por `//+1`, y partir en bloques contiguos.
  - Cobertura del archivo con su test: 98,18 %; falta la línea 115.
  - CI no mide `tools/` (`[tool.coverage.run] source` solo tiene `guardian_*`) y mutmut no lo muta. Aun así, esta herramienta decide el resultado de G08.
  - El workflow usa justo los valores por omisión, porque llama a `plan` sin `--per-shard`.
- Impacto: una regresión a 6000 rompería el "a lo sumo 600" de QUALITY_GATES sin que ningún test falle; solo se vería por timeouts en CI.
- Corrección propuesta: agregar `test_adv_0013_ci_06` (ya incluido, en verde) o un equivalente en `tests/unit`.
- Estado: Abierto

### ADV-0013-CI-10: documentación desactualizada o inexacta

- Severidad: Baja
- Enfoque: H
- Veredicto: CONFIRMADO
- Reproducción:
  - `docs/mantenimiento/RUNNER_LOCAL.md:51`: "Si toca `sqlite_store.py` son unos 4000 mutantes ... por eso su `timeout-minutes` es 240."
    - El job ya no existe con ese timeout; ahora son trozos de 340 min.
    - `sqlite_store.py` tiene 1 777 mutantes (593 + 592 + 592 en los logs).
  - ci.yml:171: "el PR #13 (9 306 mutantes)". 9 306 es el total del repo. Los archivos que cambia el PR suman 5 336: la suma de los trozos coincide con la compuerta (1071 + 1072 + 3193).
  - ADR-0015 dice "El repo es privado", y la API dice público (ver ADV-0013-CI-05 y ADV-0013-CI-07).
- Corrección propuesta: actualizar RUNNER_LOCAL, el comentario de ci.yml y ADR-0015 (METODOLOGIA §6).
- Estado: Abierto

### ADV-0013-CI-11: preparación repetida en cada trozo y `gen.log` dentro del árbol de trabajo

- Severidad: Info
- Enfoque: F
- Veredicto: CONFIRMADO, por log
- Ubicación: ci.yml:189 y :236.
- Reproducción:
  - Cada trozo repite `uv sync`, la generación completa y la corrida limpia de mutmut: unos 6-7 min, y unos 110 de los 517 min de runner en el run 47460394793.
  - Como `gen.log` se escribe en la raíz, mutmut avisa: "Warning: 1 non-Python file(s) changed since the last full run: gen.log".
- Corrección propuesta: escribir el log en `$RUNNER_TEMP`.
- Estado: Abierto

---

## Lo que intenté y no encontró problema

**Inyección (E)**
- `matrix.file` solo llega a la shell por `env:` (`FILE`, `PART`, `PARTS`). En `name:` es solo texto que se muestra.
- `files` se arma con `jq -c` y `shards` con `json.dumps`: los dos son JSON de una línea.
- git cita los nombres con saltos de línea, así que no se puede inyectar en `$GITHUB_OUTPUT`.
- Las salidas no se reevalúan como expresiones.

**Permisos y artefactos (E)**
- `permissions: contents: read` y `persist-credentials: false` en todos los jobs.
- `download-artifact` sin `run-id` solo baja artefactos del mismo run.
- `merge` usa `rglob` relativo a cada raíz, así que no hay path traversal.
- Los `.meta` no contienen secretos. El repo es público, así que cualquiera puede bajarlos durante 7 días; no tienen datos sensibles.

**El job `mutation` falla del lado seguro**
- Plan fallido → `test "$PLAN" = success`.
- Trozo fallido o cortado → `test "$SHARDS" = success`.
- Mutante que nadie corrió → queda `null`, cuenta como "not checked" y hace fallar.
- Resultados contradictorios entre trozos → `merge` sale con 1.
- `shards` vacío o JSON inválido → el trozo falla y la compuerta queda en rojo.
- En push a `main`, mutation-plan, mutation-shard y mutation se omiten, y `load`/`load-p3` igual corren por `!cancelled()`.

**Reparto (A)**
- `shard_names` intercalado cubre cada nombre exactamente una vez.
- El plan y los trozos generan los mutantes del mismo commit.
- Si la generación no fuera determinista, quedarían mutantes `null` y la compuerta fallaría, no daría verde.
- La suma de trozos (5 336) coincide con el total que puntúa la compuerta en el run real.

**Tope `ulimit -v` de 2 GB (F)**
- Medí la suite L1 completa en este entorno (4 vCPU): VmPeak de 541 MB y un solo hilo.
- Hay unas 3,7× de margen, así que no veo riesgo de `MemoryError` espurios que inflen el puntaje.

**Límites de GitHub (F)**
- Con 33 archivos el peor caso es de unos 50 trozos, por debajo del límite de 256 de la matriz.
- Las salidas pesan pocos KB, frente al límite de 1 MB.
- El trozo más lento midió 117 min, frente a un timeout de 340. Aun así, el número de mutantes por trozo no acota el tiempo: hubo 117 frente a 49 min con 593 y 592 mutantes.

**Tests del autor (B)**
- Las mutaciones manuales de la lógica de `plan`, `shard_names` y `merge` mueren. Solo sobreviven los valores por omisión de la CLI (ADV-0013-CI-09).

**Entrada nueva de `EXEMPT`**
- `guardian_mock_cloud/__init__.py` de verdad solo reexporta, y `tests/unit/mock_cloud/test_mock_cloud.py` existe.
- `EXEMPT` solo omite el chequeo de archivo sin mutantes; los umbrales de dominio no cambian.

**Invariantes de seguridad física (C)**
- El cambio solo toca CI y herramientas.
- No hay rutas a actuadores ni cambios en `domain` o `contracts`, y no se baja ningún umbral: G08 sigue en 90/80 y P3 en 15 min.
- No encontré nada que afecte INV-01 a INV-07.

## Lo que no pude revisar y por qué

- **Si los runners `truckbi-wsl-*` están en línea y qué política de aprobación de forks tiene el repo.** `actions/runners` y la aprobación de forks devolvieron 403 desde el proxy; por eso ADV-0013-CI-07 queda PLAUSIBLE.
- **Que los SHA de `upload-artifact@cf430e0…` (v7.0.2) y `download-artifact@9000827…` (v8.0.2) correspondan a esas etiquetas.** No hay acceso a esos repos desde esta sesión.
- **Qué devuelve `cancelled()` en los jobs que dependen de uno cortado por timeout.** Comprobé que un timeout deja el job en "cancelled". No pude comprobar si eso vuelve `cancelled()` verdadero aguas abajo; si así fuera, el job `mutation` quedaría *skipped*. Hoy `main` no tiene protección de rama ni rulesets (la API devuelve 404 y `[]`), así que ningún check es obligatorio de todos modos.
- **El resultado de `load-p3` en GitHub.** El run 49548214886 (e8d50d2) seguía en curso, y `load-p3` espera a que terminen todos los trozos.
- **La proyección de tiempos a 2 vCPU.** Es una extrapolación lineal, no una medida (ADV-0013-CI-05).
