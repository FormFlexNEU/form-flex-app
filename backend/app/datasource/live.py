"""Live hardware source (Phase 6).

In production, live capture happens on the phone over BLE GATT and arrives at the backend as a
normal session upload. This server-side adapter is for bench work only: reading rep events from
the hub over USB/serial (the dev fallback in SRS 3.5). Not implemented until hardware exists.
"""

from app.schemas import RepEvent


class LiveSource:
    name = "live"

    def __init__(self, port: str | None = None):
        self.port = port

    def next_session(self, reps: int) -> list[RepEvent]:
        raise NotImplementedError(
            "LiveSource needs the hub's serial/BLE protocol (Appendix C), pending hardware hand-off"
        )
