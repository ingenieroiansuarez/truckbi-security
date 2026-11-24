# ADR-0019: Apps Android del operador y del conductor, y el pánico desde el teléfono

- Estado: Propuesto (PR #14). ian aprobó la recomendación el 2026-11-24 ("de acuerdo a todo lo que recomiendes"); pasa a Aceptado cuando fusione el PR.
- Fecha: 2026-11-24
- Decisores: ian
- Revisión adversarial: [PR-0014](../../revisiones/PR-0014.md), hallazgos ADV-0014-74 y ADV-0014-75

## Contexto

ian decidió el 24 de noviembre de 2026 que el MVP 1 incluya dos APK (Sprint 7B, criterio F1-16): una para el operador y otra para el conductor. El roadmap ya las describe, pero no había una decisión de arquitectura. La revisión adversarial encontró dos huecos:

- **ADV-0014-75:** se agrega un lenguaje y dos apps sin ADR. ADR-0002 eligió React y TypeScript para las interfaces, y ADR-0006 fija el monorepo.
- **ADV-0014-74:** el schema solo acepta `panic.pressed` de `sensor_board` o `simulation`, y no está definido cómo llega el pánico del teléfono al edge. Si pasa por la nube, el pánico no funciona sin señal y la decisión de abrir el incidente dependería de la nube, lo que contradice INV-06. Además, si la identidad del teléfono pudiera marcar el vehículo como atendido, suprimiría R-002 y R-005.

Fuerzas:

- El pánico es la función que más importa y tiene que funcionar justo cuando no hay red (INV-06, T01).
- El conductor puede estar coaccionado (T17). Nada en su teléfono puede cerrar, ocultar ni rebajar un incidente (regla 3, ADR-0010 regla 5).
- El teléfono del conductor puede perderse, robarse o tener software hostil.
- Las llaves no pueden salir del teléfono (INV-07, T10).

## Decisión

**Las dos apps son nativas en Kotlin. El pánico del teléfono llega al edge por un enlace local dentro de la cabina, nunca solo por la nube, y la app del conductor no puede marcar el vehículo como atendido ni tiene ninguna ruta de cierre.**

1. **Stack.**
   - Kotlin con Jetpack Compose. Dos apps en el monorepo: `apps/operator-android` y `apps/driver-android` (ADR-0006).
   - La lógica que importa (firma de acciones, validación de respuestas, reglas de qué puede pedir cada app) va en módulos Kotlin puros, sin dependencias de Android. Así se pueden medir con cobertura y mutación en la JVM.
   - Las herramientas de cobertura y mutación para Kotlin (por ejemplo, Kover y PIT) y sus umbrales entran a QUALITY_GATES en un PR de metodología propio, con dos adversarios (METODOLOGIA §7, ADV-0014-76), antes de empezar el Sprint 7B.
   - ADR-0002 sigue vigente para el simulador y la consola web.

2. **App del operador.**
   - Habla solo con la nube, igual que la consola web del operador. Nunca habla con el camión.
   - Cada acción (cerrar y confirmar, R-007 y R-008) se firma con una llave no exportable del Android Keystore, por el canal de acciones firmadas del Sprint 4. Ese canal se define en el PR del Sprint 4, que todavía no está en esta rama: su plan lo asigna a un "ADR-0019: canal de acciones firmadas", número que choca con este ADR. Decisión de ian (2026-11-24): ese ADR del Sprint 4 pasa a ser ADR-0020 y este conserva el 0019. ADR-0018 (credencial del dispositivo) trata lo que el dispositivo firma al subir, no este canal. El cierre sigue siendo de dos acciones firmadas.
   - El algoritmo de esa llave se fija en el Sprint 7B según lo que soporte el Keystore de los teléfonos objetivo (incógnita nueva, ver abajo). El canal de la nube tiene que aceptarlo.

3. **Pánico desde la app del conductor.**
   - El teléfono manda el pánico **al edge del camión por un enlace local**. En el MVP 1 (simulación) es una conexión en la red local con el edge simulado. En la Fase 2 el enlace concreto (Bluetooth de bajo consumo con la placa de sensores o Wi-Fi del propio edge) se decide en el banco, en el Sprint H4, y se registra en un ADR nuevo.
   - Cada mensaje va firmado con la llave del teléfono, que tiene que estar emparejada con ese vehículo. Lleva contador y ventana de tiempo contra repetición (T09).
   - El edge lo registra como `panic.pressed` con una fuente nueva, `driver_app`. El schema sube a una versión menor en el Sprint 7B (ADR-0008) y se actualiza el contrato.
   - El edge decide con la regla R-001 igual que con el botón físico, en modo silencioso. El journal del camión es la fuente de verdad.
   - El teléfono puede mandar además una copia a la nube cuando tenga señal. La nube la trata solo como aviso temprano: el incidente lo abre el edge.
   - El pánico del teléfono **se suma** al botón físico, nunca lo reemplaza.
   - Si el teléfono no alcanza al edge, la app dice "no se pudo confirmar" sin revelar nada en pantalla que delate al conductor (T17). Reintenta mientras el conductor no la cancele, y el botón físico sigue disponible.

4. **Identidad desde el teléfono.**
   - La app del conductor es un complemento de NFC + PIN (Sprint 6), nunca un reemplazo.
   - **La identidad del teléfono sola no marca el vehículo como atendido.** Solo NFC + PIN en la cabina lo hace. La del teléfono queda como evidencia en la traza. Así un teléfono robado o clonado no puede suprimir R-002 ni R-005.

5. **Sin rutas de cierre en la app del conductor.**
   - Ninguna pantalla, API, intent ni mensaje del enlace local puede cerrar, confirmar, descartar ni rebajar un incidente.
   - El edge rechaza cualquier `incident.action` que no venga del canal remoto firmado del operador (ya lo exige ADR-0010 regla 5). Por eso, aunque se modifique el APK, no puede cerrar nada.

6. **Datos.** Ningún APK lleva secretos, datos personales reales ni el UID de una tarjeta (INV-07). El almacenamiento local va cifrado y las conexiones a la nube usan certificado fijado.

## Alternativas consideradas

- **React Native o Expo, reutilizando TypeScript.** Se descarta porque el pánico necesita un servicio en primer plano con Bluetooth y el Keystore, que en React Native pasan por módulos nativos de todos modos. El test de arquitectura sobre el APK (sin rutas de cierre) es más simple de demostrar con código nativo. A cambio, se pierde reutilizar código del simulador.
- **Una sola app con dos roles.** Se descarta porque el APK del conductor tendría el código de cierre del operador, aunque estuviera escondido. Con dos APK, el del conductor no lo contiene, y eso se puede probar.
- **Pánico del teléfono solo por la nube.** Se descarta porque no funciona sin señal, contradice INV-06 y deja el incidente fuera del journal del camión.
- **Que la app del conductor marque el vehículo como atendido.** Se descarta porque un teléfono robado o clonado apagaría R-002 y R-005, las reglas que protegen el camión desatendido.

## Consecuencias

- Entra un lenguaje nuevo con su propia cadena de herramientas (Gradle, emulador, análisis del APK). El CI necesita un emulador Android o un runner que lo tenga (ver ADR-0015).
- El pánico gana un segundo camino que no depende del cableado del botón, pero el camino del teléfono depende de que esté emparejado y cerca del edge.
- Hay una superficie de ataque nueva: un teléfono perdido o robado, un enlace local falsificado y la repetición de mensajes. Se agregan T33 a T35 al modelo de amenazas.
- El schema sube de versión menor en el Sprint 7B (fuente `driver_app`).
- **Incógnitas nuevas, para INCOGNITAS.md:**
  - qué algoritmos soporta el Keystore de los teléfonos que usen los operadores y conductores del piloto;
  - si las empresas permiten instalar una app en el teléfono personal del conductor o hay que dar un teléfono de la empresa;
  - el alcance real de Bluetooth dentro de la cabina, con el motor encendido.

## Cómo se verifica

- **Test de arquitectura sobre el APK del conductor:** no contiene símbolos, rutas ni intents de cierre o confirmación.
- **Test del edge:** un `incident.action` que llega por el enlace local se rechaza y queda como anomalía.
- **Propiedad:** ninguna secuencia de eventos de `driver_app` lleva un incidente abierto a `RECOVERY` ni a `NORMAL`, ni marca el vehículo como atendido.
- **E2E en emulador** (F1-16): sin red hacia la nube, el conductor presiona pánico, el edge abre `INCIDENT` y el journal lo registra. Al volver la red, el incidente aparece en la app del operador, que lo cierra con dos acciones firmadas.
- **Seguridad:** repetición y falsificación de mensajes del enlace local, de un teléfono no emparejado y de acciones firmadas del operador. Análisis estático de los dos APK.
