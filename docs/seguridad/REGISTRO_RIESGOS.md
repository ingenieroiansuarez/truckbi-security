# Registro de riesgos

Probabilidad e impacto: Baja / Media / Alta. Se actualiza al cerrar cada sprint. Un riesgo crítico de seguridad física sin mitigar detiene cualquier lanzamiento.

| ID | Riesgo | Prob. | Impacto | Control | Riesgo residual | Evidencia / test | Dueño | Estado |
|---|---|---|---|---|---|---|---|---|
| R01 | Alguien agrega una función de actuación (corte de motor, bloqueo) | Media | Alta | ADR-0007, INV-01 automático, revisión adversarial, solo ian fusiona | Baja | INV-01 (desde Sprint 1) | ian | Abierto |
| R02 | Falsa alarma de robo por pérdida de señal | Alta | Alta | INV-02, correlación de fuentes, alertas a humano | Baja | S04–S06, S15, S20 | ian | Abierto |
| R03 | Pérdida de eventos por corte de energía o corrupción del SSD | Media | Alta | WAL + `synchronous=FULL`, ACK tras commit, pruebas de corte | Media hasta F2-03 | F1-04, F2-03 | ian | Abierto |
| R04 | Fuga de video de conductores | Media | Alta | Cifrado por clip, llaves en elemento seguro, retención, auditoría | Media hasta H4 | F1-10, H4 | ian | Abierto |
| R05 | Cruce de datos entre tenants | Baja | Alta | Tenant por credencial, suite de cruce | Baja | F1-09 | ian | Abierto |
| R06 | Raspberry Pi no soporta el ambiente del camión (calor, vibración, transitorios) | Alta | Media | Pruebas térmicas y de energía en Fase 2; evaluar computador industrial si falla | Alta hasta F2-04 | F2-03, F2-04 | ian | Abierto |
| R07 | El modelo del Teltonika no permite integración útil | Media | Media | Diseño por puertos; Guardian funciona sin Teltonika | Baja | U-02, H5 | ian | Abierto |
| R08 | Integración con TruckBI más compleja de lo previsto | Media | Media | Mock-cloud con contratos; ADR de integración tras auditoría | Media | TB-1–TB-3 | ian | Abierto |
| R09 | Incumplimiento legal en grabación o tratamiento de datos | Media | Alta | Revisión legal antes de Fase 3, consentimiento, minimización | Media hasta U-06 | U-06 | ian | Abierto |
| R10 | Agentes de IA con puntos ciegos compartidos dejan pasar defectos | Media | Media | Herramientas no-LLM (mutación, fuzzing), revisión de ian, revisión externa en F1-13 | Media | Métricas de escapes por sprint | ian | Abierto |
| R11 | Costo por unidad muy por encima de USD 350–700 | Media | Media | BOM validada en H0/H6; objetivo es meta, no compromiso | Media | F2-09 | ian | Abierto |
| R12 | Sin protección técnica de `main` (repo privado gratuito) | Media | Media | Control por proceso; ningún agente fusiona ni hace push a `main` | Media hasta U-11 | QUALITY_GATES §5 | ian | Abierto |
| R13 | Minutos de CI insuficientes para mutación, soak y ARM64 | Media | Baja | Corridas completas solo al cierre de sprint; alternativa en máquina local | Baja | QUALITY_GATES §6 | ian | Abierto |
| R14 | Batería de respaldo con riesgo térmico | Baja | Alta | BMS, celdas certificadas, gabinete, prueba térmica | Media hasta H6 | F2-04 | ian | Abierto |
| R15 | El validador con `jsonschema` es lento para la Pi (≈ 1 400 eventos/s en el contenedor de CI) | Baja | Media | P1 exige 50 eventos/s; G19 vigila regresiones; ADR-0013 deja abierta la opción de un validador compilado | Baja | `perf/baselines/validation-throughput.json`, P1 en Sprint 2 y H1 | ian | Abierto |
| R16 | Los scripts de `tools/` (gates de CI) no entran en la medición de cobertura del G06 | Media | Media | Cada script tiene tests (bats o pytest) que incluyen casos negativos; revisión adversarial | Media | `tests/tools/`, `tests/security/test_check_licenses.py`, `tests/unit/test_check_traceability.py` | ian | Abierto |
| R17 | En Windows sin modo desarrollador, git crea el symlink `packages/contracts/src/guardian_contracts/schemas` como archivo de texto y el paquete de contratos no encuentra los schemas (observación del adversario A/B en PR #2) | Media | Media | Desarrollo en WSL2 (ADR del entorno); `load_schema` falla de forma ruidosa, nunca valida sin schema; reemplazar el symlink por empaquetado de datos si aparece el caso | Baja | `tests/unit/contracts/` falla al importar | ian | Abierto |
