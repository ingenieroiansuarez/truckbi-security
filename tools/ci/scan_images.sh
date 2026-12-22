#!/usr/bin/env bash
# G21 y G22: escanea con trivy y saca el SBOM CycloneDX con syft de cada imagen local.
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
# Detrás de un proxy: opciones de `docker run` para bajar la base de vulnerabilidades, p. ej.
# SCAN_NET_ARGS="--network host -e HTTPS_PROXY -e SSL_CERT_FILE=/ca -v /ruta/ca.crt:/ca:ro".
read -ra net_args <<<"${SCAN_NET_ARGS:-}"
TRIVY_DB="${TRIVY_DB:-mirror.gcr.io/aquasec/trivy-db:2}"

[ "$#" -ge 2 ] || { echo "uso: $0 <carpeta de salida> <imagen>..." >&2; exit 2; }
mkdir -p "$1"
out=$(cd "$1" && pwd)
shift
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/cache"

as_me=(docker run --rm --user "$(id -u):$(id -g)" -v "$work:/work" -e HOME=/tmp)
"${as_me[@]}" "${net_args[@]}" "$TRIVY" image --cache-dir /work/cache --download-db-only \
  --db-repository "$TRIVY_DB"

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
    "docker-archive:/work/$name.tar" --quiet --output cyclonedx-json > "$out/$name.cdx.json"
  # Un SBOM vacío no es un SBOM.
  jq -e '.bomFormat == "CycloneDX" and (.components | length) > 0' "$out/$name.cdx.json" > /dev/null \
    || { echo "::error::SBOM vacío de $image"; status=1; }
  rm "$work/$name.tar"
done
exit "$status"
