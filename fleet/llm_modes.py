"""The ways the four FrED Pis can run a language model. Shared by the agent (which switches the services) and the hub
(which asks for a switch and watches what answers). Pure Python.

The contract with the Pi-side setup: on each FrED Pi, `fred-model-<mode>.service` exists if that Pi can serve the
mode, and lists every file it needs as AssertPathExists=. Switching disables every model service, then enables one.
A model server answers on its Pi's wired address, port 9990, and names itself after its model file. A shared
model's root loads a slice named *.node0.*; that is how a shared 4B ("4b1") is told from a whole 4B copy ("4b").
Every mode answers on isaac-pi first, which is where the hub and the coding agent's adapter already ask, so a
switch never has to repoint either of them (tests/test_model_switch.py holds this).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from fleet import common as C

LLM_PIS = tuple(C.FRED_MACHINES)
API_PORT = 9990


@dataclass(frozen=True)
class Mode:
    id: str
    label: str
    hint: str            # hover text on the page
    roots: tuple         # the Pis that answer questions
    offered: bool = True  # False: no button, and the hub refuses a switch to it (its files stay on the Pis)


MODES = {m.id: m for m in (
    Mode("27b", "27B", "One 27-billion-weight model shared by all four Pis. Best answers, slowest.", ("isaac-pi",)),
    Mode("9b", "9B", "One 9-billion-weight model shared by all four Pis. Weaker than the 27B.", ("isaac-pi",),
         offered=False),    # taken off the choices "for now" (Hung, 7 Dec)
    Mode("4b1", "4B ×1", "One 4-billion-weight model shared by all four Pis. Weaker than the 27B but does everything it does, one quick answer at a time.",
         ("isaac-pi",)),
    Mode("4b", "4B ×4", "Four separate 4-billion-weight models, one on each Pi. Weaker than the 27B but does "
         "everything it does; for four questions at once, one alone is slow.",
         ("isaac-pi", "hung-pi", "baran-pi", "yoon-pi")),
)}

MODEL_UNITS = tuple(f"fred-model-{m}.service" for m in MODES)
# The services running the models before the switcher was installed; a switch turns these off too.
OLD_UNITS = ("fred-llm-api.service", "fred-llm-worker.service")


def unit(mode: str) -> str:
    return f"fred-model-{mode}.service"


def api_url(pi: str) -> str:
    return f"http://{C.FLEET[pi]}:{API_PORT}/v1"


def mode_of(model_id: str | None) -> str | None:
    """'swift27b.node0.dls' -> '27b', 'qwen35_4b.node0.dls' -> '4b1', 'qwen35_4b_q3k35_mtp.m' -> '4b'.
    None if it names no mode."""
    name = str(model_id or "").lower()
    m = re.search(r"(?<![0-9])(27|9|4)b(?![a-z0-9])", name)
    if not m:
        return None
    return "4b1" if m.group(1) == "4" and ".node" in name else f"{m.group(1)}b"
