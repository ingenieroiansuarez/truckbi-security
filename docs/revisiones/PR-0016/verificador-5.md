# Verificador de las correcciones V3-0016-NN del PR #16

- Código verificado: `84466b8` (corrección: `git diff 4627d53..84466b8`), en la rama `verif/0016-e`, worktree `/tmp/ver-b`.
- Tests propios: commit local `c071489eb2b2c6663aa954001c0073626a6dd2f0`, `tests/adversarial/test_verif4_0016.py` (4 casos que pasan, ningún `xfail`). Sin push.
- Código de producción sin cambios: todas las mutaciones se revirtieron.

**Resultado: 5 VERIFICADO, 0 NO VERIFICADO. Ningún hallazgo nuevo.**

## Test del verificador anterior contra su original

`git diff verif/0016-d HEAD -- tests/adversarial/test_verif3_0016.py` solo muestra borrada la marca `xfail`. Ninguna aserción, plazo ni script cambió. En `test_verif2_0016.py` y `test_verif_0016_b.py`, contra `verif/0016-c` y `verif/0016-b`, también hay solo líneas borradas (15 y 1). Ese borrado ya lo habían revisado los verificadores anteriores.

## Tabla por hallazgo

| Id | Resultado | Evidencia |
|---|---|---|
| V3-0016-01 | VERIFICADO | El test original pasa en 4 de 4 corridas y falla con el código anterior. Las dos variantes PLAUSIBLES también quedan cerradas (detalle abajo) |
| V3-0016-02 | VERIFICADO | §7.3 dice ahora "30 s por cada dirección del nombre, más lo que tarde en resolverlo". Coincide con lo medido (tabla abajo) |
| V2-0016-01 | VERIFICADO, sigue cerrado | El test original pasa. Si se quita la revisión del plazo al conectar, fallan ese test y uno unitario |
| V2-0016-02 | VERIFICADO, sigue cerrado | El test original pasa, y los dos casos sobre TLS también. Si se quita el `shutdown`, fallan 8 tests, entre ellos estos y los 3 de V-0016-52 |
| V-0016-52 | VERIFICADO, sigue cerrado | Pasan los 3 casos originales: cabeceras, respuestas 1xx y extensión de chunk |

### V3-0016-01: cada mitad de la corrección por separado

La corrección tiene dos partes: revisar el plazo después de leer, y cerrar con el `shutdown` de la clase base. Quité una, la otra y las dos:

| Código | Test original de V3-0016-01 | Tests unitarios | Mis 4 tests |
|---|---|---|---|
| Corregido | pasa | pasan | pasan |
| Sin las dos partes (el comportamiento de `4627d53`) | falla | fallan 3 | fallan 4 |
| Sin la revisión posterior | pasa | falla 1 | falla 1 |
| Con el `shutdown` de `SSLSocket` | pasa | fallan 2 | pasan |

El test original no distingue las mitades, porque cualquiera de las dos frena el ataque. Los unitarios sí: ninguna se puede quitar sin que algo falle.

El autor cambió el doble `_Socket` de los tests unitarios. No lo debilitó: sigue exigiendo el cierre en el último socket, y ahora además falla si se llama al `shutdown` de `SSLSocket`.

### V3-0016-01: las variantes que quedaron PLAUSIBLES

- **Un `config` falso si el corte cae entre el saludo TLS y la primera lectura.** Puse el corte en tres puntos exactos, con un 200 sin cifrar ya en la cola del socket.
  - Sin la corrección, `fetch_config` **acepta el `config` falso** en los 3. La variante era real, no solo plausible.
  - Con la corrección, los 3 dan `TransportError` y el estado TLS sigue en su sitio después del corte.
  - Queda como test.
- **Un trozo del lote sin cifrar si otro hilo escribe durante el corte.** Hice 258 subidas de unos 3 MB, cortadas al azar entre 0,05 y 0,13 s; 244 ya habían empezado a mandar el lote. El intermediario capturó 772 MB: todo son registros TLS bien formados, y nunca aparece el marcador del lote ni `POST`. Es evidencia por muestreo; lo que cierra la vía es que el estado TLS ya no se borra.
- **Un 200 sin longitud que el corte "termina".** Ahora da `TransportError` a los 0,6 s, con TLS y sin TLS. Queda como test para TLS.

### V3-0016-02: medido

Plazo de 2 s y límite por operación de 1 s, con un nombre que da 3 direcciones que no contestan:

| Resolución del nombre | El cliente queda libre a los |
|---|---|
| Inmediata | 3,01 s |
| 1,5 s | 4,51 s |

Un saludo TLS a goteo también tiene tope: con plazo de 1 s y límite de 2 s, quedó libre a los 2,00 s.

## Hallazgos nuevos

Ninguno.

## Lo que intenté y no encontró problema

- **Respuestas cruzadas entre peticiones:** cada petición esperaba su propio número en la respuesta, con plazos al azar durante 15 s y la conexión reutilizada.

  | | Correctas | Cortadas por plazo |
  |---|---|---|
  | TLS | 2787 | 126 |
  | HTTP | 3428 | 911 |

  Ninguna respuesta de otra petición y ninguna otra excepción. Al final, el transporte seguía sirviendo.
- **Un corte tardío, cuando la petición ya terminó:** la siguiente abre otra conexión y da 200.
- **Descartar una respuesta completa que llega justo al vencer el plazo:** el lote queda sin confirmar y se reenvía, y la nube lo trata como duplicado (INV-05). No se pierde nada. Lo leí en el código, no lo medí.
- **INV-01:** `tests/invariants` y los unitarios del adaptador pasan (553 en total), e `import-linter` da 6 contratos cumplidos. El `shutdown` de la clase base solo cierra el socket.
- **Regresión:** 264 tests pasan entre los adversariales de los verificadores, los unitarios del enlace y del cliente de configuración, y los de especificación del transporte y del cliente.
- **Cobertura:** las líneas que cambia el diff quedan cubiertas solo con los unitarios del adaptador.
- **Estáticos:** `ruff`, `ruff format` y `mypy`, con la configuración del repo, limpios.
- **Registro:** `PR-0016/verificador-4.md` es idéntico al informe entregado (misma suma MD5), y los conteos de `PR-0016.md` cuadran.

## Lo que no pude revisar

- **El CI en GitHub y la mutación con mutmut:** no los consulté ni los corrí. Solo hice las mutaciones a mano de arriba.
- **gitleaks, bandit y semgrep:** no los corrí sobre este cambio ni sobre mi archivo. Mi archivo no lleva llaves ni credenciales escritas.
- **Suites completas, integración, E2E, `tests/system`, carga y DAST:** no los corrí en `84466b8`.
- **Los plazos reales de 30 y 60 s:** todas las pruebas usan plazos reducidos.
- **Otras plataformas:** todo se midió en Linux x86-64 con Python 3.12.3 y OpenSSL 3.5.10.
