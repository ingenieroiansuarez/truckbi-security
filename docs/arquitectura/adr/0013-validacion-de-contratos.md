# ADR-0013: Validación de contratos en Python: el schema manda

- Estado: Aceptado, aprobado por ian el 2026-11-13 (decisión 1 del PR #2; ver [SPRINT-01.md](../../sprints/SPRINT-01.md#decisiones-de-ian))
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0002](../../revisiones/PR-0002.md)

## Contexto

El roadmap del Sprint 1 pide "modelos Pydantic v2 generados o validados contra el schema". El schema v1 usa `if`/`then` por `event_type`, `oneOf` y reglas cruzadas que los generadores de modelos (por ejemplo datamodel-code-generator) no traducen con fidelidad. Además, en JSON Schema 2020-12 `format` es solo anotación, y `jsonschema` lo ignora en silencio si falta la librería que lo implementa.

## Decisión

Los schemas JSON de `packages/contracts/schemas/` son la **única** fuente de verdad. En Python:

1. `jsonschema` (Draft 2020-12, `referencing` para los `$ref` entre schemas) valida primero, con `FormatChecker` y `rfc3339-validator`. Al construirse, el validador hace una autoprueba y falla si `format` no rechaza el 30 de febrero o un UUID imposible.
2. El patrón (`pattern`) se evalúa con la semántica de ECMA-262 para el `$` final (no coincide antes de un `\n` final, a diferencia del `re` de Python).
3. Una frontera JSON propia rechaza lo que el schema no puede expresar: claves duplicadas, `NaN`/`Infinity`, UTF-8 inválido, sustitutos sueltos, anidamiento mayor que 32, eventos de más de 16 KiB y enteros fuera de ±(2^53 − 1) en eventos (interoperabilidad con el simulador TypeScript), también escritos con decimales. Los enteros escritos con decimales (`3.0`) se normalizan a `int` en los eventos y `integer` exige un entero JSON (en escenarios, `"seed": 1.0` es inválido).
4. Pydantic v2 modela **solo el sobre** (`GuardianEvent`, inmutable, con el payload congelado en profundidad) y se construye sobre un valor que ya pasó el schema. Un test compara los campos y requeridos del modelo con el schema.
5. Los mensajes de error nunca copian el valor rechazado (INV-07): solo ruta y regla, y la ruta solo muestra claves que son nombres de campo de los schemas.

Librerías nuevas (todas con licencia permitida por G17): `jsonschema`, `referencing`, `rfc3339-validator`, `pydantic`; build con `hatchling`; workspace `uv`.

## Alternativas consideradas

- **Generar modelos Pydantic del schema:** el resultado no expresa las reglas condicionales; habría dos fuentes de verdad que divergen en silencio.
- **Solo Pydantic, sin `jsonschema`:** obliga a reescribir a mano cada regla del schema; el CI de contratos (check-jsonschema) y Python podrían discrepar.
- **fastjsonschema:** más rápido, pero su soporte de 2020-12 y de `format` es incompleto.

## Consecuencias

- Validar con `jsonschema` es lento comparado con un validador compilado (línea base: unos 1 400 eventos/s en el contenedor de CI; P1 exige 50 eventos/s). Se vigila con G19 y se reevalúa en el Sprint 2 con P1.
- El sobre es tipado; el payload es un mapeo JSON inmutable. Si el dominio necesita payloads tipados por evento (Sprint 3), se agregan modelos de solo lectura validados también contra el schema.
- La regla de enteros ±(2^53 − 1) es más estricta que el schema en campos sin máximo (`uptime_s`, `outbox_backlog`, `config_version`). Está documentada en PROTOCOLO_EVENTOS §1. En escenarios el tope es 2^1023 para que la semilla no tenga un límite práctico.
- La forma canónica es la de `json.dumps` (ordenada, compacta, sin ASCII forzado). No es RFC 8785 (JCS): un cálculo en TypeScript podría dar otro hash (`1e-07` frente a `1e-7`). Mientras solo Python calcule hashes no hay divergencia; la decisión queda en INCOGNITAS U-17 (ADV-0002-58).

## Cómo se verifica

G18 (CI de contratos), tests de especificación `tests/spec/test_contracts_*`, `tests/unit/contracts/`, autoprueba de `format`, fuzzing en `tests/security/`, test de deriva modelo-schema.
