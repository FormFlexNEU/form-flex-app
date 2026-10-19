from app.config import Settings
from app.datasource.base import RepEventSource
from app.datasource.imu_csv import ImuCsvSource
from app.datasource.live import LiveSource
from app.datasource.mock import PERSONAS, MockSource, Persona
from app.datasource.replay import ReplaySource


def get_source(settings: Settings, persona: str = "good") -> RepEventSource:
    """Pick the data source from config (FR-B-11). No caller needs to know which one it got."""
    if settings.data_source == "replay":
        if settings.replay_path.endswith(".csv"):
            return ImuCsvSource(settings.replay_path, settings.replay_baseline_path)
        return ReplaySource(settings.replay_path)
    if settings.data_source == "live":
        return LiveSource()
    return MockSource(persona)


__all__ = [
    "PERSONAS",
    "ImuCsvSource",
    "LiveSource",
    "MockSource",
    "Persona",
    "RepEventSource",
    "ReplaySource",
    "get_source",
]
