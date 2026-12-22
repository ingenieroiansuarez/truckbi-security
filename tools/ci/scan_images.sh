#!/usr/bin/env bash
# G21 y G22: escanea cada imagen local con trivy, saca su SBOM CycloneDX con syft y busca en él
# con grype. trivy no ve el intérprete de Python, que en la imagen oficial va compilado y sin
# paquete del sistema (ADV-0016-53); syft sí lo inventaría y grype lo busca por su CPE.
#
#   tools/ci/scan_images.sh <carpeta de salida> <imagen>...
#
# Falla con cualquier vulnerabilidad alta o crítica, tenga arreglo o no, y con cualquier secreto:
# una alta solo pasa con excepción aprobada por ian (QUALITY_GATES G21), que hoy no hay. Escanea
# todas las imágenes aunque una falle. Las herramientas corren en contenedores fijados por digest
# y leen la imagen de un archivo: no reciben el socket de Docker.
set -euo pipefail

TRIVY="aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36"
SYFT="anchore/syft:v1.58.0@sha256:1be4f32a53fdf0e20751603b88a26853044648089a017cc5cad7f5778a9fda03"
# Detrás de un proxy: opciones de `docker run` para bajar las bases de vulnerabilidades, p. ej.
# SCAN_NET_ARGS="--network host -e HTTPS_PROXY -e SSL_CERT_FILE=/ca -v /ruta/ca.crt:/ca:ro".
read -ra net_args <<<"${SCAN_NET_ARGS:-}"
GRYPE="anchore/grype:v0.124.0@sha256:4a04a5aa499cf7b31034a7a64adc098d642ab35b76535db878503dfacf8e9a77"
TRIVY_DB="${TRIVY_DB:-mirror.gcr.io/aquasec/trivy-db:2}"

[ "$#" -ge 2 ] || { echo "uso: $0 <carpeta de salida> <imagen>..." >&2; exit 2; }
mkdir -p "$1"
out=$(cd "$1" && pwd)
shift
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/cache"

as_me=(docker run --rm --user "$(id -u):$(id -g)" -v "$work:/work" -e HOME=/work -e TMPDIR=/work)
"${as_me[@]}" "${net_args[@]}" "$TRIVY" image --cache-dir /work/cache --download-db-only \
  --db-repository "$TRIVY_DB"
"${as_me[@]}" "${net_args[@]}" -e GRYPE_DB_CACHE_DIR=/work/cache/grype "$GRYPE" db update

status=0
for image in "$@"; do
  name=${image%%:*}
  name=${name//\//-}
  docker save "$image" -o "$work/$name.tar"
  echo "== $image"
  "${as_me[@]}" --network none "$TRIVY" image --cache-dir /work/cache --skip-db-update \
    --offline-scan --skip-version-check --scanners vuln,secret --severity HIGH,CRITICAL \
    --exit-code 1 --input "/work/$name.tar" || status=1
  "${as_me[@]}" --network none -e SYFT_CHECK_FOR_APP_UPDATE=false "$SYFT" scan \
    "docker-archive:/work/$name.tar" --output cyclonedx-json > "$out/$name.cdx.json"
  jq -e '.bomFormat == "CycloneDX" and any(.components[]; .name == "python" and .version)' \
    "$out/$name.cdx.json" > /dev/null \
    || { echo "::error::el SBOM de $image no trae el intérprete de Python"; status=1; }
  cp "$out/$name.cdx.json" "$work/sbom.json"
  "${as_me[@]}" --network none -e GRYPE_DB_CACHE_DIR=/work/cache/grype -e GRYPE_DB_AUTO_UPDATE=false \
    -e GRYPE_CHECK_FOR_APP_UPDATE=false "$GRYPE" sbom:/work/sbom.json --fail-on high || status=1
  rm "$work/$name.tar"
done
exit "$status"
