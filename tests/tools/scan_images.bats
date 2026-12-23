#!/usr/bin/env bats
# Tests de tools/ci/scan_images.sh (G21, G22) con un docker falso: el script falla cuando una
# imagen trae hallazgos o su SBOM sale vacío, y aun así escanea las demás.

setup() {
  ROOT="$(cd "$BATS_TEST_DIRNAME/../.." && pwd)"
  SCRIPT="$ROOT/tools/ci/scan_images.sh"
  mkdir "$BATS_TEST_TMPDIR/bin"
  cat > "$BATS_TEST_TMPDIR/bin/docker" <<'D'
#!/usr/bin/env bash
echo "$*" >> "$DOCKER_LOG"
case "$*" in
  save*) touch "$4" ;;
  *--download-db-only*) exit "${DB_RC:-0}" ;;
  *aquasec/trivy*"${BAD_IMAGE:-ninguna}.tar"*) exit 1 ;;
  *anchore/grype*"db update"*) exit "${GRYPE_DB_RC:-0}" ;;
  *anchore/grype*) exit "${GRYPE_RC:-0}" ;;
  *anchore/syft*) printf '%s' "$SBOM" ;;
esac
D
  chmod +x "$BATS_TEST_TMPDIR/bin/docker"
  export DOCKER_LOG="$BATS_TEST_TMPDIR/log" PATH="$BATS_TEST_TMPDIR/bin:$PATH"
  OUT="$BATS_TEST_TMPDIR/out"
  export SBOM='{"bomFormat":"CycloneDX","components":[{"name":"python","version":"3.12.13"}]}'
}

@test "sin imágenes: error de uso" {
  run bash "$SCRIPT" "$OUT"
  [ "$status" -eq 2 ]
}

@test "todo limpio: pasa y deja un SBOM por imagen" {
  run bash "$SCRIPT" "$OUT" a:local b:local
  [ "$status" -eq 0 ]
  [ -s "$OUT/a.cdx.json" ]
  [ -s "$OUT/b.cdx.json" ]
}

@test "un hallazgo en la primera imagen falla, y la segunda se escanea igual" {
  BAD_IMAGE=a run bash "$SCRIPT" "$OUT" a:local b:local
  [ "$status" -eq 1 ]
  [ -s "$OUT/b.cdx.json" ]
}

@test "un SBOM sin componentes falla" {
  SBOM='{"bomFormat":"CycloneDX","components":[]}' run bash "$SCRIPT" "$OUT" a:local
  [ "$status" -eq 1 ]
}

@test "un SBOM sin el intérprete de Python, o sin su versión, falla" {
  SBOM='{"bomFormat":"CycloneDX","components":[{"name":"musl","version":"1"}]}' \
    run bash "$SCRIPT" "$OUT" a:local
  [ "$status" -eq 1 ]
  SBOM='{"bomFormat":"CycloneDX","components":[{"name":"python"}]}' run bash "$SCRIPT" "$OUT" a:local
  [ "$status" -eq 1 ]
}

@test "un hallazgo de grype en el SBOM falla" {
  GRYPE_RC=2 run bash "$SCRIPT" "$OUT" a:local
  [ "$status" -eq 1 ]
  grep -q -- "sbom:/work/sbom.json --fail-on high" "$DOCKER_LOG"
}

@test "sin la base de grype tampoco hay verde" {
  GRYPE_DB_RC=1 run bash "$SCRIPT" "$OUT" a:local
  [ "$status" -ne 0 ]
  [ ! -e "$OUT/a.cdx.json" ]
}

@test "sin base de vulnerabilidades no hay escaneo ni verde" {
  DB_RC=1 run bash "$SCRIPT" "$OUT" a:local
  [ "$status" -ne 0 ]
  [ ! -e "$OUT/a.cdx.json" ]
}

@test "trivy falla con altas y críticas, tengan arreglo o no" {
  run bash "$SCRIPT" "$OUT" a:local
  grep -q -- "--severity HIGH,CRITICAL --exit-code 1" "$DOCKER_LOG"
  ! grep -q -- "--ignore-unfixed" "$DOCKER_LOG"
}
