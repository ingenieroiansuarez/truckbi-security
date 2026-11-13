#!/usr/bin/env bats
# Tests del script tools/check-invalid-examples.sh (excepción del Sprint 0, ADV-0001-52).
# Cada caso negativo debe hacer FALLAR al script; si alguno pasa, G18 daría verde en falso.

setup() {
  ROOT="$(cd "$BATS_TEST_DIRNAME/../.." && pwd)"
  SCRIPT="$ROOT/tools/check-invalid-examples.sh"
  SCHEMA="$ROOT/packages/contracts/schemas/guardian-event.v1.schema.json"
  DIR="$BATS_TEST_TMPDIR/ex"
  mkdir -p "$DIR"
  cp "$ROOT/packages/contracts/examples/invalid/nil-uuid.json" "$DIR/case.json"
  cp "$ROOT/packages/contracts/examples/invalid/nil-uuid.expect" "$DIR/case.expect"
}

@test "los ejemplos inválidos reales del repo pasan el script" {
  run bash "$SCRIPT" "$SCHEMA" "$ROOT/packages/contracts/examples/invalid"
  [ "$status" -eq 0 ]
  [[ "$output" == *"ok (rechazado por"* ]]
}

@test "los escenarios inválidos reales del repo pasan el script" {
  run bash "$SCRIPT" "$ROOT/packages/contracts/schemas/scenario.v1.schema.json" \
    "$ROOT/packages/contracts/examples/scenarios-invalid"
  [ "$status" -eq 0 ]
}

@test "un caso inválido con su error esperado pasa" {
  run bash "$SCRIPT" "$SCHEMA" "$DIR"
  [ "$status" -eq 0 ]
}

@test "schema inexistente: sale con 2" {
  run bash "$SCRIPT" "$BATS_TEST_TMPDIR/no-existe.json" "$DIR"
  [ "$status" -eq 2 ]
  [[ "$output" == *"No existe el schema"* ]]
}

@test "directorio sin ejemplos: sale con 2 (no da verde vacío)" {
  mkdir -p "$BATS_TEST_TMPDIR/vacio"
  run bash "$SCRIPT" "$SCHEMA" "$BATS_TEST_TMPDIR/vacio"
  [ "$status" -eq 2 ]
  [[ "$output" == *"No hay ejemplos"* ]]
}

@test "falta el .expect: falla" {
  rm "$DIR/case.expect"
  run bash "$SCRIPT" "$SCHEMA" "$DIR"
  [ "$status" -eq 1 ]
  [[ "$output" == *"Falta"* ]]
}

@test ".expect con una línea vacía: falla" {
  printf '$.event_id\n\n' > "$DIR/case.expect"
  run bash "$SCRIPT" "$SCHEMA" "$DIR"
  [ "$status" -eq 1 ]
  [[ "$output" == *"dos líneas no vacías"* ]]
}

@test "un ejemplo que en realidad es válido: falla" {
  cp "$ROOT/packages/contracts/examples/valid/panic-pressed.json" "$DIR/case.json"
  run bash "$SCRIPT" "$SCHEMA" "$DIR"
  [ "$status" -eq 1 ]
  [[ "$output" == *"No falló con el error esperado"* ]]
}

@test "falla por otra razón distinta de la esperada: falla" {
  printf '$.sequence\nis less than the minimum\n' > "$DIR/case.expect"
  run bash "$SCRIPT" "$SCHEMA" "$DIR"
  [ "$status" -eq 1 ]
}

@test "JSON roto (error de parseo, no de validación): falla" {
  printf '{"event_id": ' > "$DIR/case.json"
  run bash "$SCRIPT" "$SCHEMA" "$DIR"
  [ "$status" -eq 1 ]
  [[ "$output" == *"parseo"* ]]
}

@test "un caso bueno no tapa a uno malo en el mismo directorio" {
  cp "$ROOT/packages/contracts/examples/valid/panic-pressed.json" "$DIR/zz-valid.json"
  cp "$DIR/case.expect" "$DIR/zz-valid.expect"
  run bash "$SCRIPT" "$SCHEMA" "$DIR"
  [ "$status" -eq 1 ]
}
