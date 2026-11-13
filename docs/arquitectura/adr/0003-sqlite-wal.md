# ADR-0003: SQLite en modo WAL para persistencia local

- Estado: Aceptado (PR #1, fusionado por ian el 2026-11-13)
- Fecha: 2026-11-13
- Decisores: ian
- Revisión adversarial: [PR-0001](../../revisiones/PR-0001.md)

## Contexto

El edge debe funcionar offline durante días y sobrevivir a cortes abruptos de energía sin perder eventos confirmados.

## Decisión

SQLite en modo WAL con:

- Un solo escritor (un hilo o proceso dueño de las escrituras); lectores concurrentes.
- `synchronous=FULL` para tablas de journal e inbox/outbox. Se mide el costo en Sprint 2; solo se relaja con ADR nueva y evidencia de que no se pierden eventos confirmados.
- Un evento está **confirmado** solo cuando su transacción hizo commit. La fuente (adaptador) recibe el ACK después del commit.
- Migraciones versionadas, cada una con test.
- `PRAGMA integrity_check` al arrancar y respaldo periódico con la API de backup de SQLite.
- Presupuesto de disco según ADR-0012.

SQLite WAL **no es cifrado**. La evidencia y los datos sensibles se cifran aparte (ver Sprint 7 y modelo de amenazas).

## Alternativas consideradas

- **Archivos append-only propios:** más control, mucho más riesgo de bugs de durabilidad.
- **PostgreSQL embebido / RocksDB:** más pesado o menos herramientas de inspección.

## Consecuencias

- Durabilidad depende también del hardware: en Fase 2 se valida que el SSD USB respete `fsync` (F2-03).
- Un solo escritor simplifica la concurrencia, pero obliga a que el escritor no se bloquee con trabajo pesado.

## Cómo se verifica

Harness de kill -9 (G11, F1-04); 500 cortes de energía en banco (F2-03).
