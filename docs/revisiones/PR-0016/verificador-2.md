# Verificador B del PR #16: ADV-0016-50 a -64 y CI-0016-01 a -03

- Código verificado: `969d5cd`, contra `beaf7ae`. Rama `verif/0016-b`, worktree `/tmp/ver-b`.
- Tests propios: commit local `519611d`, `tests/adversarial/test_verif_0016_b.py` (3 `xfail` estrictos y 3 que pasan). Sin push. No quedó código de producción cambiado: las mutaciones se revirtieron.

**Resultado:** 16 VERIFICADO, 1 VERIFICADO solo en la parte corregida (-51) y **1 NO VERIFICADO (CI-0016-02)**. Con el comando exacto del CI, gitleaks sigue en rojo en `969d5cd`: la propia corrección agregó tres hallazgos nuevos. Hay cuatro hallazgos nuevos: 2 Medias y 2 Bajas.

## Tests adversariales contra sus originales

`git diff adv/0016-ceg 969d5cd` y `git diff adv/0016-abdf 969d5cd` sobre los tres archivos solo muestran marcas `xfail` borradas y un `import pytest` que quedó sin uso. Ninguna aserción cambió. El diff no toca `tests/spec`. Los tests del autor que cambiaron (`test_compose.py`, `test_compose_isolation.py`, `scan_images.bats`, `test_server.py`) exigen más que antes.

## Tabla por hallazgo

| Id | Resultado | Evidencia |
|---|---|---|
| ADV-0016-50 | VERIFICADO | El test estático y el de red real pasan. `pytest tests/system`: 8 pasan en 47 s, con S13, S18 y todos los endpoints |
| ADV-0016-51 | VERIFICADO en lo corregido | La sonda desde `cloud` no resuelve `pypi.org` ni llega a `1.1.1.1:443`. `test_compose_isolation.py` fija las dos redes enteras y el DNS. **Sigue abierto** que `cloud` puede abrir conexiones al equipo: está escrito en `compose.yaml` y en §7.7, y aceptarlo le toca a ian |
| ADV-0016-52 | VERIFICADO | El test original pasa. Corrí el DAST completo con ZAP: `{200: 1823, 403: 345, 404: 165}`, 0 altos, código 0. El baseline también pasa por el proxy. Quedó un hueco de tests: V-0016-53 |
| ADV-0016-53 | VERIFICADO | Ver el detalle abajo. Falta ver la base real de grype, que solo se baja en el CI |
| ADV-0016-54 | VERIFICADO | El test original pasa. Además puse la base de la nube en `tmpfs` y corrí S18 con contenedores: el E2E falla con `nuevos=5` |
| ADV-0016-55 | VERIFICADO | El test original pasa; `_parse_acks` captura `RecursionError` |
| ADV-0016-56 | VERIFICADO | El test original pasa: la respuesta comprimida se rechaza, el tope es 1 MiB y un cuerpo a goteo se corta en el plazo. El plazo no cubre las cabeceras: V-0016-52 |
| ADV-0016-57 | VERIFICADO | El test original pasa contra una nube real. Las esperas reales suman como mucho 120 s por recorrido. El informe sigue mostrando un solo recorrido, ahora documentado en §7.5 |
| ADV-0016-58 | VERIFICADO | El test original pasa. El E2E nuevo usa `ConfigClient` contra una nube en otro proceso que pasa de 1.0 a 1.2: retiene un evento y luego lo suelta. §7.8 dice que ningún programa lo usa. Queda una frase de T37, abajo |
| ADV-0016-59 | VERIFICADO | Los 5 casos originales pasan. Calculé los 8 puntos de orden pequeño desde la curva: 14 codificaciones con signo y formas no canónicas, 0 aceptadas; una llave normal sí entra |
| ADV-0016-60 | VERIFICADO | El test original pasa. Por lectura, la copia no pisa filas existentes y el siguiente latido pone la hora |
| ADV-0016-61 | VERIFICADO | Revisé los 7 puntos: R26, T23 y T36, ADR-0018, docstring de `dast.py`, ESCENARIOS, README y `long-runs.yml` dicen lo que hace el código |
| ADV-0016-62 | VERIFICADO | El test original pasa. El schema rechaza `1.0` con `cloud` y admite 1.1 y 1.2. S13 y S18 declaran 1.1 |
| ADV-0016-63 | VERIFICADO | El comentario de `compare` ya dice qué mide. `dast.py` exige un evento aceptado, y la corrida real lo cumplió. Esa exigencia no tenía test: V-0016-53 |
| ADV-0016-64 | VERIFICADO | Con `GUARDIAN_IMAGE_TAG=ci-9-1`, `docker compose config --images` da las tres imágenes con esa etiqueta; sin la variable, `:local`. El escaneo del CI usa la misma. Efecto secundario: V-0016-54 |
| CI-0016-01 | VERIFICADO | Con uid 1000 y la imagen fijada: la forma vieja da código 1 y 0 bytes; la nueva, código 0 y un SBOM con Python 3.12.16 |
| CI-0016-02 | **NO VERIFICADO** | La huella de `beaf7ae` funciona, pero el comando del CI termina con código 1 y 3 hallazgos en `969d5cd`: V-0016-51 |
| CI-0016-03 | VERIFICADO | bandit con el lockfile del CI y severidad media: código 0. Sobre el archivo viejo da B310. `cloud_load.py --seconds 10` corre con k6: 2350 de 2350 eventos, 0 errores |

