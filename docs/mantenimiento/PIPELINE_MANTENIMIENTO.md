# Línea de mantenimiento (línea paralela M)

No bloquea la Fase 1. Requiere historial de taller (U-09).

## Entradas

6 a 24 meses de historial: reparaciones, fechas, odómetro, horas de motor si existen, costo, componente, vehículo, proveedor, síntoma y acción correctiva. Se normalizan nombres y unidades duplicados. Nunca se usan resultados futuros de reparación como características (fuga de datos).

## M0: auditoría de datos

Completitud, huecos de kilometraje, fechas en conflicto, reparaciones duplicadas, taxonomía, falta de información de vehículo o motor, privacidad y separación por tenant.

## M1: reglas deterministas

Mantenimiento programado, servicio vencido, reparaciones recurrentes, costo por km, MTBF/MTTR donde se pueda definir, tablero de riesgo con confianza y datos faltantes explícitos.

## M2: modelos

Backtesting por vehículo y tiempo; modelos de supervivencia o riesgo solo con suficientes fallas etiquetadas. Deben superar la línea base en precisión accionable y anticipación. No se predicen fechas exactas de falla sin evidencia.

## Entregables

Diccionario de datos, ETL, métricas, informe de backtest, tarjeta de modelo si se usa modelo, explicación para el operador y advertencias. Aplica la misma metodología de pruebas que el resto del repo.
