# Runner propio del CI (WSL en el PC de ian)

La decisión está en [ADR-0015](../arquitectura/adr/0015-ci-en-runner-propio.md). Este documento explica cómo se instala, cómo se opera y cómo se vuelve a GitHub.

## Estado

- **Desde el 2026-12-03 el CI corre otra vez en GitHub (`ubuntu-latest`).** ian pagó GitHub y borró la variable `CI_RUNNER`. Los runners del PC quedan instalados por si hay que volver (ver abajo). El motivo del cambio: con el PC apagado, los jobs quedaban en cola y GitHub los cancelaba a las 24 h (PR #13, 19 al 26 de noviembre).
- Distribución: `Ubuntu-24.04` en WSL2, con `systemd=true` y el usuario `runner` (en los grupos `sudo` y `docker`).
- La misma distribución tiene los runners de otro repositorio (`helio-wsl-01` y `helio-wsl-02`). Los de este repo van en directorios aparte, `~/truckbi-runner-NN`, y se registran solo en `ingenieroiansuarez/truckbi-security`.
- Hay varios runners porque el CI tiene jobs en paralelo, y un solo runner los ejecutaría uno detrás de otro. La excepción es G19 (carga): espera a que terminen los demás para medir throughput sin contención.

## Requisitos de la distribución (una vez)

El primer run en el PC (PR #7) falló en dos jobs, y el primer push a `main` en un tercero, por cosas que la imagen de GitHub trae y esta distribución no:

- **G15 (semgrep):** crea un entorno virtual con el Python del sistema y necesita `ensurepip`. Se instala con `sudo apt-get install -y python3.12-venv`.
- **Guardia de `main` (docs-ci):** usa `gh` para comprobar que el commit llegó por un PR fusionado por ian. Sin `gh` falla con código 127. Se instala con `sudo apt-get install -y gh`. El job usa `GITHUB_TOKEN` y no guarda credenciales en el WSL.
- **G14 (gitleaks):** `docker pull` buscaba `docker-credential-desktop.exe`, porque `~/.docker/config.json` tenía `{"credsStore":"desktop.exe"}` de Docker Desktop. Este CI solo baja imágenes públicas, así que el archivo de `runner` queda en `{}`. La copia anterior está en `~/.docker/config.json.bak-desktop`.

## Instalar un runner (una vez por runner)

En WSL, como `runner`:

```bash
N=01   # 01, 02, ...
mkdir -p ~/truckbi-runner-$N && cd ~/truckbi-runner-$N
cp -a ~/actions-runner/bin ~/actions-runner/externals ~/actions-runner/*.sh .   # misma versión que los otros
./config.sh --unattended --url https://github.com/ingenieroiansuarez/truckbi-security \
  --token "$TOKEN" --name truckbi-wsl-$N --labels truckbi --work _work --replace
echo 'ACTIONS_RUNNER_HOOK_JOB_STARTED=/home/runner/job-started-truckbi.sh' >> .env
cp ~/actions-runner/.path .path   # /opt/node primero: Node de la máquina
sudo ./svc.sh install runner && sudo ./svc.sh start
```

`TOKEN` es un token de registro y dura una hora. Se saca en Windows con `gh api -X POST repos/ingenieroiansuarez/truckbi-security/actions/runners/registration-token --jq .token`.

El hook `job-started-truckbi.sh` devuelve a `runner` la propiedad de `_work`, por si un `docker run` (gitleaks) dejó archivos de root.

## Mover el CI al runner o devolverlo a GitHub

```powershell
gh variable set CI_RUNNER --body self-hosted -R ingenieroiansuarez/truckbi-security   # al PC
gh variable delete CI_RUNNER -R ingenieroiansuarez/truckbi-security                  # de vuelta a GitHub
```

## Operación

- Si un job queda **en cola** mucho rato, probablemente el PC está apagado o WSL se detuvo. Abre WSL o borra la variable para que el job corra en GitHub.
- Los runners se detienen con `sudo systemctl stop actions.runner.ingenieroiansuarez-truckbi-security.truckbi-wsl-NN.service`. **No** uses `pkill`, porque deja una sesión abierta en GitHub y el runner no vuelve a arrancar.
- Para dar de baja un runner: detén el servicio, corre `./svc.sh uninstall` y después `./config.sh remove --token <token de remoción>`.
- G08 muta completos los archivos que cambia el PR, repartidos en trozos de a lo sumo 600 mutantes (`tools/g08_shards.py`), cada uno con `timeout-minutes: 340`. `sqlite_store.py` tiene unos 1 800 mutantes y va en 3 trozos; el más lento tardó 117 min en un runner alojado de 4 vCPU (2026-12-15).
- Disco: `docker builder prune -a -f` libera caché que se puede regenerar. No uses `docker image prune -a`, porque borra imágenes de otros proyectos.

## Pendiente de probar

Todavía no está probado que los runners sigan funcionando después de reiniciar el PC, de que entre en suspensión o tras una semana de uso real.
