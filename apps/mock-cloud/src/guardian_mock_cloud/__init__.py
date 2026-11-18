"""Nube mock de Guardian: el doble oficial de la nube en la Fase 1 (SPRINT-04-PLAN §4.5).

No comparte código con el edge. Todo lo que registra es sintético (ADR-0018: llaves generadas
en cada corrida).
"""

from guardian_mock_cloud._auth import DeviceRecord
from guardian_mock_cloud._store import Anomaly, CloudStore
from guardian_mock_cloud.app import create_app

__all__ = ["Anomaly", "CloudStore", "DeviceRecord", "create_app"]
