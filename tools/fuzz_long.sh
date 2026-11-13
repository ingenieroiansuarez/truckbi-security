#!/usr/bin/env bash
# Barrido de fuzzing de cierre de sprint (QUALITY_GATES §2: parsers ≥ 10 min).
# Repite los tests de fuzzing con el perfil `fuzz` y semillas nuevas hasta cumplir la duración.
# Uso: bash tools/fuzz_long.sh [segundos]   (por defecto y como mínimo 600)
# Un argumento menor que 600 o no numérico es un error de uso (código 2): el script no
# puede dejar una evidencia aparente del gate sin haber hecho el barrido completo.
set -euo pipefail
MIN_SECONDS=600
limit="${1:-$MIN_SECONDS}"
if ! [[ "$limit" =~ ^[0-9]+$ ]] || [ "$limit" -lt "$MIN_SECONDS" ]; then
  echo "error: la duración debe ser un entero de al menos $MIN_SECONDS segundos" >&2
  exit 2
fi
start=$(date +%s)
rounds=0
while [ $(( $(date +%s) - start )) -lt "$limit" ]; do
  HYPOTHESIS_PROFILE=fuzz uv run pytest -q -p no:cacheprovider \
    tests/security/test_fuzz_event_validator.py tests/spec/test_contracts_fuzz_spec.py
  rounds=$((rounds + 1))
done
if [ "$rounds" -lt 1 ]; then
  echo "error: no se completó ninguna ronda" >&2
  exit 1
fi
echo "fuzzing: $rounds rondas en $(( $(date +%s) - start )) s, 0 fallas"
