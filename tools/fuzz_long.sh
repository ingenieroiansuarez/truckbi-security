#!/usr/bin/env bash
# Barrido de fuzzing de cierre de sprint (QUALITY_GATES §2: parsers ≥ 10 min).
# Repite los tests de fuzzing con el perfil `fuzz` y semillas nuevas hasta cumplir la duración.
# Uso: bash tools/fuzz_long.sh [segundos]   (por defecto 600)
set -euo pipefail
limit="${1:-600}"
start=$(date +%s)
rounds=0
while [ $(( $(date +%s) - start )) -lt "$limit" ]; do
  HYPOTHESIS_PROFILE=fuzz uv run pytest -q -p no:cacheprovider \
    tests/security/test_fuzz_event_validator.py tests/spec/test_contracts_fuzz_spec.py
  rounds=$((rounds + 1))
done
echo "fuzzing: $rounds rondas en $(( $(date +%s) - start )) s, 0 fallas"