### Detalle de ADV-0016-53

- syft saca `python 3.12.16` de `guardian-edge:local`, con el CPE `python:python`. Sin ese componente, o sin su versión, el script falla (`scan_images.bats`: 9 de 9).
- Ningún test prueba que grype encuentre algo por ese CPE. Armé una base **sintética** con la biblioteca de grype 0.124.0 y corrí la imagen fijada sobre el SBOM real, con las opciones del script:

| Rango vulnerable de la base sintética | Resultado |
|---|---|
| `< 3.12.17` | `python 3.12.16 binary CVE-0000-0001 High`, código 2 |
| `< 3.12.16` | Sin hallazgos, código 0 |

## Hallazgos nuevos

### V-0016-51: gitleaks sigue en rojo, ahora por la propia corrección

- Severidad: Media (G14 en rojo impide fusionar; no hay ningún secreto real)
- Enfoque: E, H
- Veredicto: CONFIRMADO
- Ubicación: `tools/ci/dast.py:125` y `:275`; `docs/revisiones/PR-0016.md:61`
- Reproducción: en un clon con el historial completo, el comando de `docs-ci.yml` (job G14):

  ```
  docker run --rm -v "$PWD:/repo" zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0… git /repo \
    --config /repo/.gitleaks.toml --gitleaks-ignore-path /repo/.gitleaksignore --redact --verbose --exit-code 1
  223 commits scanned. leaks found: 3   (código 1)
  969d5cd…:docs/revisiones/PR-0016.md:generic-api-key:61
  969d5cd…:tools/ci/dast.py:generic-api-key:125
  969d5cd…:tools/ci/dast.py:generic-api-key:275
  ```

- Impacto: es el mismo falso positivo de CI-0016-02. El parámetro `key` anotado con su tipo aparece ahora en dos firmas de `dast.py`, y el registro del PR cita la línea vieja tal cual. Ignorar huellas no basta: el squash crea un commit nuevo con huellas nuevas y `main` quedaría en rojo.
- Corrección propuesta: renombrar el parámetro en `dast.py`, describir la línea en `PR-0016.md` sin citarla, y agregar a `.gitleaksignore` las tres huellas de `969d5cd`, porque el historial de la rama no se reescribe. Eso amplía las excepciones que ian tiene que aprobar.
- Estado: Abierto

### V-0016-52: el plazo total de 60 s no cubre las cabeceras de la respuesta

- Severidad: Media
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `packages/adapters/src/guardian_adapters/cloud.py`, `OutboundPort.request` y `_read_limited`
- Reproducción: `test_v_52_a_dripped_head_respects_the_deadline`, 3 casos `xfail`. Aparte, a mano, con el plazo en 1 s y una nube que gotea 8 s:

  | Qué gotea | Cuánto retiene al cliente |
  |---|---|
  | Cuerpo | 1,0 s |
  | Cabeceras | 8,0 s |
  | Respuestas 102 seguidas | 8,0 s |
  | Extensión de un chunk | 8,0 s |

  En los tres últimos casos el cliente solo quedó libre cuando la nube cerró.
