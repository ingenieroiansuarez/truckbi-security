# Verificador de las correcciones V2-0016-NN y CI-0016-04 del PR #16

- Código verificado: `4627d53` (corrección: `git diff c8221b0..4627d53`), en la rama `verif/0016-d`, worktree `/tmp/ver-b`.
- Tests propios: commit local `5bbf08aa4578974842853d961acdf2bd3c3f1743`, `tests/adversarial/test_verif3_0016.py` (1 `xfail` estricto y 2 que pasan). Sin push.
- Código de producción sin cambios: todas las mutaciones y prototipos se revirtieron.

**Resultado: 4 VERIFICADO, 0 NO VERIFICADO.** Pero la corrección de V2-0016-01 y -02 introduce un defecto nuevo de severidad Media: después del corte, el edge puede aceptar como respuesta de la nube bytes que llegaron **sin cifrar** por una conexión TLS (V3-0016-01). Hay además un hallazgo Info de documentación.

## Test del verificador anterior contra su original

`git diff verif/0016-c HEAD -- tests/adversarial/test_verif2_0016.py` solo muestra borradas las tres marcas `xfail`. Ninguna aserción, plazo ni script cambió.

## Tabla por hallazgo

| Id | Resultado | Evidencia |
|---|---|---|
| V2-0016-01 | VERIFICADO | El test original pasa. Si se quita la revisión del plazo al conectar, fallan ese test y uno unitario. Con TLS, un saludo que tarda 1,6 s con plazo de 1 s se corta a los 1,60 s |
| V2-0016-02 | VERIFICADO en lo reportado | El test original pasa. Si se quita el `shutdown`, fallan 6 tests, entre ellos este y los 3 de V-0016-52. También corta con TLS y en una conexión reutilizada (tabla de abajo). El `shutdown` elegido introduce V3-0016-01 |
| V2-0016-03 | VERIFICADO | El test original pasa. `tests/unit` y `tests/spec` recogen 4940 casos con 0 errores. La primera orden de G08, con su tope de 2 GB, termina con el texto que el CI espera |
| CI-0016-04 | VERIFICADO | Tres recogidas en un mismo proceso: con el envoltorio cambian 0 nombres, sin él cambian 19. mutmut corrió mutantes de `scenarios.py` cuyos tests tienen nombres escapados, sin ningún "not found" |

### Corte sobre TLS y con conexión reutilizada

Certificado autofirmado generado en el momento, que el cliente valida; con otro certificado, el cliente rechaza la conexión. Plazo de 1 s y límite por operación de 3 s. En todos los casos el intento siguiente abrió otra conexión y dio 200.

| La nube... | TLS nueva | TLS reutilizada | HTTP nueva | HTTP reutilizada |
|---|---|---|---|---|
| calla | 1,00 s | 1,00 s | 1,00 s | 1,00 s |
| gotea cabeceras | 1,00 s | 1,00 s | 1,00 s | 1,00 s |
| gotea el cuerpo, con longitud o por chunks | 1,00 s | 1,00 s | 1,00 s | 1,00 s |
| manda parte del cuerpo y calla | 1,00 s | 1,00 s | 1,00 s | 1,00 s |
| no contesta el saludo TLS | 3,00 s | no aplica | no aplica | no aplica |

El último caso queda libre al vencer el límite por operación, como dice §7.3. Los dos casos en silencio con TLS quedan como tests en mi archivo.

### Detalle de V2-0016-03 y CI-0016-04

- Corrí 50 mutantes elegidos con `tools/mutation.py run` y el tope del CI: los 20 de `_Wire` y 30 de `scenarios.py` (`_cloud_faults` y `_freeze`). Resultado: 49 detectados y 1 vivo.
- El vivo cambia el valor inicial `None` de `_Wire._line` por otro valor sin `shutdown`. Es equivalente: el `AttributeError` se ignora igual.
- `test_without_the_wrapper_it_does_not` falla si pytest arregla el problema, así que el envoltorio no se queda de más sin que nadie lo note.

## Hallazgos nuevos

### V3-0016-01: tras el corte, el edge acepta una respuesta que llegó sin cifrar por una conexión TLS

- Severidad: Media
- Enfoque: E
- Veredicto: CONFIRMADO
- Ubicación: `packages/adapters/src/guardian_adapters/cloud.py`, `_Wire._cut` y `_Wire.deadline`
- Reproducción: `test_v3_0016_01_nothing_unauthenticated_is_accepted_after_the_cut` (`xfail` estricto). Un intermediario **sin la llave de la nube** hace esto:
  1. Demora la conexión y deja pasar el saludo TLS con la nube real, así que el certificado es válido.
  2. Deja de leer mientras el edge sube un lote de 1 MB y escribe en el socket un `401` en texto plano.
  3. Al vencer el plazo, `send_batch` devuelve `BatchResponse(401)` en vez de `TransportError`.

  Se repitió en 3 de 3 corridas. Con el código anterior (`c8221b0`), el mismo ataque da `TransportError` en 3 de 3: **es una regresión de esta corrección**.
