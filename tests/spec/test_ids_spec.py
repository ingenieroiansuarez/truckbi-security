"""Especificación de `guardian_domain.ids` (SPRINT-01-PLAN §4.2, ADR-0011, INV-04).

Cubre: UUID versión 4 con variante RFC 9562 y nunca nil, compatibles con el patrón
`uuid` del schema; determinismo por semilla dentro del proceso y entre procesos
(con PYTHONHASHSEED distintos, esperados calculados en subprocesos nuevos, nunca
escritos a mano); semillas distintas dan secuencias distintas (incluidas semillas
que solo difieren por encima de 32/64 bits); no hay repeticiones; semillas inválidas
se rechazan; el generador no comparte estado global.
"""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from guardian_domain.ids import DeterministicIdGenerator, IdGenerator

pytestmark = pytest.mark.spec

_EVENT_SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "packages/contracts/schemas/guardian-event.v1.schema.json"
    ).read_text(encoding="utf-8")
)
_UUID_RE = re.compile(_EVENT_SCHEMA["$defs"]["uuid"]["pattern"])

FIXED_SEEDS = [0, 1, 2, 123, 2**31 - 1, 2**32, 2**63 - 1, 2**64, 2**64 + 1, 2**128 + 7]
DRAWS = 50


def _draw(seed: int, n: int) -> list[uuid.UUID]:
    gen = DeterministicIdGenerator(seed)
    return [gen.next_uuid() for _ in range(n)]


def _assert_valid_v4(value: object) -> None:
    assert isinstance(value, uuid.UUID)
    assert value.version == 4
    assert value.variant == uuid.RFC_4122  # la variante de RFC 4122 es la misma de RFC 9562
    assert value != uuid.UUID(int=0)
    assert _UUID_RE.fullmatch(str(value)) is not None


# ---------------------------------------------------------------------------
# Forma de cada UUID
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", FIXED_SEEDS)
def test_every_uuid_is_v4_rfc_variant_not_nil(seed: int) -> None:
    for value in _draw(seed, 500):
        _assert_valid_v4(value)


def test_generator_satisfies_port() -> None:
    def take(port: IdGenerator) -> uuid.UUID:
        return port.next_uuid()

    _assert_valid_v4(take(DeterministicIdGenerator(0)))


# ---------------------------------------------------------------------------
# Determinismo (INV-04)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", FIXED_SEEDS)
def test_same_seed_same_sequence_in_process(seed: int) -> None:
    assert _draw(seed, 1000) == _draw(seed, 1000)


def test_instances_with_same_seed_do_not_share_state() -> None:
    a = DeterministicIdGenerator(42)
    first_five = [a.next_uuid() for _ in range(5)]
    b = DeterministicIdGenerator(42)
    interleaved = []
    for _ in range(5):
        interleaved.append(b.next_uuid())
        a.next_uuid()
    assert interleaved == first_five


def test_generator_does_not_touch_global_random_state() -> None:
    random.seed(2026)
    expected = [random.random() for _ in range(5)]  # noqa: S311 - se prueba el estado global
    random.seed(2026)
    gen = DeterministicIdGenerator(7)
    for _ in range(100):
        gen.next_uuid()
    assert [random.random() for _ in range(5)] == expected  # noqa: S311


def test_generator_does_not_depend_on_global_random_state() -> None:
    random.seed(1)
    first = _draw(99, 20)
    random.seed(2)
    random.random()  # noqa: S311
    second = _draw(99, 20)
    assert first == second


_CHILD = """
import json, sys
from guardian_domain.ids import DeterministicIdGenerator
seeds = json.loads(sys.argv[1]); n = int(sys.argv[2])
out = {}
for s in seeds:
    g = DeterministicIdGenerator(s)
    out[str(s)] = [str(g.next_uuid()) for _ in range(n)]
print(json.dumps(out))
"""


