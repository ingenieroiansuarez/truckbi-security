# Imágenes de la Fase 1 (SPRINT-04-PLAN §7.7): la nube mock, el edge del runner y el servicio de
# un solo uso que genera llaves sintéticas. Se construyen desde la raíz del repo:
#   docker compose -f deploy/compose.yaml build
#
# La base va fijada por digest: python:3.12-alpine, porque la de Debian trae 10 CVE altas sin
# arreglo en paquetes que no se usan (G21). Encima se instalan los parches de Alpine posteriores
# a ese digest; donde su espejo no se alcance, --build-arg OS_UPDATES=0 los omite (el CI nunca).
# uv es la misma versión del CI e instala exactamente uv.lock. Detrás de un proxy que firma con
# su propia CA, esta se pasa como secreto de construcción, que no queda en la imagen:
# --secret id=ca,src=ca.crt.
FROM python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc AS base
ARG OS_UPDATES=1
RUN if [ "$OS_UPDATES" = 1 ]; then apk upgrade --no-cache; fi

FROM base AS build
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/guardian
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca SSL_CERT_FILE=/run/secrets/ca; fi \
 && pip install --no-cache-dir --disable-pip-version-check uv==0.11.32
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY packages packages
COPY apps/edge apps/edge
COPY apps/mock-cloud apps/mock-cloud

FROM build AS build-cloud
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca SSL_CERT_FILE=/run/secrets/ca; fi \
 && uv sync --frozen --no-dev --no-editable --package guardian-mock-cloud

FROM build AS build-edge
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca SSL_CERT_FILE=/run/secrets/ca; fi \
 && uv sync --frozen --no-dev --no-editable --package guardian-edge

# Lo común a las tres: sin pip (no hace falta en ejecución y trae sus propias dependencias), un
# usuario sin privilegios y los puntos de montaje, que heredan su dueño los volúmenes nuevos.
FROM base AS runtime
RUN pip uninstall --yes --quiet --root-user-action=ignore pip \
 && adduser -D -H -u 10001 -s /sbin/nologin guardian \
 && install -d -o guardian -g guardian -m 0700 /run/guardian/edge /run/guardian/cloud /var/lib/guardian
ENV PATH=/opt/guardian/bin:/usr/local/bin:/usr/bin:/bin PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001:10001

FROM runtime AS cloud
COPY --from=build-cloud /opt/guardian /opt/guardian
EXPOSE 8080
CMD ["uvicorn", "--factory", "guardian_mock_cloud.server:app_from_env", "--host", "0.0.0.0", "--port", "8080", "--no-server-header"]

FROM cloud AS provision
COPY deploy/provision.py /opt/provision.py
CMD ["python", "/opt/provision.py"]

FROM runtime AS edge
COPY --from=build-edge /opt/guardian /opt/guardian
COPY scenarios /opt/scenarios
WORKDIR /opt
ENTRYPOINT ["guardian"]
