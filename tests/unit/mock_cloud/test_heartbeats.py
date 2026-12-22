"""L1 (autor): qué guarda la nube de cada latido (SPRINT-04-PLAN §7.2, ADV-0016-11)."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from _support import cloud_spec_kit as kit
from _support import cloud_spec_kit_b as kb


@pytest.fixture
def cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> kit.Cloud:
    monkeypatch.delenv("GUARDIAN_ENV", raising=False)
    folder = tmp_path / "cloud"
    folder.mkdir(mode=0o700)
    made = kit.Cloud(folder, kb.MovableClock())
    made.nonce = kit.NonceSource("latidos")
    return made


def _connectivity(cloud: kit.Cloud) -> dict[str, object]:
    reply = kb.request(cloud, kb.status_path())
    assert reply.status == 200
    found: dict[str, object] = reply.json()["connectivity"]
    return found


def test_the_last_arrival_counts_even_if_the_cloud_clock_went_back(cloud: kit.Cloud) -> None:
    """NTP corrige hacia atrás: la hora del último latido es la que hay, no la mayor vista."""
    clock = cloud.clock
    events = kit.EventFactory(cloud.creds["a"])
    clock.advance(timedelta(hours=1))
    assert kb.statuses(cloud.post(kit.batch_body([events.ev("device.heartbeat")]))) == ["accepted"]
    clock.advance(-timedelta(hours=1))
    assert kb.statuses(cloud.post(kit.batch_body([events.ev("device.heartbeat")]))) == ["accepted"]
    assert _connectivity(cloud)["last_heartbeat_at"] == kit.fmt_ts(clock.now())