def _draw_in_fresh_process(seeds: list[int], n: int, hash_seed: str) -> dict[str, list[str]]:
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = hash_seed
    proc = subprocess.run(
        [sys.executable, "-c", _CHILD, json.dumps(seeds), str(n)],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    result: dict[str, list[str]] = json.loads(proc.stdout)
    return result


def test_same_seed_same_sequence_across_fresh_processes() -> None:
    """Los esperados salen de subprocesos nuevos (no se escriben a mano).

    Se usan PYTHONHASHSEED distintos para detectar dependencia de `hash()` o del
    orden de conjuntos, y se comparan con lo generado en este proceso.
    """
    runs = [_draw_in_fresh_process(FIXED_SEEDS, DRAWS, hs) for hs in ("0", "1", "4242")]
    assert runs[0] == runs[1] == runs[2]
    for seed in FIXED_SEEDS:
        assert [str(u) for u in _draw(seed, DRAWS)] == runs[0][str(seed)]


# ---------------------------------------------------------------------------
# Unicidad y separación entre semillas
# ---------------------------------------------------------------------------


def test_no_repetition_within_a_long_sequence() -> None:
    values = _draw(5, 20_000)
    assert len(set(values)) == len(values)


def test_distinct_small_seeds_give_distinct_sequences() -> None:
    firsts = [tuple(_draw(seed, 3)) for seed in range(500)]
    assert len(set(firsts)) == len(firsts)
    assert len({f[0] for f in firsts}) == len(firsts)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (0, 2**32),
        (1, 2**32 + 1),
        (0, 2**64),
        (1, 2**64 + 1),
        (2**64 - 1, 2**128 - 1),
        (0, 2**128),
        (123, 123 + 2**256),
    ],
)
def test_seeds_differing_only_in_high_bits_give_distinct_sequences(a: int, b: int) -> None:
    """La semilla del escenario es un entero sin tope (scenario.v1: `minimum: 0`).

    Truncar a 32 o 64 bits haría que dos escenarios distintos compartan `event_id`.
    """
    assert _draw(a, 5) != _draw(b, 5)
    assert _draw(a, 1)[0] != _draw(b, 1)[0]


def test_adjacent_seeds_do_not_produce_shifted_copies() -> None:
    """AMBIGÜEDAD A-04: "semillas distintas producen secuencias distintas".

    Interpretación asumida: tampoco se solapan (p. ej. semilla+1 = la misma secuencia
    corrida un lugar), porque `event_id` es clave de deduplicación global (ADR-0011).
    """
    for seed in (0, 1, 2, 100):
        a = set(_draw(seed, 2000))
        b = set(_draw(seed + 1, 2000))
        assert a.isdisjoint(b)


@settings(max_examples=200, deadline=None)
@given(seed=st.integers(min_value=0, max_value=2**256))
def test_property_any_valid_seed_is_deterministic_and_well_formed(seed: int) -> None:
    first = _draw(seed, 4)
    assert first == _draw(seed, 4)
    assert len(set(first)) == 4
    for value in first:
        _assert_valid_v4(value)


@settings(max_examples=200, deadline=None)
@given(
    pair=st.tuples(
        st.integers(min_value=0, max_value=2**130),
        st.integers(min_value=0, max_value=2**130),
    ).filter(lambda p: p[0] != p[1])
)
def test_property_distinct_seeds_distinct_first_uuid(pair: tuple[int, int]) -> None:
    a, b = pair
    assert _draw(a, 1) != _draw(b, 1)


# ---------------------------------------------------------------------------
# Semillas inválidas
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "seed",
    [True, False, -1, -(2**70), 1.0, 0.0, 1.5, "1", b"1", None, Decimal(1), [1], float("nan")],
    ids=[
        "True",
        "False",
        "-1",
        "-2^70",
        "1.0",
        "0.0",
        "1.5",
        "str",
        "bytes",
        "None",
        "Decimal",
        "list",
        "nan",
    ],
)
def test_invalid_seed_is_rejected(seed: Any) -> None:
    with pytest.raises((ValueError, TypeError)):
        DeterministicIdGenerator(seed)