- Impacto: el reloj empieza después de las cabeceras y solo se mira cuando llega un trozo de cuerpo. Una nube comprometida, o un intermediario sin TLS (R26), puede retener al cliente mucho más de 60 s. §7.3 dice "Toda respuesta de la nube tiene un tope de 1 MiB y 60 s", y eso es falso. No pierde eventos ni cambia una decisión de seguridad, y hoy solo lo usa el runner. Importa cuando exista el bucle de producción.
- Corrección propuesta: medir el plazo desde antes de enviar y cortarlo desde fuera de la lectura, por ejemplo cerrando la conexión con un temporizador. Si no, corregir §7.3 y dejar el límite como requisito del bucle de producción.
- Estado: Abierto

### V-0016-53: ningún test ejercía dos comprobaciones nuevas del DAST

- Severidad: Baja
- Enfoque: B
- Veredicto: CONFIRMADO
- Ubicación: `tools/ci/dast.py`, `main`: `if not alive` y `if not signer.accepted`
- Reproducción: cambié las dos condiciones por `if False` y los tests de `test_cloud_tools.py` y los de C, E, G y H que tocan el DAST o la nube siguieron en verde (24 pasan).
- Impacto: son parte de la corrección de -52 y -63. Alguien las puede quitar sin que nada falle.
- Corrección propuesta: adoptar `test_v_53_dast_fails_if_the_cloud_is_gone_or_took_no_event`, que pasa hoy. Comprobé que falla si se quita la condición de `accepted`; no repetí la prueba con la de `alive`.
- Estado: Abierto

### V-0016-54: las etiquetas por corrida se acumulan en el runner propio

- Severidad: Baja
- Enfoque: F
- Veredicto: PLAUSIBLE (por lectura: no tengo el runner)
- Ubicación: `.github/workflows/ci.yml`, job `system`
- Reproducción: el job etiqueta tres imágenes con `run_id` y `run_attempt`, y ningún paso las borra. Una búsqueda de `prune`, `rmi` e `image rm` en `.github`, `deploy`, `tools` y `docs` no encuentra ninguna limpieza.
- Impacto: cada corrida deja tres imágenes etiquetadas de unos 135 MB (comparten capas), y `docker image prune` sin `-a` no las quita. El disco del runner se llena poco a poco. En runners alojados no ocurre.
- Corrección propuesta: un paso final con `if: always()` que borre las tres etiquetas de la corrida.
- Estado: Abierto

## Observaciones menores, sin id

- **T37** sigue diciendo que "el E2E registra lo que httpx manda en todos los escenarios". Las dos lecturas nuevas no pasan por ese E2E. ADV-0016-58 lo señalaba y no se tocó.
- **G21** solo nombra trivy en `QUALITY_GATES.md`, en la fila de la matriz y en T21; ahora también decide grype.
- **Registro de la nube:** acepta 32 bytes que no son un punto de la curva. Creo que no abre nada, porque ese dispositivo nunca podría autenticarse, pero no probé una petición con esa llave.
- **`long-runs.yml`:** P4 corre 5 veces `p4_seconds` dentro del mismo job de 60 min. Un valor alto, por ejemplo 600, casi agota ese tiempo solo con P4.

## Lo que intenté y no encontró problema

- **Regresión de specs, invariantes y abuso:** `tests/invariants`, `tests/spec`, `tests/security` y el E2E de la CLI, filtrados por nube, sincronización, configuración, transporte, estado e INV-01: 823 pasan en 107 s.
- **Regresión unitaria y E2E:** 122 tests de nube, enlace, schema, aislamiento y configuración, más 73 del cliente, las herramientas y los adversariales de C, E, G y H. Todos pasan.
- **Proxy del DAST (por lectura):** separa la petición que no logra armar de la que la nube no responde; solo la segunda cuenta como falla.
- **Mi archivo de tests:** `ruff`, `mypy` y gitleaks limpios.

## Lo que no pude revisar

- **Base real de grype:** el host está bloqueado aquí. No sé si las imágenes tienen hoy hallazgos altos; lo dirá el CI. Tampoco corrí `scan_images.sh` entero ni trivy con su base.
- **CI en GitHub y runner propio:** solo lectura de los workflows.
- **P4 completo** (5 corridas de 60 s) y su regla de regresión: solo una corrida de 10 s.
- **semgrep, mutación, cobertura y suites completas:** no las corrí; quedan para el CI.
- **`gateway_mode_ipv4: isolated`** solo lo probé con Docker 29.10.1 en Linux, no en Docker Desktop ni WSL2.
- **CI-0016-04** no estaba en mi encargo.
