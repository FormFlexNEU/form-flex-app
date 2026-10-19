"""One interface, three sources (SRS 5.1). Scoring and API code depend only on this protocol."""

from typing import Protocol

from app.schemas import RepEvent


class RepEventSource(Protocol):
    name: str

    def next_session(self, reps: int) -> list[RepEvent]:
        """Return the per-rep events for one set."""
        ...
