"""Synthetic rep-event generator with fault injection (SRS 5.2).

Emits calibrated per-rep features (what the hub sends). Good-form ranges come from P01's
recording (fixtures/real/README.md); fault ranges are guesses until bad-form data exists.
"""

import random
from dataclasses import dataclass

from app.schemas import RepEvent


@dataclass(frozen=True)
class Persona:
    name: str
    p_swing: float = 0.05  # chance a rep has upper-arm swing
    p_incomplete: float = 0.05  # chance a rep stops short at the top
    p_short_extension: float = 0.03  # chance a rep doesn't lower all the way
    p_fast: float = 0.03  # chance a rep is rushed or jerky
    p_lean: float = 0.03  # chance of leaning back
    target_angle: float = 130.0
    p_drop_packet: float = 0.02


PERSONAS: dict[str, Persona] = {
    "good": Persona("good"),
    "elbow_flare": Persona("elbow_flare", p_swing=0.4),
    "incomplete_rom": Persona("incomplete_rom", p_incomplete=0.5, p_short_extension=0.3),
    "rushed": Persona("rushed", p_fast=0.5),
    "leaning": Persona("leaning", p_lean=0.4, p_swing=0.15),
}


class MockSource:
    name = "mock"

    def __init__(self, persona: Persona | str = "good", seed: int | None = None):
        self.persona = PERSONAS[persona] if isinstance(persona, str) else persona
        self.rng = random.Random(seed)

    def _rep(self, index: int, t_ms: int) -> RepEvent:
        p, rng = self.persona, self.rng
        swing = rng.random() < p.p_swing
        incomplete = rng.random() < p.p_incomplete
        short_ext = rng.random() < p.p_short_extension
        fast = rng.random() < p.p_fast
        lean = rng.random() < p.p_lean

        # P01 good form: 3.5-6.1 s reps, peak 127-141 deg, upper arm 5-17 deg, waist 1.5-10 deg.
        duration = int(rng.uniform(900, 1150) if fast else rng.uniform(3300, 4800))
        peak = p.target_angle * (rng.uniform(0.55, 0.75) if incomplete else rng.uniform(0.97, 1.08))
        return RepEvent(
            rep_index=index,
            t_start_ms=t_ms,
            t_end_ms=t_ms + duration,
            peak_elbow_deg=round(peak, 1),
            min_elbow_deg=round(rng.uniform(32, 50) if short_ext else rng.uniform(0, 13), 1),
            upper_arm_tilt_dev_deg=round(rng.uniform(22, 38) if swing else rng.uniform(5, 15), 1),
            waist_tilt_dev_deg=round(rng.uniform(17, 28) if lean else rng.uniform(1.5, 9), 1),
            forearm_peak_gyro_dps=round(
                rng.uniform(280, 380) if fast else rng.uniform(100, 165), 1
            ),
            upper_arm_peak_gyro_dps=round(
                rng.uniform(90, 160) if swing else rng.uniform(35, 75), 1
            ),
            packets_dropped=1 if rng.random() < p.p_drop_packet else 0,
            seq=index,
        )

    def next_session(self, reps: int) -> list[RepEvent]:
        events, t = [], 0
        for i in range(reps):
            ev = self._rep(i, t)
            events.append(ev)
            t = ev.t_end_ms + int(self.rng.uniform(100, 400))
        return events
