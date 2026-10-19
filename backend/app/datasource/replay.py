"""Replays recorded rep events from a JSONL file (SRS 5.3).

File format: one JSON object per line, each a RepEvent plus a `session` key that groups reps
into sets. Sessions are returned in file order and loop when exhausted. Keep real recordings
and synthetic fixtures in separate, labeled files.
"""

import json
from itertools import cycle
from pathlib import Path

from app.schemas import RepEvent


class ReplaySource:
    name = "replay"

    def __init__(self, path: str | Path):
        sessions: dict[str, list[RepEvent]] = {}
        for line in Path(path).read_text().splitlines():
            if not line.strip():
                continue
            raw = json.loads(line)
            key = str(raw.pop("session"))
            sessions.setdefault(key, []).append(RepEvent.model_validate(raw))
        if not sessions:
            raise ValueError(f"No sessions in replay file {path}")
        self._iter = cycle(list(sessions.values()))

    def next_session(self, reps: int) -> list[RepEvent]:
        return next(self._iter)[:reps]
