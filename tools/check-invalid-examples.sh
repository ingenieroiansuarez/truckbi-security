#!/usr/bin/env bash
# Uso: check_invalid.sh <schema> <directorio>
set -uo pipefail
shopt -s nullglob
schema="$1"; dir="$2"
[ -f "$schema" ] || { echo "::error::No existe el schema $schema"; exit 2; }
files=("$dir"/*.json)
[ "${#files[@]}" -gt 0 ] || { echo "::error::No hay ejemplos inválidos en $dir"; exit 2; }
status=0
for f in "${files[@]}"; do
  exp="${f%.json}.expect"
  if [ ! -f "$exp" ]; then echo "::error file=$f::Falta $exp con el error esperado"; status=1; continue; fi
  want_path=$(sed -n 1p "$exp"); want_msg=$(sed -n 2p "$exp")
  if [ -z "$want_path" ] || [ -z "$want_msg" ]; then
    echo "::error file=$exp::El .expect necesita dos líneas no vacías: ruta JSON y fragmento del mensaje"; status=1; continue
  fi
  out=$(uvx check-jsonschema==0.39.0 --output-format json --schemafile "$schema" "$f" 2>/dev/null)
  if ! echo "$out" | jq -e '.parse_errors | length == 0' > /dev/null; then
    echo "::error file=$f::Error de parseo, no de validación"; status=1; continue
  fi
  if echo "$out" | jq -e --arg p "$want_path" --arg m "$want_msg" \
      '[.errors[] | select(.path == $p and (.message | contains($m)))] | length > 0' > /dev/null; then
    echo "ok (rechazado por $want_path): $f"
  else
    echo "::error file=$f::No falló con el error esperado ($want_path: $want_msg). Salida: $(echo "$out" | jq -c '.errors')"
    status=1
  fi
done
exit $status
