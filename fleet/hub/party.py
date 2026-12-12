"""Party Mode: one flag, shown on the pages and sent to each FrED's agent for its light stick. Cosmetic only."""
from __future__ import annotations

import json
import time

from fleet import common as C


class Party:
    """Mixed into the Hub (which brings publish and _audit). STOP and voice set party_mode directly."""

    _party = False
    _party_since = 0.0

    @property
    def party_mode(self) -> bool:
        return self._party

    @party_mode.setter
    def party_mode(self, on: bool) -> None:
        if bool(on) == self._party:
            return
        self._party = bool(on)
        self._party_since = time.monotonic()
        for pi in C.FRED_MACHINES:
            self.send_lights(pi)

    def party_t(self) -> float | None:
        """Seconds the party has been on. The pages and the light sticks pick their colour from this."""
        return round(time.monotonic() - self._party_since, 3) if self._party else None

    def send_lights(self, pi: str) -> None:
        if pi in C.FRED_MACHINES:
            self.publish(C.topic(pi, "lights"), json.dumps({"party": self._party, "at": self.party_t()}))

    def set_party(self, on: bool, me: dict | None = None) -> dict:
        want = bool(on)
        if me is not None and want and me.get("role") not in (*C.OPS, "kiosk"):
            self._audit(me, "hub", "party", False, "not allowed for role")
            return {"ok": False, "error": f"Your role ({me.get('role')}) may not start Party Mode."}
        self.party_mode = want
        return {"ok": True, "party": self.party_mode, "t": self.party_t()}
