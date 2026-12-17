# ADR-0015: CI en un runner propio en WSL

- Estado: Aceptado
- Fecha: 2026-11-14
- Decisores: ian
- Revisión adversarial: no aplica (cambio de infraestructura de CI, sin código del producto)

## Contexto

El 2026-11-14 todos los jobs del PR #6 terminaron en 2 o 3 segundos sin ejecutar ningún paso. La anotación del check run decía: *"The job was not started because recent account payments have failed or your spending limit needs to be increased"*. El repo es privado en el plan gratuito, y las corridas de G08 (mutación, hasta 90 min) y de `long-runs.yml` consumen los minutos alojados rápido. Sin CI no hay compuertas, y sin compuertas no se fusiona nada con evidencia.

## Decisión

Los jobs corren en un runner propio en el PC de ian, en Ubuntu 24.04 sobre WSL2, cuando la variable del repositorio `CI_RUNNER` vale `self-hosted`. Sin la variable, vuelven a `ubuntu-latest` de GitHub. Cada job declara:

```yaml
runs-on: ${{ vars.CI_RUNNER || 'ubuntu-latest' }}
```

Dónde corren los jobs es una variable, no una edición de los workflows: volver a GitHub es borrar la variable.

## Alternativas consideradas

- **Subir el límite de gasto de GitHub.** Cuesta dinero cada mes y la mutación seguiría siendo cara. Sigue disponible como respaldo, borrando la variable.
- **Hacer público el repo.** Los minutos serían gratis, pero el proyecto es privado.
- **Reducir las compuertas.** Descartado: CLAUDE.md prohíbe bajar umbrales o saltar tests.

## Consecuencias

- Los minutos no cuestan, y el PC (32 hilos, 40 GB) es más rápido que el runner alojado de 2 núcleos.
- Si el PC está apagado o WSL se detuvo, los jobs quedan **en cola** (no en rojo). En ese caso, encender el PC o borrar `CI_RUNNER` para volver a GitHub.
- El runner ejecuta lo que traiga cualquier rama, en el PC de ian. Esto es aceptable mientras el repo sea privado y con un solo autor. **Se vuelve a revisar el día que el repo acepte PR de otra persona.**
- 2026-12-15: ian hizo público el repo por un tiempo, para tener minutos ilimitados de Actions, y lo volverá a hacer privado. Mientras sea público, un PR de un fork puede pedir `runs-on: self-hosted` en su propia copia del workflow, así que los runners del PC deben estar detenidos (ADV-0013-CI-07). Los tiempos medidos ese día son de runners de 4 vCPU (repo público); con el repo privado el runner estándar tiene 2 vCPU y los jobs tardan cerca del doble.
- La carga (G19) sigue siendo orientativa: la máquina de referencia (U-11) sigue sin definir, y este PC tampoco lo es.
- En el PC, G19 corrió a la vez que los otros 8 jobs y falló dos veces por contención (822 y 878 ev/s frente a la base de 1375). Pasó cuando corrió solo. Por eso el job `load` espera a los demás (`needs` con `if: !cancelled()`), y corre aunque alguno falle. No se cambió ni la base ni el umbral.
- Las herramientas que el CI baja con versión fijada (uv, Python, bats con lockfile y la imagen de gitleaks) son las mismas en los dos lados. Lo que no está fijado es lo del sistema: git, Docker y Node del host.

## Cómo se verifica

- Un run del CI sobre esta rama con `CI_RUNNER=self-hosted` termina con los jobs ejecutados en `truckbi-wsl-*` (se ve en el nombre del runner de cada job).
- El procedimiento para instalar, operar y volver atrás está en [RUNNER_LOCAL.md](../../mantenimiento/RUNNER_LOCAL.md).
