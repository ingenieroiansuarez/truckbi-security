"""L1 (autor): `ConfigClient`, los bordes que los specs no tocan."""

from __future__ import annotations

import logging
import random
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from guardian_adapters.cloud import ConfigResponse
from guardian_edge.sync import ConfigClient, SyncPolicy

NOW = datetime(2026, 1, 1, tzinfo=UTC)
OK = ConfigResponse(200, "1.2", 1)


class Holds:
    def __init__(self, error: Exception | None = None) -> None:
        self.released: list[str] = []
        self.error = error

    def release_version(self, max_schema_version: str) -> None:
        if self.error is not None:
            raise self.error
        self.released.append(max_schema_version)


class Cloud:
    def __init__(self, *responses: ConfigResponse) -> None:
        self.responses = list(responses)

    def fetch_config(self) -> ConfigResponse:
        return self.responses.pop(0)


def _client(store: Any, cloud: Any, **policy: Any) -> ConfigClient:
    return ConfigClient(store, cloud, SyncPolicy(**policy), random.Random(1))  # noqa: S311 - determinista


def test_the_interval_holds_with_a_shorter_backoff() -> None:
    """La espera de un 200 no depende del tope del backoff de la política."""
    cloud = Cloud(OK, OK)
    client = _client(Holds(), cloud, max_backoff_s=10)
    client.run_once(NOW)
    assert client.run_once(NOW + timedelta(seconds=899)).fetched is False
    assert len(cloud.responses) == 1
    assert client.run_once(NOW + timedelta(seconds=900)).fetched is True


def test_a_200_without_a_version_is_a_failure() -> None:
    """El transporte oficial no lo produce; un doble que lo haga no suelta nada."""
    store = Holds()
    result = _client(store, Cloud(ConfigResponse(200))).run_once(NOW)
    assert (result.fetched, result.max_schema_version, store.released) == (False, None, [])
    assert result.next_attempt_at <= NOW + timedelta(seconds=1)


def test_a_store_failure_is_logged_and_the_version_is_not_known(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        result = _client(Holds(RuntimeError("disco")), Cloud(OK)).run_once(NOW)
    assert (result.fetched, result.max_schema_version) == (False, None)
    assert [r.getMessage() for r in caplog.records] == [
        "no se pudo aplicar la configuración de la nube: RuntimeError"
    ]
