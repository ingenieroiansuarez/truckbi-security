# Máquina de referencia de carga (QUALITY_GATES §0)

**Estado: sin máquina de referencia (U-11 abierta).** ian todavía no eligió la máquina fija de Fase 1. Hasta entonces toda medición de carga es **orientativa** (`"binding": false`) y el CI aplica los umbrales de la §3 ×2 en el runner alojado.

Cuando ian la elija, aquí se registran CPU, RAM, disco (tipo y sistema de archivos), SO, versión de Python y de Docker, y se repiten P1 (600 s) y P2 con `long-runs.yml` o en esa máquina para fijar las líneas base vinculantes.

## Mediciones orientativas del Sprint 2 (PR #3)

Contenedor de la nube de desarrollo: 4 vCPU x86_64, 15 GiB de RAM, Linux 6.18, Python 3.12.3. Pipeline medido: adaptador simulado → `IngestPipeline` → inbox → journal SQLite WAL con `synchronous=FULL` (todavía sin reducer).

| Perfil | Archivo | Resultado | Umbral §3 |
|---|---|---|---|
| P1 humo (60 s, 50 ev/s) | [`baselines/journal-load-p1.json`](baselines/journal-load-p1.json) | 3 000/3 000 persistidos, p95 3,4 ms, p99 6,4 ms, RSS +4,83 % | p95 ≤ 2 s, p99 ≤ 3 s, RSS < 5 % |
| P2 (2 000 en 5 s) | [`baselines/journal-load-p2.json`](baselines/journal-load-p2.json) | 2 010/2 010 persistidos, 0 rechazos, p95 118 ms, recuperación 0,21 s | 0 pérdidas, recuperación ≤ 30 s |

El crecimiento de RSS de P1 en 60 s queda cerca del límite del 5 %: en 60 s el calentamiento todavía pesa. La corrida de 600 s (`long-runs.yml`) es la que decide; si supera el 5 % es un defecto, no un umbral a ajustar.

## Retención del Sprint 2 (PR B, ADR-0012)

`tests/load/test_retention_load.py`, en el mismo contenedor. Son mediciones orientativas.

| Medición | Resultado |
|---|---|
| Inundación de 5 000 `identity.failed` (lotes de 50) | 1 777 a 1 928 ev/s (1 819 tras las correcciones de la revisión); 4 980 agregados y 20 guardados; 7 990 B lógicos; base más WAL ≈ 1,06 MB |
| 2 000 latidos guardados | 999 780 B lógicos; base 1,98 MB (1,98 B por byte lógico); WAL 4,69 MB |
| Compactar esos 2 000 latidos | 1,39 s; lo lógico vuelve a 0 B y las filas se borran: tras compactar, el journal ocupa unas 3 páginas y la base queda en el piso del esquema, unos 190 KB (una página por tabla o índice; medido con `dbstat` en ADV-0005-09). Antes, con lápidas, la base seguía en 1,85 MB |

**Para dimensionar `total_bytes`:**

- La base ocupa unas 2 veces los bytes lógicos.
- El WAL no se achica solo: SQLite no lo trunca sin `journal_size_limit`, y acá llegó a 2,3 veces la base.
- Mientras no se acote el WAL, `total_bytes` tiene que ser como mucho un tercio del espacio que se le dé a los datos. Ese espacio era, por ejemplo, el 70 % del SSD de ADR-0012.
- Acotar el WAL y revisar este factor en la máquina de referencia queda pendiente (U-11, R23).
