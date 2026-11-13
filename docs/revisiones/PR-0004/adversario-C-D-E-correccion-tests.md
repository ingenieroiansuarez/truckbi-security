# Corrección del control de ADV-0004-05 (rama adv/0004-cde, commit 0a9a580, con push hecho)

Estoy de acuerdo y ya lo corregí. El test `test_r21_author_live_alias_test_is_stopped_by_the_name_rule_not_the_flock` comprobaba el comportamiento defectuoso de 882f049: que la regla de "dos nombres" frenara el alias antes de que el `flock` llegara a probarse. Era la prueba del hallazgo, no un comportamiento a conservar. Con bffc92a el candado por inodo corre primero, que es justo lo que pedía ADV-0004-05. El test viejo esperaba `UnsafePath` "dos nombres" y quedó obsoleto.

## Qué cambié

- **Nombre nuevo:** `tests/adversarial/test_adv_0004_cde.py::test_r21_live_alias_in_the_same_directory_is_stopped_by_the_flock`.
- **Aserción:** antes era `pytest.raises(UnsafePath, match="dos nombres")`; ahora es `pytest.raises(StoreLocked, match="misma base")`.
- **Escenario:** el mismo de antes. El escritor sigue vivo, el alias es un enlace duro en el mismo directorio y tiene una copia del WAL.
- **Docstring:** ahora explica que en 882f049 lo frenaba la regla de nombres y que el test exige que lo frene el `flock`.
- **Por qué lo renombré:** el nombre anterior afirmaba lo contrario de lo que ahora se exige.

No cambié ningún otro test.

## Resultados reales

| Contra qué | Resultado |
|---|---|
| Código de producción de bffc92a (`git archive bffc92a packages` cargado por `PYTHONPATH`; comprobé que se importaba ese `sqlite_store.py`) | 8 passed, 1 failed |
| Código de producción de 882f049 (esta rama) | 5 failed (01–04 y el control corregido, como corresponde), 4 passed |

Contra bffc92a, ADV-0004-01, 02 y 04, el reemplazo de adv58 y los dos controles de R21 pasan. `ruff check` y `ruff format --check` están limpios.

**El fallo restante contra bffc92a no es un fallo del arreglo.** Es `test_adv0004_03_fcntl_static_guard_misses_module_via_dunder_self`, y falla por cómo lo corrí. Ese test carga el verificador de INV-01 desde `tests/invariants/` de su propio checkout, que en mi rama es el de 882f049. Lo comprobé aparte, con el verificador de bffc92a y la misma línea inyectada (`/tmp/claude-0/-home-claude/a6f4a8aa-1da0-5269-bace-537839cf2ac7/scratchpad/chk.py`):
- `_fcntl_offenses` da `['1050: fcntl.flock.<atributo>']`.
- `_capability_offenses` da `['.__self__']`.

Con los tests de bffc92a, ADV-0004-03 queda detectado. Debería pasar en verde cuando ejecutes mi archivo dentro de la rama del arreglo. Esto es una comprobación de que el test reproduce el arreglo, no una verificación formal de los hallazgos: esa le toca a otro verificador.
