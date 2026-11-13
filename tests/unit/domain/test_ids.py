"""L1: generador de IDs determinista (autor)."""

from __future__ import annotations

from uuid import UUID

import pytest
from hypothesis import given
from hypothesis import strategies as st

from guardian_domain.ids import DeterministicIdGenerator

# Valores fijos: si cambian, cambió el algoritmo y se rompe el replay de escenarios
# ya guardados. Se calcularon una vez con el algoritmo v1 y no se recalculan aquí.
SEED_0_FIRST = UUID("2fbd07f8-6446-4444-8ec0-6959262c154d")


def test_same_seed_same_sequence() -> None:
    a = DeterministicIdGenerator(123)
    b = DeterministicIdGenerator(123)
    assert [a.next_uuid() for _ in range(20)] == [b.next_uuid() for _ in range(20)]


def test_different_seeds_differ() -> None:
    assert DeterministicIdGenerator(1).next_uuid() != DeterministicIdGenerator(2).next_uuid()


def test_version_variant_and_not_nil() -> None:
    gen = DeterministicIdGenerator(7)
    for _ in range(200):
        value = gen.next_uuid()
        assert value.version == 4
        assert value.variant == "specified in RFC 4122"
        assert value.int != 0


def test_no_repeats_within_a_sequence() -> None:
    gen = DeterministicIdGenerator(0)
    values = [gen.next_uuid() for _ in range(5000)]
    assert len(set(values)) == len(values)


def test_fixed_value_is_stable() -> None:
    assert DeterministicIdGenerator(0).next_uuid() == SEED_0_FIRST


def test_huge_seed_does_not_hit_int_str_limit() -> None:
    a = DeterministicIdGenerator(10**5000).next_uuid()
    b = DeterministicIdGenerator(10**5000 + 1).next_uuid()
    assert a != b


def test_counter_and_seed_encoding_is_unambiguous() -> None:
    # (seed=1, contador=256) no debe chocar con (seed=256?, ...) por concatenación.
    first_of_256 = DeterministicIdGenerator(256).next_uuid()
    gen = DeterministicIdGenerator(1)
    seen = {gen.next_uuid() for _ in range(300)}
    assert first_of_256 not in seen


@pytest.mark.parametrize("seed", [-1, -(10**20)])
def test_negative_seed_rejected(seed: int) -> None:
    with pytest.raises(ValueError, match=">= 0"):
        DeterministicIdGenerator(seed)


@pytest.mark.parametrize("seed", [True, False, 1.0, "1", None])
def test_non_int_seed_rejected(seed: object) -> None:
    with pytest.raises(TypeError):
        DeterministicIdGenerator(seed)  # type: ignore[arg-type]


@given(st.integers(min_value=0, max_value=2**64))
def test_property_deterministic(seed: int) -> None:
    assert DeterministicIdGenerator(seed).next_uuid() == DeterministicIdGenerator(seed).next_uuid()
