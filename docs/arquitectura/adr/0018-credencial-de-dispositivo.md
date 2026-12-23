# ADR-0018: Credencial de dispositivo y firma de peticiones a la nube

- Estado: Aceptado. ian aprobó S4-02 y S4-03 de [SPRINT-04-PLAN](../../sprints/SPRINT-04-PLAN.md) el 2026-11-18.
- Fecha: 2026-11-18
- Decisores: ian
- Revisión adversarial: [PR-0013](../../revisiones/PR-0013.md) (PR A del Sprint 4)

## Contexto

PROTOCOLO_EVENTOS §4 deja para el Sprint 4 la credencial de cada dispositivo: "mTLS o token firmado por dispositivo". ADR-0004 fija dos reglas:

- el tenant sale de la credencial, nunca del payload;
- el `device_id` de la ruta debe ser el de la credencial.

Hay tres fuerzas en juego:

- el mock tiene que poder probar suplantación, replay y cruce de tenants sin infraestructura (sin balanceador ni CA);
- un secreto compartido en la nube es un blanco: quien lo lea puede hablar como cualquier camión;
- un camión está días sin red, así que la credencial no puede depender de tokens de vida corta que haya que renovar en línea.

## Decisión

Cada dispositivo tiene una llave **Ed25519** y firma cada petición. La nube guarda solo la llave pública.

- **Registro en la nube:** por cada `device_id` guarda la llave pública, el `tenant_id`, el `vehicle_id` y la lista de `device_id` que esa credencial puede subir. La lista incluye el propio edge y las fuentes aprovisionadas en el vehículo.
- **Qué se firma.** La cadena

  ```text
  GUARDIAN-REQ-V1
  <MÉTODO en mayúsculas>
  <ruta sin query, tal como viaja>
  <timestamp UTC, AAAA-MM-DDTHH:MM:SSZ>
  <nonce>
  <SHA-256 del cuerpo, hex en minúsculas; el del cuerpo vacío si no hay>
  ```

  separada por `\n`, sin `\n` final y codificada en UTF-8.
- **Cabeceras:**
  - `X-Guardian-Device`;
  - `X-Guardian-Timestamp`;
  - `X-Guardian-Nonce`: 16 a 64 caracteres `[A-Za-z0-9_-]`;
  - `X-Guardian-Signature`: la firma en base64url, sin relleno.
- **Verificación en la nube**, en este orden y sin mirar el cuerpo antes de autenticar:
  1. el dispositivo existe;
  2. el timestamp está a ≤ 300 s del reloj de la nube;
  3. la firma vale;
  4. el nonce no se usó dentro de la ventana (se guarda por dispositivo hasta que vence);
  5. el `device_id` de la ruta es el de la credencial. En `GET /v1/vehicles/{vehicle_id}/guardian/status`, que no lleva dispositivo, el `vehicle_id` de la ruta es el de la credencial.

  Del 1 al 4, el error es 401 y no dice cuál falló. El 5 da 403.
- **Autorización del contenido:** cada evento del lote debe tener el `tenant_id` y el `vehicle_id` de la credencial, y un `device_id` de su lista. Si uno no cumple, se rechaza el lote entero con 403, sin decir cuál ni de quién es el dato. Es un error de aprovisionamiento o un ataque, no un evento inválido.
- **El canal cifrado lo da TLS (siempre).** La firma autentica al dispositivo y protege contra replay; no reemplaza a TLS.
- **Llaves:** en Fase 1 son sintéticas y se generan en cada test o, en Docker Compose, una vez por volumen (`deploy/provision.py`). Nunca se guarda una llave privada en el repo. En Fase 2 la llave vive en el elemento seguro del dispositivo (H4) y no se puede exportar.

## Alternativas consideradas

- **mTLS.** Es lo estándar con balanceador, pero en el mock exige una CA y certificados por test. Además, la identidad queda en la capa TLS, donde FastAPI no la ve sin configurar el servidor. Sirve como capa extra en el despliegue real; no reemplaza la autorización por evento.
- **HMAC con secreto compartido por dispositivo.** Es más simple, pero la nube guarda los secretos: una fuga de la base permite suplantar a todos los camiones.
- **Token de portador (JWT) emitido por la nube.** Tiene vida corta y necesita renovación en línea, que no encaja con días offline. Uno de vida larga es un secreto que se reusa sin protección contra replay.

## Consecuencias

- **Se gana:**
  - suplantación, replay y cruce de tenants se pueden probar en L1 y L2 sin infraestructura;
  - la nube no guarda secretos de los dispositivos.
- **Se pierde:** cada petición cuesta una firma y una verificación Ed25519, del orden de decenas de microsegundos. Se mide en P4.
- **Dependencia nueva:** `cryptography` (Apache-2.0 o BSD), dentro de G17.
- **El reloj del edge:** un edge con el reloj muy desfasado (más de 300 s) no puede subir. Se reporta en la salud (`sync_unauthorized`) y es parte del trabajo de deriva del Sprint 8. Mientras tanto, el edge sigue decidiendo solo (INV-06).
- **Revocación:** por ahora se borra el dispositivo del registro de la nube; la rotación de llaves queda para Fase 2.

## Cómo se verifica

- Specs del mock-cloud por HTTP:
  - firma válida e inválida;
  - timestamp fuera de la ventana;
  - nonce repetido;
  - dispositivo desconocido;
  - ruta de otro dispositivo;
  - lote con datos de otro tenant, vehículo o dispositivo.
- Suite de cruce de tenants (`tests/security/`).
- Test de que la respuesta 401 o 403 es igual sin importar qué falló.