- Causa, en tres pasos:
  1. `SSLSocket.shutdown` de Python borra el estado TLS (`_sslobj = None`) antes de cerrar. Desde ahí, `recv` lee el socket crudo, y Linux todavía entrega lo que ya estaba en la cola.
  2. httpcore ignora el error de escritura y sigue con la lectura de la respuesta.
  3. `deadline` solo mira si venció el plazo cuando hubo una excepción. Aquí no la hay.
- Impacto: quien esté en la red puede fingir una respuesta de la nube.
  - Un `401` o `403` falso detiene la subida 900 s por vez y enciende `sync_unauthorized`, que apunta a una llave revocada o a un reloj desfasado.
  - **No encontré pérdida de eventos:** para marcar uno como `synced` hace falta su `event_id`, que viaja cifrado, y `_apply` ignora los que no están en el lote.
  - No cambia ninguna decisión de seguridad.
  - Limitante: ese atacante ya podía cortar la comunicación. Lo nuevo es que falsifica contenido.
- Variantes PLAUSIBLES, no reproducidas:
  - Si el corte cae entre el saludo TLS y la primera lectura, la misma vía serviría para un `config` falso. La ventana es de menos de un milisegundo.
  - Si otro hilo escribe justo entre el borrado del estado TLS y el cierre, saldría un trozo del lote sin cifrar. La ventana es aún menor.
- Mismo origen, sin atacante: un `200` sin longitud, con el JSON completo y espacios a goteo, vuelve como éxito al vencer el plazo, porque el corte parece el fin normal del cuerpo. No hace daño.
- Corrección propuesta: las dos cosas.
  1. En `deadline`, después del `yield`, lanzar `TransportError` si el plazo venció. Probado: pasan mi test, los de V-0016-52, los de V2-0016 y los unitarios de `cloud`.
  2. Cerrar sin borrar el estado TLS, llamando al `shutdown` de la clase base: `super(type(line), line).shutdown(2)`. Probado por separado: mi ataque da `TransportError` y el corte sigue funcionando con TLS y sin TLS. Elimina la causa y las dos variantes. No probé si pasa los tests de INV-01, y los dobles de los tests unitarios tendrían que adaptarse.
- Estado: Abierto

### V3-0016-02: el tope que describe §7.3 no vale si el nombre tiene varias direcciones

- Severidad: Info
- Enfoque: H
- Veredicto: CONFIRMADO
- Ubicación: `docs/sprints/SPRINT-04-PLAN.md` §7.3 ("la corta en cuanto termina de abrirse o vence su propio límite de 30 s")
- Reproducción: un nombre que resuelve a 3 direcciones que no contestan, con plazo de 2 s y límite por operación de 1 s. El cliente quedó libre a los 3,04 s: el límite se aplica a cada dirección. En producción, 3 direcciones así son 90 s, no 60. La resolución del nombre tampoco tiene límite propio; esto último lo leí en el código, no lo medí.
- Impacto: ninguno en los datos. El retraso depende del DNS del despliegue, no de lo que responda la nube.
- Corrección propuesta: escribir "30 s por cada dirección, más la resolución del nombre".
- Estado: Abierto

## Lo que intenté y no encontró problema

- **Cortes al azar sobre TLS:** plazos de entre 0 y 0,12 s durante 20 s dieron 13 608 respuestas correctas y 47 `TransportError` por plazo. Ninguna otra excepción, y el transporte siguió sirviendo.
- **Reutilización:** 36 peticiones por la misma conexión, durante 5 veces el plazo. Ninguna se cortó por el temporizador de otra, y no quedaron temporizadores vivos.
- **Aviso de TLS en la lista de pasos:** si se quita `start_tls`, falla el test unitario nuevo.
- **Tests unitarios cambiados:** el autor quitó `test_without_an_abort_the_deadline_closes_the_client` junto con el parámetro `abort` que probaba. Los nuevos cubren el mecanismo que lo reemplaza.
- **Regresión:** pasan `tests/invariants` (137), los unitarios de `cloud` y los adversariales de los verificadores B y V2.
- **Estáticos:** `ruff`, `ruff format`, `mypy` e `import-linter` limpios. gitleaks, con la imagen del CI, 0 hallazgos en mi archivo.

## Observaciones sin id

- `_BOTH_WAYS = 2` evita importar `socket`, que no está en la lista positiva de INV-01, pero el adaptador ahora tiene en la mano el socket real. Solo lo cierra, y los tests de INV-01 pasan. Conviene que ian lo sepa.
- El job "G08 trozos a mutar" tiene un tope de 15 minutos. Aquí su paso principal tardó unos 12, con la máquina compartida. En GitHub no lo medí.

## Lo que no pude revisar

- **El CI en GitHub:** no lo consulté.
- **Mutación completa:** no tengo el puntaje de `cloud.py` ni de `scenarios.py`, solo los 50 mutantes elegidos.
- **Una corrida conjunta más amplia** (unitarios del adaptador, del edge y de herramientas, más invariantes) llegó a mi límite de 2 minutos sin fallos hasta ahí. Repetí completos solo los invariantes.
- **Integración, E2E, `tests/system`, carga, bandit, semgrep y DAST:** no los corrí en `4627d53`.
- **Los plazos reales de 30 y 60 s:** todas las pruebas usan plazos reducidos. En la del ataque mantuve la proporción de 1 a 2.
