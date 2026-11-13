# Hardware: frontera, BOM candidata y migración

Nada de este documento es autorización de compra. La BOM se aprueba en el Sprint H0.

## 1. Lo confirmado

- Kenworth T880 modelo 2023 (y Peterbilt en la flota objetivo).
- Teltonika instalado, modelo exacto desconocido (U-02).
- Camión accesible para inspección.
- Piloto futuro de 2 a 5 camiones.
- Sin requisito de grabación continua: solo clips de incidente.

## 2. BOM candidata de banco (Fase 2)

| Componente | Candidato | Nota |
|---|---|---|
| Computador de borde | Raspberry Pi 5, 8 GB | No es de grado automotriz; se valida en banco. Si falla F2-03/F2-04 se evalúa un computador industrial ARM64. |
| Fuente de banco | 5,1 V / 5 A certificada | Solo banco. En camión: DC-DC automotriz con protección. |
| Enfriamiento | Activo | Prueba térmica F2-04 |
| Almacenamiento | SSD USB 128–256 GB | Validar que respete `fsync` (ADR-0003) |
| Cámara | Camera Module 3 Wide NoIR + iluminación IR si hace falta | Ubicación y privacidad por definir en H5 |
| Placa de sensores | ESP32-S3 | Antirrebote, supervisión de líneas, protocolo autenticado con la Pi |
| Lector NFC | Clase PN532 o lector compatible con DESFire EV3 / NTAG 424 DNA | Credencial de reto-respuesta (U-13). MIFARE Classic y solo-UID no se aceptan. |
| Sensores | 2 de puerta, 1 tamper de gabinete, 1 botón de pánico | Supervisados con resistencia de fin de línea |
| Reloj | RTC con batería | La Pi 5 tiene RTC; requiere batería |
| Seguridad de llaves | Elemento seguro (p. ej. ATECC608) o TPM 2.0 para Pi | Llaves de evidencia e identidad del dispositivo |
| Conectividad | Módem LTE y GNSS (o datos del Teltonika) | Depende de U-02 |
| Opcional | IMU | Detección de movimiento sin ignición |
| Protección de E/S | Optoacopladores o acondicionamiento con protección | Nunca señal de vehículo directa a GPIO de 3,3 V |

**Para el camión (Fase 3):** DC-DC automotriz con protección contra descarga de carga (*load dump*) y transitorios (referencia ISO 7637-2 / ISO 16750-2), fusibles, cargador y BMS con batería certificada, gabinete con grado de protección adecuado, E/S aislada, arnés profesional. El objetivo de USD 350–700 por unidad no está validado y excluye instalación y certificación (R11).

## 3. Puertos de hardware

Los adaptadores físicos implementan los mismos puertos que los simulados: `SensorSource`, `VideoSource`, `PowerStatusSource`, `PositionSource`, `IdentityVerifier` (el handoff lo llamaba también `DriverIdentitySource`; se unifica en `IdentityVerifier`), `TelemetrySource`, `Clock`, `KeyStore`. La asignación de pines no se congela hasta revisar la placa y el diseño electrónico.

## 4. Incógnitas importantes

Ver [INCOGNITAS.md](../roadmap/INCOGNITAS.md): U-02, U-03, U-04, U-05, U-13, U-15. Además: presupuesto de energía, ambiente de vibración y temperatura, ubicación de antenas LTE/GNSS.

## 5. Seguridad eléctrica

- Ninguna señal del vehículo va directo a GPIO de 3,3 V.
- Sin escrituras CAN en ninguna fase de este roadmap; lectura J1939 solo tras inspección (U-03) y con interfaz de solo escucha.
- Ningún esquema de cableado automotriz antes de la inspección del camión (H5).
- La autonomía de 72 h de la batería se calcula con consumo medido (F2-06), no con suposiciones.

## 6. Checklist de migración a hardware

Compilación cruzada ARM64, benchmark de carga en la Pi, ciclos de energía, corrupción de disco, throttling térmico, watchdog, vibración, EMC, seguridad de batería, calibración de sensores en campo y aprovisionamiento seguro.
