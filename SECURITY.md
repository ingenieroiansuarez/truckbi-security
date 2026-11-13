# Política de seguridad

## Cómo reportar

No abras un issue ni un PR público con detalles de una vulnerabilidad. Contacta directamente al dueño del repositorio ([@ingenieroiansuarez](https://github.com/ingenieroiansuarez)) por un canal privado y pide el canal seguro de reporte. El canal formal (correo de seguridad o GitHub Private Vulnerability Reporting) está pendiente de definir (U-16) y debe existir antes de la Fase 3.

Incluye: descripción, pasos para reproducir, impacto y versión o commit afectado.

## Plazos

| Paso | Plazo objetivo |
|---|---|
| Acuse de recibo | 72 horas |
| Evaluación inicial y severidad | 7 días |
| Corrección de un hallazgo crítico | Antes de cualquier despliegue nuevo; en piloto, el sistema afectado se retira si no hay mitigación |

## Alcance

Todo el repositorio: código del edge, simulador, mock-cloud, contratos, CI y documentación. Versiones soportadas: solo `main`.

## Siempre críticos

- Cualquier forma de actuar sobre un vehículo (INV-01).
- Hacer pasar una pérdida de señal o una ausencia de latidos por alerta o robo (INV-02).
- Suprimir, cerrar u ocultar indebidamente un incidente real, incluido un cierre bajo coacción (falso negativo).
- Pérdida de eventos confirmados.
- Fuga de PIN, UID de NFC, datos personales o evidencia (INV-07), o cruce entre tenants.

Este proyecto nunca debe contener credenciales, secretos ni datos personales reales. Si encuentras alguno, repórtalo de inmediato para rotarlo y purgarlo.
