# Estrategia de modelos de IA

Regla: las reglas deterministas deciden; los modelos solo aportan evidencia (ADR-0005, INV-06).

## Etapas

| Etapa | Contenido | Cuándo |
|---|---|---|
| 0 | Reglas temporales deterministas y calidad de señal, sin modelos entrenados | Fase 1 (Sprint 3) |
| 1 | Detector compacto de personas (clase YOLO nano o equivalente ONNX con licencia comercial verificada). Salida: cajas, confianza y tiempos; **nunca** conclusiones de criminalidad o coacción | Experimento del Sprint 10; decisión para Fase 2 |
| 2 | Detección de anomalías temporales, solo con datos etiquetados y línea base de falsas alarmas. Comparar reglas, isolation forest, gradient boosting y clasificador calibrado; no usar ML si no mejora | Después del piloto |

## Pipeline de inferencia

Video/archivo → muestreo de frames → detector ONNX → filtro de privacidad → características → reglas → candidato de incidente → búfer de clip → evidencia cifrada. Cámara ausente o baja confianza se reportan explícitamente.

## LLM

Opcional y solo en la nube, para resumir incidentes y responder sobre mantenimiento con datos autorizados de TruckBI. Sin autoridad en decisiones de seguridad. No se corre un LLM pesado de forma continua en la Pi.

## Evaluación

Los escenarios sintéticos no validan precisión real. Se crea un dataset de campo con consentimiento, redacción, retención y separación entrenamiento/validación/prueba por vehículo y por tiempo. Métricas: latencia p95, FPS, consumo, falsas alarmas por 1 000 h, eventos perdidos, condiciones de luz, deriva del modelo.

## Licencias

Se verifica licencia de pesos, datos de entrenamiento, runtime y distribución comercial; se registra hash y procedencia del modelo en un registro de modelos (G17). Algunas familias populares de detectores tienen licencias copyleft (p. ej. AGPL) que pueden ser incompatibles con distribución comercial cerrada: se revisa antes de elegir.
