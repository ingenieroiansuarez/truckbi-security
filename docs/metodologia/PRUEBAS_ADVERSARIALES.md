# Protocolo de pruebas adversariales

Regla madre: **quien escribe el código no lo valida.** El autor siempre tenderá a confirmar que su trabajo funciona. La validación la hacen agentes adversariales independientes cuyo único objetivo es demostrar que el cambio está mal, y la decisión final la toma ian.

## 1. Roles

| Rol | Quién | Puede | No puede |
|---|---|---|---|
| **Autor** | Una sesión de Claude (o persona) | Implementar, escribir sus tests, corregir hallazgos | Revisar su propio PR, cerrar hallazgos, modificar tests de especificación o tests rojos del adversario, bajar umbrales |
| **Especificador** | Agente distinto al autor | Escribir tests de aceptación desde la documentación antes de la implementación | Ver el código del autor antes de entregar sus tests |
| **Adversario** | Agente nuevo, sin el contexto del autor | Atacar el cambio, escribir tests que fallen, reportar hallazgos | Modificar código de producción |
| **Verificador** | Agente nuevo, siempre distinto al autor y al adversario que encontró el hallazgo | Confirmar que cada corrección cierra el hallazgo | Cerrar hallazgos sin evidencia |
| **Árbitro** | ian | Aceptar riesgos, decidir disputas, **marcar hallazgos como Rechazados o tests rojos como inválidos** (solo él), aprobar excepciones, fusionar | Ninguna restricción |

## 2. Independencia: cómo se garantiza

1. El adversario se lanza como **sesión o subagente nuevo**, sin la conversación del autor, sin su razonamiento y sin su resumen de "por qué está bien".
2. Recibe solo: la documentación del repo, el diff o la rama, y el prompt estándar de [PROMPT_ADVERSARIO.md](PROMPT_ADVERSARIO.md). La zona y los enfoques salen del sprint del roadmap y de los archivos del diff, no de la elección del autor; el adversario puede ampliar el alcance. No recibe hipótesis del autor.
3. Cada adversario tiene un **enfoque distinto** (sección 3) para reducir puntos ciegos compartidos.
4. El adversario debe **reproducir** cada hallazgo: un test que falla, un comando, o una cita exacta del documento contradicho. Un hallazgo sin reproducción se marca `PLAUSIBLE` y lo decide ian.
5. Los agentes del mismo modelo comparten sesgos. Se compensa con herramientas no-LLM (mutación, fuzzing, property-based testing, SAST, DAST) y con revisión humana externa en las compuertas de fase.

## 3. Enfoques de ataque

Cada PR con código recibe **siempre** los enfoques **A, B y C**, más los que indique el roadmap para su sprint. Un PR solo de documentación recibe siempre **H y C**, más **G** si toca contratos. Las zonas críticas (ver METODOLOGIA §3.2) tienen al menos dos adversarios distintos.

| Enfoque | Pregunta que intenta responder | Técnicas |
|---|---|---|
| **A. Corrección** | ¿Hace lo que dice la especificación en todos los casos? | Casos borde, entradas inválidas, orden de eventos, valores límite, property-based tests |
| **B. Calidad de los tests** | ¿Los tests detectarían un bug real? | Mutación manual y automática, tests que no afirman nada, mocks que esconden el comportamiento, cobertura engañosa |
| **C. Invariantes de seguridad física** | ¿Hay alguna forma de violar INV-01 a INV-07? | Secuencias de eventos adversas, búsqueda de rutas a actuadores, pérdida de señal disfrazada |
| **D. Persistencia y fallas** | ¿Se pierde o duplica algo si el proceso muere, el disco se llena o el reloj salta? | kill -9 en puntos aleatorios, disco lleno, WAL corrupto, reloj atrasado/adelantado, reinicio a mitad de sync |
| **E. Seguridad** | ¿Un atacante puede leer, escribir o suplantar? | Replay, suplantación de dispositivo, cruce de tenants, inyección, path traversal en evidencia, manejo de llaves, secretos en logs |
| **F. Concurrencia y carga** | ¿Qué pasa bajo presión? | Ráfagas, backlog de 72 h, 429/500 del cloud, colas acotadas, memoria |
| **G. Contratos** | ¿Se rompe la compatibilidad? | Cambios de schema, campos opcionales, versiones viejas, simulador vs. adaptador real |
| **H. Documentación** | ¿Lo escrito contradice al código o a otro documento? | Lectura cruzada de docs, ADRs y código |

## 4. Ciclo de un PR

1. El autor abre el PR con CI verde.
2. Se lanzan los adversarios con el prompt estándar. Cada uno entrega:
   - Tests rojos (si los hay) en una rama `adv/<pr>-<enfoque>` o como parche adjunto.
   - Lista de hallazgos en el formato de la sección 5.
3. Los tests rojos se incorporan al PR **sin modificar su aserción** y quedan para siempre como tests de regresión. Solo ian puede declarar inválido un test rojo.
4. El autor corrige.
5. Un verificador nuevo revisa cada hallazgo cerrado y confirma con evidencia (el test rojo ahora pasa, el comando ya no falla).
6. La salida literal de cada adversario y verificador se guarda sin editar en `docs/revisiones/PR-XXXX/`. El registro consolidado queda en `docs/revisiones/PR-XXXX.md` y el resumen en la descripción del PR; ambos deben poder contrastarse con la salida literal.
7. ian decide los hallazgos en disputa y fusiona.

## 5. Formato de hallazgo

```markdown
### ADV-<PR>-<NN>: <título corto>

- Severidad: Crítica | Alta | Media | Baja | Info
- Enfoque: A–H
- Veredicto: CONFIRMADO (reproducido) | PLAUSIBLE (no reproducido)
- Ubicación: ruta/archivo.py:línea o documento §sección
- Reproducción: test, comando o cita exacta
- Impacto: qué sale mal y en qué condición
- Corrección propuesta: (opcional)
- Estado: Abierto | Corregido | Verificado | Aceptado como riesgo (ian) | Rechazado (solo ian, con razón)
- Verificado por: <agente/sesión> el <fecha>
```

## 6. Severidad y regla de merge

| Severidad | Definición | Regla de merge |
|---|---|---|
| **Crítica** | Viola una invariante de seguridad física, pierde eventos confirmados, expone credenciales o datos de otro tenant | Bloquea. Sin excepción posible salvo decisión escrita de ian. |
| **Alta** | Resultado incorrecto en un caso realista, test que no detecta un bug real en zona crítica, vulnerabilidad explotable | Bloquea hasta *Verificado*. |
| **Media** | Caso borde poco probable, deuda que complicará el siguiente sprint | Se corrige en el PR, o se acepta con issue enlazado y aprobación de ian. |
| **Baja / Info** | Estilo, claridad, mejora | Queda a criterio del autor; se registra. |

Un PR **no se fusiona** con hallazgos Críticos o Altos en estado distinto de *Verificado* o *Aceptado como riesgo (ian)*.

## 7. Métricas del proceso

Se reportan en el cierre de cada sprint:

- Hallazgos por severidad y por enfoque.
- Hallazgos encontrados por adversarios vs. encontrados después del merge (escapes). Un escape Crítico o Alto dispara una retrospectiva y un ajuste del prompt adversarial.
- Puntaje de mutación por paquete.
- Tiempo medio de hallazgo a verificado.

## 8. Qué no es revisión adversarial

- Que el autor relea su código.
- Que un agente reciba el resumen del autor y lo "confirme".
- Que los tests del autor pasen.
- Que CI esté verde. CI verde es condición de entrada, no de salida.
