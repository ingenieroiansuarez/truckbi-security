#!/usr/bin/env bats
# Tests de tools/fuzz_long.sh (segunda verificación del PR #2, R3): el script nunca
# acepta una duración menor que la del gate (QUALITY_GATES §2, >= 10 min).

setup() {
  ROOT="$(cd "$BATS_TEST_DIRNAME/../.." && pwd)"
  SCRIPT="$ROOT/tools/fuzz_long.sh"
}

@test "duración 0: error de uso, sin rondas" {
  run bash "$SCRIPT" 0
  [ "$status" -eq 2 ]
  [[ "$output" == *"al menos 600"* ]]
  [[ "$output" != *"fuzzing:"* ]]
}

@test "duración 599: error de uso" {
  run bash "$SCRIPT" 599
  [ "$status" -eq 2 ]
}

@test "duración no numérica: error de uso" {
  run bash "$SCRIPT" "10m"
  [ "$status" -eq 2 ]
  run bash "$SCRIPT" "-1"
  [ "$status" -eq 2 ]
  run bash "$SCRIPT" "600; true"
  [ "$status" -eq 2 ]
}
